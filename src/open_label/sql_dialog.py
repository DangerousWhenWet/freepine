"""The SQL editor: add or change a SQL source, and test its query (ADR-0028)."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from nicegui import run, ui
from pydantic import ValidationError

from open_label.data import credentials, paths, sql_source
from open_label.data.csv_source import SourceUnavailable
from open_label.data.dataset import document_dir
from open_label.document.model import ROW_LIMITS, SqlParameter, SqlSource
from open_label.editing.commands import AddSource, EditError, SetSource
from open_label.session import DocumentSession

PREVIEW_ROWS = 20
LANGUAGES = {"sqlite": "SQLite", "postgresql": "PostgreSQL", "mysql": "MySQL", "odbc": "SQL"}
DEFAULT_PORTS = {"postgresql": 5432, "mysql": 3306}


class SqlDialog:
    """Call `open()` for a new source, or `open(source_id)` to change one."""

    def __init__(
        self,
        session: Callable[[], DocumentSession],
        pick_sqlite: Callable[[], Awaitable[Path | None]],
    ) -> None:
        self.session = session
        self.pick_sqlite = pick_sqlite
        self.original: SqlSource | None = None
        self.values: dict[str, str] = {}  # parameter values by name
        self.dialog: ui.dialog | None = None
        # The dialog lives here, not in the panel that opens it: the panel is rebuilt
        # when the source changes.
        self.anchor = ui.element("div").classes("hidden")

    def open(self, source_id: str | None = None) -> None:
        document = self.session().document
        found = next((s for s in document.sources if s.id == source_id), None)
        self.original = found if isinstance(found, SqlSource) else None
        source = self.original
        self.values = {p.name: p.value for p in source.parameters} if source else {}
        self.close()
        with (
            self.anchor,
            ui.dialog().props("persistent") as self.dialog,
            ui.card().classes("w-[44rem] max-w-full gap-2"),
        ):
            self.dialog.mark("sql-dialog")
            ui.label("Change the SQL source" if source else "Add a SQL source").classes("text-lg")
            with ui.row().classes("w-full no-wrap gap-2"):
                self.name = ui.input("Name", value=source.name if source else "Query")
                self.name.props("dense").classes("flex-1").mark("sql-name")
                self.driver = ui.select(
                    sql_source.DRIVER_NAMES,
                    label="Database",
                    value=source.driver if source else "sqlite",
                    on_change=self._driver_changed,
                )
                self.driver.props("dense").classes("w-48").mark("sql-driver")
            with ui.row().classes("w-full no-wrap gap-2 items-end") as self.file_row:
                self.path = ui.input("File", value=(source.path or "") if source else "")
                self.path.props("dense").classes("flex-1").mark("sql-path")
                ui.button("Choose", icon="folder_open", on_click=self._choose).props(
                    "flat dense no-caps"
                ).mark("sql-browse")
            with ui.row().classes("w-full no-wrap gap-2") as self.server_row:
                self.host = ui.input("Server", value=(source.host or "") if source else "")
                self.host.props("dense").classes("flex-1").mark("sql-host")
                self.port = ui.number("Port", value=source.port if source else None, format="%d")
                self.port.props("dense").classes("w-24").mark("sql-port")
                self.database = ui.input(
                    "Database", value=(source.database or "") if source else ""
                )
                self.database.props("dense").classes("flex-1").mark("sql-database")
                self.user = ui.input("User", value=(source.user or "") if source else "")
                self.user.props("dense").classes("flex-1").mark("sql-user")
            with ui.row().classes("w-full no-wrap gap-2") as self.secret_row:
                saved = source is not None and credentials.get(source) is not None
                self.password = ui.input(
                    "Password",
                    password=True,
                    placeholder="Saved on this computer" if saved else "",
                )
                self.password.props("dense").classes("flex-1").mark("sql-password")
                ui.label("Kept in the keyring of this computer, not in the file.").classes(
                    "text-xs text-grey-7 self-end flex-1"
                )
            with ui.row().classes("w-full no-wrap gap-2") as self.odbc_row:
                self.odbc_driver = ui.input(
                    "ODBC driver",
                    value=(source.odbc_driver or "") if source else "",
                    placeholder="ODBC Driver 18 for SQL Server",
                )
                self.odbc_driver.props("dense").classes("flex-1").mark("sql-odbc-driver")
                self.options = ui.input(
                    "Options",
                    value=(source.options or "") if source else "",
                    placeholder="Encrypt=yes;TrustServerCertificate=no",
                )
                self.options.props("dense").classes("flex-1").mark("sql-options")
            ui.label("Query").classes("text-sm font-medium")
            self.query = ui.codemirror(
                source.query if source else "SELECT *\nFROM ",
                language=LANGUAGES[self.driver.value],
                on_change=lambda: self._parameters.refresh(),
            )
            self.query.classes("w-full").style(
                "height: 12rem; border: 1px solid #ccc; border-radius: 4px"
            ).mark("sql-query")
            self._parameters()
            self.row_limit = ui.select(
                {n: f"At most {n:,} rows" for n in ROW_LIMITS},
                label="Rows",
                value=source.row_limit if source else 10000,
            )
            self.row_limit.props("dense").classes("w-48").mark("sql-row-limit")
            self.error = ui.label("").classes("text-sm text-red-9").mark("sql-error")
            self.error.set_visibility(False)
            self.result = ui.column().classes("w-full gap-1").mark("sql-result")
            with ui.row().classes("w-full items-center"):
                ui.button("Test", icon="play_arrow", on_click=self.test).props(
                    "outline no-caps"
                ).mark("sql-test")
                ui.space()
                ui.button("Cancel", on_click=self.close).props("flat").mark("sql-cancel")
                ui.button("Save" if source else "Add", on_click=self.save).props(
                    "color=primary"
                ).mark("sql-save")
        self._driver_changed()
        self.dialog.open()

    def close(self) -> None:
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.delete()
            self.dialog = None

    # ---- parts

    @ui.refreshable_method
    def _parameters(self) -> None:
        """One value field per `:name` in the query."""
        names = sql_source.query_parameters(self.query.value or "")
        if not names:
            return
        ui.label("Parameters").classes("text-sm font-medium")
        with ui.row().classes("w-full gap-2"):
            for name in names:
                ui.input(
                    f":{name}",
                    value=self.values.get(name, ""),
                    on_change=lambda e, n=name: self.values.__setitem__(n, e.value or ""),
                ).props("dense").classes("w-48").mark(f"sql-param-{name}")

    def _driver_changed(self) -> None:
        driver = self.driver.value
        self.file_row.set_visibility(driver == "sqlite")
        self.server_row.set_visibility(driver != "sqlite")
        self.secret_row.set_visibility(driver != "sqlite")
        self.odbc_row.set_visibility(driver == "odbc")
        if driver in DEFAULT_PORTS and not self.port.value:
            self.port.value = DEFAULT_PORTS[driver]
        self.query.language = LANGUAGES[driver]

    async def _choose(self) -> None:
        file = await self.pick_sqlite()
        if file is not None:
            self.path.value = str(file)

    # ---- the source

    def build(self) -> SqlSource:
        """The source from the fields. Raise EditError with a message for the user."""
        driver = self.driver.value
        fields: dict = {
            "name": (self.name.value or "").strip() or "Query",
            "driver": driver,
            "query": (self.query.value or "").strip(),
            "row_limit": self.row_limit.value,
            "parameters": [
                SqlParameter(name=n, value=self.values.get(n, ""))
                for n in sql_source.query_parameters(self.query.value or "")
            ],
        }
        if not fields["query"]:
            raise EditError("Write a query.")
        if driver == "sqlite":
            fields["path"], fields["absolute_path"] = self._file_paths()
        else:
            if not (self.host.value or "").strip() and driver != "odbc":
                raise EditError("Enter the server.")
            if driver == "odbc" and not (self.host.value or self.database.value or "").strip():
                raise EditError("Enter the server, or a data source name (DSN) as the database.")
            if driver == "odbc":
                fields["odbc_driver"] = (self.odbc_driver.value or "").strip() or None
                fields["options"] = (self.options.value or "").strip() or None
            fields["host"] = (self.host.value or "").strip() or None
            fields["port"] = int(self.port.value) if self.port.value else None
            fields["database"] = (self.database.value or "").strip() or None
            fields["user"] = (self.user.value or "").strip() or None
        if self.original is not None:
            fields["id"] = self.original.id
        try:
            return SqlSource(**fields)
        except ValidationError as error:
            raise EditError(f"Invalid value: {error.errors()[0]['msg']}") from error

    def _file_paths(self) -> tuple[str, str | None]:
        text = (self.path.value or "").strip()
        if not text:
            raise EditError("Choose the database file.")
        original = self.original
        if original is not None and original.path == text:
            return text, original.absolute_path  # unchanged
        folder = document_dir(self.session().path)
        file = Path(text)
        if not file.is_absolute() and folder is not None:
            file = folder / file
        return paths.source_paths(os.path.normpath(file), folder)

    def _show_error(self, message: str | None) -> None:
        self.error.text = message or ""
        self.error.set_visibility(bool(message))

    async def test(self) -> None:
        """Run the query and show the columns, the number of rows and the first rows.
        The label does not change."""
        self.result.clear()
        try:
            source = self.build()
        except EditError as error:
            self._show_error(str(error))
            return
        self._show_error(None)
        folder = document_dir(self.session().path)
        password = self.password.value or credentials.get(source)
        try:
            result, _ = await run.io_bound(sql_source.run, source, folder, password)
        except SourceUnavailable as error:
            self._show_error(str(error))
            return
        table = result.table
        count = len(table.rows)
        with self.result:
            rows = f"{count:,} row{'' if count == 1 else 's'}"
            ui.label(f"{rows}, columns: {', '.join(table.columns)}").classes("text-sm").mark(
                "sql-summary"
            )
            for warning in result.warnings:
                ui.label(warning).classes("text-xs text-orange-10").mark("sql-warning")
            if count:
                columns = [
                    {"name": f"c{i}", "label": c, "field": f"c{i}", "align": "left"}
                    for i, c in enumerate(table.columns)
                ]
                shown = [
                    {f"c{i}": v for i, v in enumerate(row)} | {"id": n}
                    for n, row in enumerate(table.rows[:PREVIEW_ROWS])
                ]
                ui.table(columns=columns, rows=shown, row_key="id").props(
                    "dense flat bordered hide-bottom"
                ).classes("w-full").style("max-height: 16rem").mark("sql-preview")
                if count > PREVIEW_ROWS:
                    ui.label(f"The first {PREVIEW_ROWS} rows.").classes("text-xs text-grey-7")

    def save(self) -> None:
        try:
            source = self.build()
        except EditError as error:
            self._show_error(str(error))
            return
        session = self.session()
        if self.password.value and source.driver != "sqlite":
            try:
                credentials.store(source, self.password.value)
            except credentials.CredentialsError as error:
                self._show_error(str(error))
                return
        session.trust.add(source)  # a query written in OpenLabel is trusted (ADR-0028)
        if self.original is None:
            command = AddSource(source, f'Add "{source.name}"')
        else:
            command = SetSource(source, f'Change "{source.name}"')
        try:
            session.history.execute(command)
        except EditError as error:
            self._show_error(str(error))
            return
        self.close()
