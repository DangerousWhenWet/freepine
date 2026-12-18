"""The Data panel: the label's data sources (ADR-0027)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path

from nicegui import ui

from open_label.data.csv_source import SourceUnavailable
from open_label.editing.commands import (
    AddSource,
    Command,
    EditError,
    RemoveVariables,
    variable_uses,
)
from open_label.session import DocumentSession


def names_text(names: list[str]) -> str:
    quoted = [f'"{n}"' for n in names]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


class DataPanel:
    """Link, refresh and remove CSV sources. Call `build()` inside the panel, and
    `refresh()` after every history change."""

    def __init__(
        self,
        session: Callable[[], DocumentSession],
        execute: Callable[[Command], None],
        pick_csv: Callable[[], Awaitable[Path | None]],
        source_read: Callable[[], None],
    ) -> None:
        self.session = session
        self.execute = execute
        self.pick_csv = pick_csv
        self.source_read = source_read
        self.container: ui.column | None = None
        self._shape: tuple | None = None

    def build(self) -> None:
        self.container = ui.column().classes("w-full gap-2").mark("data-panel")
        self.refresh()

    def shape(self) -> tuple:
        session = self.session()
        states = session.data.sources
        return tuple(
            (
                s.id,
                s.name,
                s.path,
                session.data.record_count(s.id),
                states[s.id].problem if s.id in states else None,
            )
            for s in session.document.sources
        )

    def refresh(self) -> None:
        if self.container is None:
            return
        shape = self.shape()
        if shape == self._shape:
            return
        self._shape = shape
        self.container.clear()
        with self.container:
            self._build()

    def _build(self) -> None:
        with ui.row().classes("w-full items-center"):
            ui.label("Sources").classes("text-sm font-medium")
            ui.space()
            ui.button("Link CSV", icon="add_link", on_click=self.link).props(
                "flat dense no-caps size=sm"
            ).mark("link-csv")
        if not self._shape:
            ui.label("No data source. Link a CSV file to print one label for each row.").classes(
                "text-xs text-grey-7"
            )
        for index, (source_id, name, path, count, problem) in enumerate(self._shape):
            with (
                ui.card().props("flat bordered").classes("w-full p-2 gap-0").mark(f"source-{index}")
            ):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.label(name).classes("text-sm font-medium flex-1 min-w-0 truncate")
                    ui.button(
                        icon="refresh", on_click=lambda i=source_id: self.read_again(i)
                    ).props("flat dense round size=sm").tooltip("Read the file again").mark(
                        f"source-{index}-refresh"
                    )
                    ui.button(icon="delete", on_click=lambda i=source_id: self.remove(i)).props(
                        "flat dense round size=sm"
                    ).tooltip("Remove the source").mark(f"source-{index}-remove")
                ui.label(path).classes("text-xs text-grey-7 break-all")
                if problem:
                    ui.label(problem).classes("text-xs text-red-9").mark(f"source-{index}-problem")
                else:
                    records = f"{count} record{'' if count == 1 else 's'}"
                    ui.label(records).classes("text-xs").mark(f"source-{index}-records")

    # ---- actions

    async def link(self) -> None:
        file = await self.pick_csv()
        if file is None:
            return
        try:
            source = self.session().csv_source(file)
        except (OSError, SourceUnavailable, ValueError) as error:
            ui.notify(f"{file.name} cannot be linked: {error}", type="negative")
            return
        self._run(AddSource(source, f'Link "{source.name}"'))

    def read_again(self, source_id: str) -> None:
        self.session().data.refresh_source(source_id)
        self.source_read()
        self.refresh()

    async def remove(self, source_id: str) -> None:
        document = self.session().document
        source = next(s for s in document.sources if s.id == source_id)
        fields = [v for v in document.variables if v.source == source_id]
        if fields:
            names = names_text([v.name for v in fields])
            used = variable_uses(document, {v.id for v in fields})
            detail = (
                f"Its fields {names} are removed too"
                if len(fields) > 1
                else (f"Its field {names} is removed too")
            )
            detail += ", also from the text and barcodes that use them." if used else "."
            with ui.dialog() as dialog, ui.card().mark("remove-source-dialog"):
                ui.label(f'Remove the source "{source.name}"?').classes("text-base")
                ui.label(detail).classes("text-grey-8")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=lambda: dialog.submit(False)).props("flat").mark(
                        "remove-source-cancel"
                    )
                    ui.button("Remove", on_click=lambda: dialog.submit(True)).props(
                        "color=negative"
                    ).mark("remove-source-confirm")
            confirmed = await dialog
            dialog.delete()  # a closed dialog stays on the page otherwise
            if not confirmed:
                return
        self._run(RemoveVariables([v.id for v in fields], source_id, f'Remove "{source.name}"'))

    def _run(self, command: Command) -> None:
        try:
            self.execute(command)
        except EditError as error:
            ui.notify(str(error), type="negative")
