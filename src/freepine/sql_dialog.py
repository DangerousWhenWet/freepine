"""The SQL editor: add or change a SQL source, and test its query (ADR-0028)."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from nicegui import run, ui
from pydantic import ValidationError

from freepine.data import credentials, paths, sql_source, tls
from freepine.data.csv_source import SourceUnavailable
from freepine.data.dataset import document_dir
from freepine.dialogs import Frame
from freepine.document.model import ROW_LIMITS, SqlParameter, SqlSource
from freepine.editing.commands import AddSource, EditError, SetSource, checked
from freepine.session import DocumentSession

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
        self.fields: dict[str, str] = {}  # parameter name: the field that gives the value
        self.revision = 0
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
        self.fields = {p.name: p.field for p in source.parameters if p.field} if source else {}
        self.close()
        with self.anchor, ui.dialog().props("persistent") as self.dialog:
            self.dialog.mark("sql-dialog")
            frame = Frame(
                "Change the SQL source" if source else "Add a SQL source",
                780,
                "sql-frame",
                self.close,
            )
        with frame.body:
            self.result = (
                ui.column().classes("w-full gap-1").props("role=status").mark("sql-result")
            )
            self.error = ui.label("").classes("text-negative").props("role=alert").mark("sql-error")
            self.error.set_visibility(False)
            self.form = ui.column().classes("w-full gap-2")
        with self.form:
            ui.label("Query").classes("text-sm font-medium")
            self.query = ui.codemirror(
                source.query if source else "SELECT *\nFROM ",
                language=LANGUAGES[source.driver if source else "sqlite"],
                on_change=lambda: self._parameters.refresh(),
            )
            self.query.classes("w-full").style(
                "height: clamp(96px,20vh,180px); border: 1px solid var(--ol-line);border-radius:4px"
            ).mark("sql-query")
            self._parameters()
            with ui.row().classes("w-full no-wrap gap-2"):
                self.name = ui.input("Name", value=source.name if source else "Query")
                self.name.props("outlined dense").classes("flex-1").mark("sql-name")
                self.driver = ui.select(
                    sql_source.DRIVER_NAMES,
                    label="Database",
                    value=source.driver if source else "sqlite",
                    on_change=self._driver_changed,
                )
                self.driver.props("outlined dense").classes("w-48").mark("sql-driver")
            with ui.row().classes("w-full no-wrap gap-2 items-end") as self.file_row:
                self.path = ui.input("File", value=(source.path or "") if source else "")
                self.path.props("outlined dense").classes("flex-1").mark("sql-path")
                ui.button("Choose", icon="folder_open", on_click=self._choose).props(
                    "flat dense no-caps"
                ).mark("sql-browse")
            with ui.row().classes("w-full no-wrap gap-2") as self.server_row:
                self.host = ui.input("Server", value=(source.host or "") if source else "")
                self.host.props("outlined dense").classes("flex-1").mark("sql-host")
                self.port = ui.number("Port", value=source.port if source else None, format="%d")
                self.port.props("outlined dense").classes("w-24").mark("sql-port")
                self.database = ui.input(
                    "Database", value=(source.database or "") if source else ""
                )
                self.database.props("outlined dense").classes("flex-1").mark("sql-database")
                self.user = ui.input("User", value=(source.user or "") if source else "")
                self.user.props("outlined dense").classes("flex-1").mark("sql-user")
            with ui.row().classes("w-full no-wrap gap-2") as self.secret_row:
                saved = source is not None and credentials.get(source) is not None
                self.password = ui.input(
                    "Password",
                    password=True,
                    placeholder="Saved on this computer" if saved else "",
                )
                self.password.props("outlined dense").classes("flex-1").mark("sql-password")
                ui.label("Kept in the keyring of this computer, not in the file.").classes(
                    "text-xs text-grey-7 self-end flex-1"
                )
            with ui.row().classes("w-full no-wrap gap-2") as self.encryption_row:
                self.encryption = ui.select(
                    {key or "": name for key, name in tls.NAMES.items()},
                    label="Encryption",
                    value=(source.encryption or "") if source else "",
                )
                self.encryption.props("outlined dense").classes("flex-1").mark("sql-encryption")
                ui.label("A trusted certificate also proves that it is the right server.").classes(
                    "text-xs text-grey-7 self-center flex-1"
                )
            with ui.row().classes("w-full no-wrap gap-2") as self.odbc_row:
                self.odbc_driver = ui.input(
                    "ODBC driver",
                    value=(source.odbc_driver or "") if source else "",
                    placeholder="ODBC Driver 18 for SQL Server",
                )
                self.odbc_driver.props("outlined dense").classes("flex-1").mark("sql-odbc-driver")
                self.options = ui.input(
                    "Options",
                    value=(source.options or "") if source else "",
                    placeholder="Encrypt=yes;TrustServerCertificate=no",
                )
                self.options.props("outlined dense").classes("flex-1").mark("sql-options")
        with frame.actions:
            self.row_limit = ui.select(
                {n: f"At most {n:,} rows" for n in ROW_LIMITS},
                label="Rows",
                value=source.row_limit if source else 10000,
            )
            self.row_limit.props("dense outlined").classes("w-48").mark("sql-row-limit")
            ui.button("Test", icon="play_arrow", on_click=self.test).props("outline no-caps").mark(
                "sql-test"
            )
            ui.space()
            ui.button("Cancel", on_click=self.close).props("flat").mark("sql-cancel")
            ui.button("Save" if source else "Add", on_click=self.save).props("color=primary").mark(
                "sql-save"
            )
        for field in (
            self.name,
            self.query,
            self.driver,
            self.path,
            self.host,
            self.port,
            self.database,
            self.user,
            self.password,
            self.encryption,
            self.odbc_driver,
            self.options,
            self.row_limit,
        ):
            field.on_value_change(self._invalidate)
        self._driver_changed()
        self.dialog.open()

    def close(self) -> None:
        self.revision += 1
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
        choices = {"": "A fixed value", **self._field_choices()}
        for name in names:
            with ui.row().classes("w-full gap-2 items-center no-wrap"):
                chosen = self.fields.get(name, "")
                ui.select(
                    choices,
                    value=chosen if chosen in choices else "",
                    label=f":{name} takes",
                    on_change=lambda e, n=name: self._take_field(n, e.value),
                ).props("outlined dense").classes("w-56").mark(f"sql-param-{name}-field")
                if not chosen:
                    ui.input(
                        "Value",
                        value=self.values.get(name, ""),
                        on_change=lambda e, n=name: self.values.__setitem__(n, e.value or ""),
                    ).on_value_change(self._invalidate).props("outlined dense").classes(
                        "w-48"
                    ).mark(f"sql-param-{name}")
                else:
                    ui.label("Test uses the field's provisional value.").classes(
                        "text-xs text-grey-7"
                    )

    def _field_choices(self) -> dict[str, str]:
        """Fields a parameter can take (ADR-0037): a driving source takes only fields that
        do not change with its records; a lookup also takes fields of other sources."""
        document = self.session().document
        own = self.original.id if self.original else None
        lookup = self.original is not None and self.original.lookup is not None
        if self.original is None:  # a new source is a lookup when one drives already
            lookup = document.driving() is not None
        return {
            v.id: v.name
            for v in document.variables
            if v.source != own
            and (
                lookup
                or (
                    v.source is None
                    and v.counter is None
                    and not (v.prompt is not None and v.prompt.per_label)
                )
            )
        }

    def _take_field(self, name: str, field: str | None) -> None:
        if field:
            self.fields[name] = field
        else:
            self.fields.pop(name, None)
        self._invalidate()
        self._parameters.refresh()

    def _driver_changed(self) -> None:
        driver = self.driver.value
        self.file_row.set_visibility(driver == "sqlite")
        self.server_row.set_visibility(driver != "sqlite")
        self.secret_row.set_visibility(driver != "sqlite")
        self.odbc_row.set_visibility(driver == "odbc")
        self.encryption_row.set_visibility(driver in ("postgresql", "mysql"))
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
                SqlParameter(name=n, value=self.values.get(n, ""), field=self.fields.get(n))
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
            else:
                fields["encryption"] = self.encryption.value or None
            fields["host"] = (self.host.value or "").strip() or None
            fields["port"] = int(self.port.value) if self.port.value else None
            fields["database"] = (self.database.value or "").strip() or None
            fields["user"] = (self.user.value or "").strip() or None
        if self.original is not None:
            fields["id"] = self.original.id
            fields["lookup"] = self.original.lookup  # its role stays (ADR-0037)
        try:
            source = SqlSource(**fields)
            sql_source.check_odbc(source)
        except ValidationError as error:
            raise EditError(f"Invalid value: {error.errors()[0]['msg']}") from error
        except SourceUnavailable as error:
            raise EditError(str(error)) from error
        return source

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

    def _invalidate(self) -> None:
        self.revision += 1
        self.result.clear()
        self.form.set_visibility(True)
        self._show_error(None)

    async def test(self) -> None:
        """Run the query and show the columns, the number of rows and the first rows.
        The label does not change."""
        self._invalidate()
        revision = self.revision
        try:
            source = self.build()
        except EditError as error:
            self._show_error(str(error))
            return
        self._show_error(None)
        with self.result:
            ui.label("Testing query…")
        folder = document_dir(self.session().path)
        password = self.password.value or credentials.get(source)
        stand_ins = {v.id: v.provisional for v in self.session().document.variables}
        bound = sql_source.bind_fields(source, stand_ins)
        try:
            result, _ = await run.io_bound(sql_source.run, bound, folder, password)
        except SourceUnavailable as error:
            if revision == self.revision:
                self.result.clear()
                self._show_error(f"✕ Query failed. {error}")
            return
        if revision != self.revision:
            return
        self.result.clear()
        table = result.table
        count = len(table.rows)
        with self.result:
            with ui.row().classes("items-center w-full"):
                rows = f"{count:,} row{'' if count == 1 else 's'} returned"
                ui.label(f"✓ {rows}").classes("text-positive font-medium").mark("sql-summary")
                ui.space()
                toggle = ui.button("Show results").props("flat dense").mark("sql-toggle")
            for warning in result.warnings:
                ui.label(warning).classes("text-xs text-orange-10").mark("sql-warning")
            with ui.column().classes("w-full gap-2") as details:
                columns = [
                    {"name": f"c{i}", "label": c, "field": f"c{i}", "align": "left"}
                    for i, c in enumerate(table.columns)
                ]
                preview = (
                    ui.table(columns=columns, rows=[], row_key="id", pagination=PREVIEW_ROWS)
                    .props("dense flat bordered hide-bottom")
                    .classes("w-full ol-results")
                    .mark("sql-preview")
                )
                with ui.row().classes("w-full items-center"):
                    prev = (
                        ui.button("Previous", on_click=lambda: page(offset - PREVIEW_ROWS))
                        .props("outline")
                        .mark("sql-prev")
                    )
                    position = ui.label()
                    nxt = (
                        ui.button("Next", on_click=lambda: page(offset + PREVIEW_ROWS))
                        .props("outline")
                        .mark("sql-next")
                    )

        offset = 0

        def page(start: int) -> None:
            nonlocal offset
            if start < 0 or (start and start >= count):
                return
            offset = start
            end = min(count, start + PREVIEW_ROWS)
            preview.rows = [
                {f"c{i}": v for i, v in enumerate(row)} | {"id": n}
                for n, row in enumerate(table.rows[start:end], start)
            ]
            position.text = f"{start + 1}\u2013{end} of {count}" if count else "No rows"
            prev.set_enabled(start > 0)
            nxt.set_enabled(end < count)

        def expand() -> None:
            details.set_visibility(not details.visible)
            self.form.set_visibility(not details.visible)
            toggle.text = "Hide results" if details.visible else "Show results"

        details.set_visibility(False)
        toggle.on_click(expand)
        page(0)

    def save(self) -> None:
        try:
            source = self.build()
        except EditError as error:
            self._show_error(str(error))
            return
        session = self.session()
        if self.original is None:
            command = AddSource(source, f'Add "{source.name}"')
        else:
            command = SetSource(source, f'Change "{source.name}"')
        try:  # refused before anything is stored
            command = checked(session.document, command)
        except EditError as error:
            self._show_error(str(error))
            return
        if self.password.value and source.driver != "sqlite":
            try:
                credentials.store(source, self.password.value)
            except credentials.CredentialsError as error:
                self._show_error(str(error))
                return
        # A query written in Freepine is trusted (ADR-0028).
        session.trust.add(source, session.data.document_dir)
        try:
            session.history.execute(command)
        except EditError as error:
            self._show_error(str(error))
            return
        self.close()
