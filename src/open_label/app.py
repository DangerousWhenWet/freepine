"""NiceGUI application shell."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from nicegui import Client, app, context, ui

from open_label import __version__, files
from open_label.canvas import LabelCanvas
from open_label.editing.commands import Command, Compound, EditError, SetProperties
from open_label.files import DocumentFiles, display_name
from open_label.preview import PreviewDialog
from open_label.properties import PropertiesPanel
from open_label.render.scene import Scene, build_scene, canvas_data
from open_label.session import DocumentSession
from open_label.text.fonts import default_library

TITLE = "OpenLabel"
WINDOW_SIZE = (1280, 800)
NEW_LABEL_SIZE = (62.0, 29.0)  # mm

# Fields a canvas gesture can change, and the kind of change they stand for.
CANVAS_FIELDS = {
    "x": "Move",
    "y": "Move",
    "rotation": "Rotate",
    "width": "Resize",
    "height": "Resize",
}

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
    """The page for the open document: header, canvas and footer."""

    def __init__(self, session: DocumentSession, open_error: str | None = None) -> None:
        self.session = session
        self.open_error = open_error
        self.record = 0
        self.fonts = default_library()
        self.files: DocumentFiles = files.make_files()
        self.canvas: LabelCanvas | None = None
        self.title: ui.label | None = None
        self.undo_button: ui.button | None = None
        self.redo_button: ui.button | None = None
        self.preview: PreviewDialog | None = None
        self.client: Client | None = None
        self.selection: list[str] = []
        self.scope: str | None = None
        self.properties: PropertiesPanel | None = None
        self.last_scene: Scene | None = None

    # ------------------------------------------------------------ state

    @property
    def record_count(self) -> int:
        sources = self.session.document.sources
        return self.session.data.record_count(sources[0].id) if sources else 0

    def scene(self, record: int, dpi: float | None = None) -> Scene:
        """The scene of one record. With `dpi`, barcode modules snap to printer dots."""
        values = self.session.data.values(record)
        return build_scene(self.session.document, values, self.fonts, dpi)

    def problems(self) -> list[str]:
        messages = [self.open_error] if self.open_error else []
        for source in self.session.document.sources:
            state = self.session.data.sources.get(source.id)
            if state is not None and state.problem:
                messages.append(f"{source.name}: {state.problem} Showing provisional values.")
        return messages

    def load(self, session: DocumentSession, open_error: str | None = None) -> None:
        """Show another document."""
        global _session, _open_error
        _session, _open_error = session, open_error
        self.session, self.open_error, self.record = session, open_error, 0
        self.selection, self.scope = [], None
        if self.canvas is not None:
            self.canvas.select([])
        if self.properties is not None:
            self.properties.show([])
        session.history.on_change(self.history_changed)
        self.record_selector.refresh()
        self.footer_messages.refresh()
        self.history_changed()

    def history_changed(self) -> None:
        self.update_title()
        if self.undo_button is not None and self.redo_button is not None:
            history = self.session.history
            self.undo_button.set_enabled(history.can_undo)
            self.redo_button.set_enabled(history.can_redo)
        self.redraw()

    def update_title(self) -> None:
        name = display_name(self.session)
        mark = " \u2022" if self.session.history.modified else ""  # bullet: unsaved changes
        if self.title is not None:
            self.title.text = name + mark
        if self.client is not None:
            with self.client:
                ui.page_title(f"{name}{mark} - {TITLE}")
        if app.native.main_window is not None:
            app.native.main_window.set_title(f"{name}{mark} - {TITLE}")

    def show_record(self, record: int) -> None:
        count = self.record_count
        self.record = min(max(record, 0), max(count - 1, 0))
        self.record_selector.refresh()
        self.redraw()

    def canvas_selected(self, ids: list[str], scope: str | None) -> None:
        self.selection, self.scope = ids, scope
        if self.properties is not None:
            self.properties.show(ids)

    def canvas_edited(self, changes: list[dict]) -> None:
        """Apply one canvas gesture as one undo step. A gesture that changed nothing
        (a click, or a drag back to the start) leaves no history entry."""
        try:
            command = self._gesture_command(changes)
            if command is not None:
                self.session.history.execute(command)
                return
        except EditError as error:
            ui.notify(str(error), type="negative")
        self.redraw()  # put the canvas back where the model is

    def _gesture_command(self, changes: list[dict]) -> Command | None:
        document = self.session.document
        commands: list[Command] = []
        kinds: set[str] = set()
        for change in changes:
            element = document.find(change["id"])
            if element is None:
                continue
            updates = {}
            for name in CANVAS_FIELDS:
                if name in change and hasattr(element, name):
                    value = round(float(change[name]), 4)
                    difference = value - getattr(element, name)
                    if name == "rotation":  # 350 and -10 degrees are the same
                        value = round(value % 360, 4)
                        difference = (difference + 180) % 360 - 180
                    if abs(difference) > 1e-4:
                        updates[name] = value
            if updates:
                kinds |= {CANVAS_FIELDS[name] for name in updates}
                commands.append(SetProperties.build(document, element.id, **updates))
        if not commands:
            return None
        label = "Rotate" if "Rotate" in kinds else "Resize" if "Resize" in kinds else "Move"
        return Compound(commands, label)

    def redraw(self) -> None:
        self.last_scene = self.scene(self.record)
        data, outlines = canvas_data(self.last_scene, self.fonts)
        if self.canvas is not None:
            self.canvas.show(data, outlines)
        if self.properties is not None:
            self.properties.refresh()

    # ------------------------------------------------------------ file commands

    async def keep_changes_safe(self) -> bool:
        """Before the document is replaced: True when it is safe to continue."""
        if not self.session.history.modified:
            return True
        answer = await files.ask_to_save(display_name(self.session))
        if answer == "save":
            return await self.save()
        return answer == "discard"

    async def new(self) -> None:
        if await self.keep_changes_safe():
            self.load(DocumentSession.new(*NEW_LABEL_SIZE))

    async def open(self) -> None:
        if not await self.keep_changes_safe():
            return
        try:
            session = await self.files.open()
        except (OSError, ValueError) as error:
            ui.notify(f"The document cannot be opened: {error}", type="negative")
            return
        if session is not None:
            self.load(session)

    async def save(self, save_as: bool = False) -> bool:
        try:
            saved = await self.files.save(self.session, save_as)
        except (OSError, ValueError) as error:
            ui.notify(f"The document cannot be saved: {error}", type="negative")
            return False
        if saved:
            self.history_changed()
        return saved

    # ------------------------------------------------------------ page parts

    @ui.refreshable_method
    def record_selector(self) -> None:
        if not self.session.document.sources:
            return
        count = self.record_count
        with ui.row().classes("items-center gap-0").mark("record-selector"):
            ui.label("Record").classes("text-sm mr-1")
            ui.button(
                icon="chevron_left", on_click=lambda: self.show_record(self.record - 1)
            ).props("flat dense round color=white").mark("previous-record")
            ui.label(f"{self.record + 1} / {count}" if count else "no records").classes(
                "text-sm"
            ).mark("record-number")
            ui.button(
                icon="chevron_right", on_click=lambda: self.show_record(self.record + 1)
            ).props("flat dense round color=white").mark("next-record")

    @ui.refreshable_method
    def footer_messages(self) -> None:
        for message in self.problems():
            ui.label(message).classes("text-orange-9").mark("problem")

    def build(self) -> None:
        self.client = context.client
        flat = "flat dense color=white"
        with ui.header().classes("items-center gap-2 py-1"):
            ui.label(TITLE).classes("text-lg font-medium").mark("app-title")
            self.title = ui.label().classes("text-sm opacity-80").mark("document-title")
            ui.space()
            self.record_selector()
            ui.button("New", icon="note_add", on_click=self.new).props(flat).mark("new")
            ui.button("Open", icon="folder_open", on_click=self.open).props(flat).mark("open")
            ui.button("Save", icon="save", on_click=self.save).props(flat).mark("save")
            ui.button(icon="save_as", on_click=lambda: self.save(save_as=True)).props(flat).tooltip(
                "Save as"
            ).mark("save-as")
            self.undo_button = ui.button(icon="undo", on_click=self.session_undo).props(flat)
            self.undo_button.tooltip("Undo").mark("undo")
            self.redo_button = ui.button(icon="redo", on_click=self.session_redo).props(flat)
            self.redo_button.tooltip("Redo").mark("redo")
            self.preview = PreviewDialog(
                self.scene,
                lambda: self.record_count,
                lambda: self.record,
                self.fonts,
                lambda: self.session.path.stem if self.session.path else "label",
            )
            ui.button("Preview", icon="preview", on_click=self.preview.open).props(flat).mark(
                "open-preview"
            )
            ui.button("Print", icon="print").props(flat).disable()

        with ui.right_drawer(fixed=True, bordered=True).props("width=300").mark("properties-panel"):
            ui.label("Properties").classes("text-base font-medium")
            self.properties = PropertiesPanel(
                lambda: self.session.document,
                lambda: self.session.history,
                lambda: self.last_scene,
                self.fonts.families,
            )
            self.properties.build()

        ui.query(".nicegui-content").classes("p-0")
        area = ui.element("div").classes("w-full bg-grey-3").style("height: calc(100vh - 66px)")
        with area.mark("canvas-area"):
            self.canvas = LabelCanvas(self.canvas_selected, self.canvas_edited)
            self.canvas.classes("w-full h-full").mark("label-canvas")

        with ui.footer().classes("py-0 px-2 bg-grey-2 text-grey-8 text-xs gap-4"):
            ui.label(f"{TITLE} {__version__}")
            self.footer_messages()

        self.load(self.session, self.open_error)

    def session_undo(self) -> None:
        self.session.history.undo()

    def session_redo(self) -> None:
        self.session.history.redo()


def root() -> None:
    """Build the main page."""
    session = _current_session()
    LabelView(session, _open_error).build()


def configure_native_backend() -> None:
    """Select the pywebview backend for this platform.

    Linux uses Qt through PySide6 (LGPL). PyQt6 is GPL, so it must not be used.
    Windows uses the pywebview default (Edge WebView2).
    """
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyside6")
        app.native.start_args["gui"] = "qt"


def run(
    *, native: bool = True, port: int | None = None, file: str | None = None, show: bool = True
) -> None:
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
        ui.run(root, title=TITLE, host="127.0.0.1", port=port or 8080, reload=False, show=show)
