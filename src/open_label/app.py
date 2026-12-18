"""NiceGUI application shell."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from nicegui import app, ui

from open_label import __version__
from open_label.canvas import LabelCanvas
from open_label.preview import PreviewDialog
from open_label.render.scene import Scene, build_scene, canvas_data
from open_label.session import DocumentSession
from open_label.text.fonts import default_library

TITLE = "open-label"
WINDOW_SIZE = (1280, 800)
NEW_LABEL_SIZE = (62.0, 29.0)  # mm

_document_path: Path | None = None
_session: DocumentSession | None = None
_open_error: str | None = None


def set_document(path: str | os.PathLike | None) -> None:
    """Choose the document that the page shows. It is opened on first use."""
    global _document_path, _session, _open_error
    _document_path = Path(path) if path is not None else None
    _session = None
    _open_error = None


def _current_session() -> DocumentSession:
    global _session, _open_error
    if _session is None:
        if _document_path is not None:
            try:
                _session = DocumentSession.open(_document_path)
            except (OSError, ValueError) as error:
                _open_error = f"{_document_path.name} cannot be opened: {error}"
        if _session is None:
            _session = DocumentSession.new(*NEW_LABEL_SIZE)
    return _session


class LabelView:
    """The canvas and the record selector for one open document."""

    def __init__(self, session: DocumentSession) -> None:
        self.session = session
        self.record = 0
        self.fonts = default_library()
        self.canvas: LabelCanvas | None = None
        self.record_label: ui.label | None = None

    @property
    def record_count(self) -> int:
        sources = self.session.document.sources
        return self.session.data.record_count(sources[0].id) if sources else 0

    def show_record(self, record: int) -> None:
        count = self.record_count
        self.record = min(max(record, 0), max(count - 1, 0))
        if self.record_label is not None:
            self.record_label.text = f"{self.record + 1} / {count}" if count else "no records"
        self.redraw()

    def scene(self, record: int, dpi: float | None = None) -> Scene:
        """The scene of one record. With `dpi`, barcode modules snap to printer dots."""
        values = self.session.data.values(record)
        return build_scene(self.session.document, values, self.fonts, dpi)

    def redraw(self) -> None:
        data, outlines = canvas_data(self.scene(self.record), self.fonts)
        if self.canvas is not None:
            self.canvas.show(data, outlines)

    def problems(self) -> list[str]:
        messages = []
        for source in self.session.document.sources:
            state = self.session.data.sources.get(source.id)
            if state is not None and state.problem:
                messages.append(f"{source.name}: {state.problem} Showing provisional values.")
        return messages


def root() -> None:
    """Build the main page."""
    session = _current_session()
    view = LabelView(session)
    title = session.path.name if session.path else "Untitled"

    with ui.header().classes("items-center gap-2 py-1"):
        ui.label(TITLE).classes("text-lg font-medium").mark("app-title")
        ui.label(title).classes("text-sm opacity-80").mark("document-title")
        ui.space()
        if session.document.sources:
            with ui.row().classes("items-center gap-0").mark("record-selector"):
                ui.label("Record").classes("text-sm mr-1")
                ui.button(
                    icon="chevron_left", on_click=lambda: view.show_record(view.record - 1)
                ).props("flat dense round color=white").mark("previous-record")
                view.record_label = ui.label().classes("text-sm").mark("record-number")
                ui.button(
                    icon="chevron_right", on_click=lambda: view.show_record(view.record + 1)
                ).props("flat dense round color=white").mark("next-record")
        for name, icon in [("New", "note_add"), ("Open", "folder_open"), ("Save", "save")]:
            ui.button(name, icon=icon).props("flat dense color=white").disable()
        preview = PreviewDialog(
            view.scene,
            lambda: view.record_count,
            lambda: view.record,
            view.fonts,
            session.path.stem if session.path else "label",
        )
        ui.button("Preview", icon="preview", on_click=preview.open).props(
            "flat dense color=white"
        ).mark("open-preview")
        ui.button("Print", icon="print").props("flat dense color=white").disable()

    with ui.right_drawer(fixed=True, bordered=True).props("width=300").mark("properties-panel"):
        ui.label("Properties").classes("text-base font-medium")
        ui.label("Nothing selected.").classes("text-grey-7")

    ui.query(".nicegui-content").classes("p-0")
    area = ui.element("div").classes("w-full bg-grey-3").style("height: calc(100vh - 66px)")
    with area.mark("canvas-area"):
        view.canvas = LabelCanvas().classes("w-full h-full").mark("label-canvas")

    with ui.footer().classes("py-0 px-2 bg-grey-2 text-grey-8 text-xs gap-4"):
        ui.label(f"open-label {__version__}")
        for message in ([_open_error] if _open_error else []) + view.problems():
            ui.label(message).classes("text-orange-9").mark("problem")

    view.show_record(0)


def configure_native_backend() -> None:
    """Select the pywebview backend for this platform.

    Linux uses Qt through PySide6 (LGPL). PyQt6 is GPL, so it must not be used.
    Windows uses the pywebview default (Edge WebView2).
    """
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyside6")
        app.native.start_args["gui"] = "qt"


def run(*, native: bool = True, port: int | None = None, file: str | None = None) -> None:
    set_document(file)
    if native:
        configure_native_backend()
        ui.run(
            root,
            title=TITLE,
            native=True,
            window_size=WINDOW_SIZE,
            port=port,
            reload=False,
            show_welcome_message=False,
        )
    else:
        ui.run(root, title=TITLE, host="127.0.0.1", port=port or 8080, reload=False)
