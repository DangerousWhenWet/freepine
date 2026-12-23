"""NiceGUI application shell."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import inspect
import os
import re
import sys
import time
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path

from fastapi import Response
from nicegui import Client, app, background_tasks, context, core, ui
from nicegui import run as nicegui_run

from freepine import files, local_access, recovery, theme, units
from freepine.canvas import LabelCanvas
from freepine.data import credentials, network, sql_source, trust
from freepine.data.dataset import Value
from freepine.data_panel import DataPanel
from freepine.dialogs import Frame
from freepine.document.model import Asset, GroupElement, Media, SqlSource, TableElement
from freepine.editing import arrange, elements, tables
from freepine.editing.commands import (
    AddAsset,
    Command,
    Compound,
    EditError,
    InsertElement,
    SetGuides,
    SetProperties,
)
from freepine.files import DocumentFiles, display_name
from freepine.layers_panel import LayersPanel
from freepine.media.library import MediaLibrary, builtin_entries
from freepine.media_dialog import NEW_MEDIA_ID, NewDialog
from freepine.preview import PreviewDialog
from freepine.print_dialog import PrintDialog
from freepine.printing import jobs
from freepine.printing.compose import safe_area
from freepine.printing.planner import expression_problems
from freepine.printing.profiles import Profile, ProfileError, ProfileStore, media_key
from freepine.printing.settings import PrintSettings
from freepine.printing.state import LabelState
from freepine.properties import PropertiesPanel
from freepine.render import images
from freepine.render.chosen import used_file
from freepine.render.scene import IMAGE_ROUTE, Scene, build_scene, canvas_data
from freepine.revision import display_version
from freepine.session import DocumentSession
from freepine.sql_dialog import SqlDialog
from freepine.text.fonts import default_library
from freepine.text.missing import missing_fonts, missing_message
from freepine.units import Unit, stock_unit
from freepine.update_dialog import UpdateDialog
from freepine.window_guard import UNSAVED_MARK, guard_window

TITLE = "Freepine"
ASSETS = Path(__file__).parent / "assets"
WINDOW_SIZE = (1280, 800)
NEW_MEDIA = next(e.media for e in builtin_entries() if e.id == NEW_MEDIA_ID)  # 62 x 29 mm roll
NUDGE_MERGE_SECONDS = 1.5  # arrow-key moves closer together than this are one undo step

ALIGN_ITEMS = (
    ("left", "align_horizontal_left", "Align left"),
    ("center", "align_horizontal_center", "Align centers"),
    ("right", "align_horizontal_right", "Align right"),
    ("top", "align_vertical_top", "Align top"),
    ("middle", "align_vertical_center", "Align middles"),
    ("bottom", "align_vertical_bottom", "Align bottom"),
)
STACK_ITEMS = (
    ("front", "flip_to_front", "Bring to front", "Ctrl+Shift+]"),
    ("forward", "arrow_upward", "Bring forward", "Ctrl+]"),
    ("backward", "arrow_downward", "Send backward", "Ctrl+["),
    ("back", "flip_to_back", "Send to back", "Ctrl+Shift+["),
)
FLAG_ITEMS = (  # ADR-0042
    ("Lock", "lock", "locked", True, "lock", "unlocked"),
    ("Unlock", "lock_open", "locked", False, "unlock", "locked"),
    ("Do not print", "print_disabled", "do_not_print", True, "no-print", "printed"),
    ("Print", "print", "do_not_print", False, "print-again", "unprinted"),
)
DISTRIBUTE_ITEMS = (
    ("horizontal", "horizontal_distribute", "Distribute horizontally"),
    ("vertical", "vertical_distribute", "Distribute vertically"),
)

# Fields a canvas gesture can change, and the kind of change they stand for.
CANVAS_FIELDS = {
    "x": "Move",
    "y": "Move",
    "rotation": "Rotate",
    "width": "Resize",
    "height": "Resize",
    "dx": "Resize",
    "dy": "Resize",
}
SHAPE_ITEMS = (
    ("rectangle", "crop_square", "Rectangle"),
    ("rounded", "rounded_corner", "Rounded rectangle"),
    ("ellipse", "circle", "Ellipse"),
    ("polygon", "hexagon", "Polygon"),
    ("line", "horizontal_rule", "Line"),
    ("arrow", "arrow_right_alt", "Arrow"),
)

_clip: elements.Clip | None = None  # copied elements, shared by all windows
_document_path: Path | None = None
_session: DocumentSession | None = None
_open_error: str | None = None
_recovery = recovery.RecoveryWriter()
_recovery_timer: asyncio.TimerHandle | None = None
_recovery_offered = False
RECOVERY_DELAY = 3.0  # seconds after the last change


def _schedule_recovery() -> None:
    """Write the recovery copy a few seconds after the last change (ADR-0018)."""
    global _recovery_timer
    if _recovery_timer is not None:
        _recovery_timer.cancel()
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _recovery_timer = loop.call_later(RECOVERY_DELAY, _write_recovery)


def _write_recovery() -> None:
    global _recovery_timer
    _recovery_timer = None
    if _session is None:
        return
    try:
        _recovery.update(_session)
    except (OSError, ValueError) as error:
        print(f"Freepine: the recovery copy cannot be written: {error}", file=sys.stderr)


def _final_recovery() -> None:
    """On exit, keep a copy only of changes that were neither saved nor dropped."""
    if _recovery_timer is not None:
        _recovery_timer.cancel()
    _write_recovery()


app.on_shutdown(_final_recovery)


IMMUTABLE = {"Cache-Control": "max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}


@functools.lru_cache(maxsize=64)
def _drawn_png(sha: str, width: float, height: float, fit: str) -> bytes:
    data = _image_data(sha)
    assert data is not None
    return images.canvas_png(sha, data, width, height, images.sniff(data) or "", fit)


def _image_data(sha: str) -> bytes | None:
    """An image of the open label, or a file that data chose for a label (ADR-0043)."""
    data = _current_session().package.assets.get(sha)
    if data is None and (used := used_file(sha)) is not None:
        try:
            return used.data
        except (OSError, images.ImageError):  # the file changed or is gone
            return None
    return data


@app.get(IMAGE_ROUTE + "/{name}")
def _image_route(name: str, w: float = 0, h: float = 0, fit: str = "") -> Response:
    """Image bytes for the canvas, by SHA-256: PNG and JPEG as stored, SVG and images that
    do not fill their box as a PNG drawn by Skia (render/images.py). The browser never gets
    SVG markup."""
    match = re.fullmatch(r"([0-9a-f]{64})(\.png)?", name)
    data = _image_data(match.group(1)) if match else None
    if match is None or data is None:
        return Response(status_code=404)
    media_type = images.sniff(data)
    if media_type not in images.MEDIA_TYPES:
        return Response(status_code=404)
    if match.group(2):
        fit = fit or "stretch"
        sizes = 0 < w <= 10_000 and 0 < h <= 10_000
        if not sizes or fit not in ("contain", "cover", "stretch"):
            return Response(status_code=404)
        png = _drawn_png(match.group(1), w, h, fit)
        return Response(png, media_type="image/png", headers=IMMUTABLE)
    if media_type == "image/svg+xml":
        return Response(status_code=404)
    return Response(data, media_type=media_type, headers=IMMUTABLE)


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
            _session = DocumentSession.new(NEW_MEDIA)
    return _session


def _close_dialog(dialog: ui.dialog) -> None:
    dialog.close()
    dialog.delete()


def _tool(icon: str | None, tip: str, action: Callable, marker: str, label: str = "") -> ui.button:
    return (
        ui.button(label, icon=icon, on_click=action, color=None)
        .props(f'flat dense no-caps aria-label="{tip}"')
        .mark(marker)
        .tooltip(tip)
    )


class LabelView:
    """The page for the open document: header, canvas and footer."""

    def __init__(self, session: DocumentSession, open_error: str | None = None) -> None:
        self.session = session
        session.data.waiting = self._lookups_waiting
        self.open_error = open_error
        self.record = 0
        self.fonts = default_library()
        self.files: DocumentFiles = files.make_files()
        self.canvas: LabelCanvas | None = None
        self.title: ui.label | None = None
        self.undo_button: ui.button | None = None
        self.redo_button: ui.button | None = None
        self.preview: PreviewDialog | None = None
        self.print_dialog: PrintDialog | None = None
        self.new_dialog: NewDialog | None = None
        self.library = MediaLibrary()
        self.print_backend = jobs.make_backend()
        self.print_settings = PrintSettings()
        self.printable_button: ui.button | None = None
        self.printable_menu: ui.menu | None = None
        self._queues: list[str] | None = None  # the installed printers, read when needed
        self._default_queue: str | None = None
        self.client: Client | None = None
        self.selection: list[str] = []
        self.scope: str | None = None
        self.properties: PropertiesPanel | None = None
        self.data_panel: DataPanel | None = None
        self._not_now: set[str] = set()  # queries the user did not let run yet (ADR-0028)
        self._reading = False  # Excel files and server queries are read in the background
        self.context_needs: list[tuple[ui.menu_item, str]] = []
        self.snap_button: ui.button | None = None
        self.fit_button: ui.button | None = None
        self.zoom_label: ui.label | None = None
        self.snap = True
        self.show_hidden = True  # elements whose condition is false, faded (ADR-0040)
        self.editing_hidden: set[str] = set()  # the layers panel's eye: a view setting
        self.layers: LayersPanel | None = None
        self.rail_tools: dict[str, ui.button] = {}
        self._last_nudge = 0.0
        self._typing: tuple[tuple, list] | None = None  # the cell being edited, and its first runs
        self._typed = False  # its text changed already: more typing joins that undo step
        self.last_scene: Scene | None = None

    # ------------------------------------------------------------ state

    @property
    def record_count(self) -> int:
        """The rows of the driving source (ADR-0037)."""
        return self.session.data.records()

    def scene(
        self,
        record: int,
        dpi: float | None = None,
        overrides: Mapping[str, Value] | None = None,
        editor: bool = False,
    ) -> Scene:
        """The scene of one record. With `dpi`, barcode modules snap to printer dots.
        `overrides` replaces values, for example the counter numbers of a print job. The
        `editor` scene keeps elements that do not print, marked (ADR-0040, ADR-0042)."""
        values = {**self.session.data.values(record), **(overrides or {})}
        return build_scene(
            self.session.document,
            values,
            self.fonts,
            dpi,
            self.session.images,
            keep_hidden=editor and self.show_hidden,
            keep_unprinted=editor,
            left_out=self.editing_hidden if editor else (),
        )

    def problems(self) -> list[str]:
        messages = [self.open_error] if self.open_error else []
        for source in self.session.document.sources:
            state = self.session.data.sources.get(source.id)
            if state is not None and state.problem:
                messages.append(f"{source.name}: {state.problem} Showing provisional values.")
            elif state is not None:
                messages.extend(f"{source.name}: {w}" for w in state.warnings)
        messages += self.session.document.incomplete_lookups()
        messages += expression_problems(self.session.document)  # ADR-0040
        messages += self.session.data.duplicate_warnings()
        missing = missing_fonts(self.session.document, default_library())
        if missing:
            messages.append(missing_message(missing))
        return messages

    def load(self, session: DocumentSession, open_error: str | None = None) -> None:
        """Show another document."""
        global _session, _open_error
        _session, _open_error = session, open_error
        self.session, self.open_error, self.record = session, open_error, 0
        self.selection, self.scope = [], None
        if self.canvas is not None:
            self.canvas.select([])
            self.canvas.fit()
        if self.properties is not None:
            self.properties.show([])
        session.history.on_change(self.history_changed)
        self.record_selector.refresh()
        self.history_changed()
        self._not_now = set()
        self.review_queries()

    def review_queries(self) -> None:
        """Ask about network folders (#419), then about the SQL queries that have not run,
        one after the other (ADR-0028): whether a query may run, then a missing password."""
        for user_of, path in self.session.network_paths():
            if f"network:{network.share(path)}" not in self._not_now:
                self.ask_network(user_of, path)
                return
        for source in self.session.untrusted_sources():
            if trust.key(source, self.session.data.document_dir) not in self._not_now:
                self.ask_trust(source.id)
                return
        for source in self.session.password_sources():
            if "password:" + credentials.account(source) not in self._not_now:
                self.ask_password(source.id)
                return
        self.schedule_reads()

    def ask_about(self, source_id: str) -> None:
        """Refresh of a source that waits for the user: ask what it waits for."""
        state = self.session.data.sources.get(source_id)
        if state is not None and state.network is not None:
            source = next(s for s in self.session.document.sources if s.id == source_id)
            self.ask_network(f'The source "{source.name}"', state.network)
        elif state is not None and state.untrusted:
            self.ask_trust(source_id)
        elif state is not None and state.needs_password:
            self.ask_password(source_id)

    def schedule_reads(self) -> None:
        """Read the pending Excel files and server queries off the UI thread."""
        data = self.session.data
        if (data.pending() or data.pending_keys()) and not self._reading:
            self._reading = True
            client = self.client or context.client
            background_tasks.create(self.read_pending(client), name="read sources")

    def _lookups_waiting(self) -> None:
        """A lookup query waits for a background read (ADR-0037). The values can be
        computed off the UI thread, for example for a large print job."""
        if self.client is not None and core.loop is not None:
            core.loop.call_soon_threadsafe(self.schedule_reads)

    async def read_pending(self, client: Client) -> None:
        """Run in a background task: the UI changes need the page's client as context."""
        try:
            while (pending := self.session.data.pending()) or self.session.data.pending_keys():
                data = self.session.data
                for source in pending:
                    state = await nicegui_run.io_bound(data.read_pending, source)
                    if data is not self.session.data:
                        return  # another document was opened meanwhile
                    data.store(source, state)
                for source, values in data.pending_keys():  # lookups for records (ADR-0037)
                    state = await nicegui_run.io_bound(data.read_key, source, values)
                    if data is not self.session.data:
                        return
                    data.store_key(source, values, state)
                with client:
                    self.source_read()
                    if self.data_panel is not None:
                        self.data_panel.refresh()
        finally:
            self._reading = False
        with client:
            self.review_queries()

    def ask_network(self, user_of: str, path: Path) -> None:
        """Ask before Freepine looks for a file on a server that the label names (#419)."""
        folder = network.share(path)

        def answer(allow: bool) -> None:
            _close_dialog(dialog)
            if allow:
                self.session.allow_network(path)
                self.source_read()
                if self.data_panel is not None:
                    self.data_panel.refresh()
            else:
                self._not_now.add(f"network:{folder}")
            self.review_queries()

        with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[32rem] max-w-full"):
            dialog.mark("network-dialog")
            ui.label("This label uses a network folder").classes("text-lg")
            ui.label(f"{user_of} is in this network folder:").classes("text-grey-8")
            ui.label(folder).classes("text-sm font-medium break-all").mark("network-folder")
            ui.label(f"Path: {path}").classes("text-sm break-all").mark("network-path")
            ui.label(
                "To read it, Windows connects to that server and can send your Windows login. "
                "Allow it only if you know the server. Freepine remembers this on this computer."
            ).classes("text-grey-8")
            with ui.row().classes("w-full justify-end"):
                ui.button("Not now", on_click=lambda: answer(False)).props("flat").mark(
                    "network-not-now"
                )
                ui.button("Allow this folder", on_click=lambda: answer(True)).props(
                    "color=primary"
                ).mark("network-allow")
        dialog.open()

    def ask_password(self, source_id: str) -> None:
        """Ask for the password of a connection and keep it in the keyring."""
        source = next(s for s in self.session.document.sources if s.id == source_id)
        assert isinstance(source, SqlSource)

        def answer(password: str | None) -> None:
            if password is None:
                _close_dialog(dialog)
                self._not_now.add("password:" + credentials.account(source))
                self.review_queries()
                return
            try:
                credentials.store(source, password)
            except credentials.CredentialsError as error:
                ui.notify(str(error), type="negative")
                return
            _close_dialog(dialog)
            self.session.data.refresh_source(source_id)
            self.review_queries()

        with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[28rem] max-w-full"):
            dialog.mark("password-dialog")
            ui.label("Password").classes("text-lg")
            ui.label(f'"{source.name}" needs the password for {sql_source.place(source)}.')
            for detail in sql_source.details(source, self.session.data.document_dir):
                ui.label(detail).classes("text-sm").mark("password-detail")
            ui.label("Freepine keeps it in the keyring of this computer, not in the file.").classes(
                "text-xs text-grey-7"
            )
            field = ui.input("Password", password=True).props("dense autofocus").classes("w-full")
            field.mark("password-field").on("keydown.enter", lambda: answer(field.value or ""))
            with ui.row().classes("w-full justify-end"):
                ui.button("Not now", on_click=lambda: answer(None)).props("flat").mark(
                    "password-not-now"
                )
                ui.button("OK", on_click=lambda: answer(field.value or "")).props(
                    "color=primary"
                ).mark("password-ok")
        dialog.open()

    def ask_trust(self, source_id: str) -> None:
        """Show a query and ask whether it may run."""
        source = next(s for s in self.session.document.sources if s.id == source_id)
        assert isinstance(source, SqlSource)

        def answer(always: bool | None) -> None:
            _close_dialog(dialog)
            if always is None:
                self._not_now.add(trust.key(source, self.session.data.document_dir))
            else:
                self.session.allow_query(source_id, always)
                self.source_read()
                if self.data_panel is not None:
                    self.data_panel.refresh()
            self.review_queries()  # also starts the reads

        with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[36rem] max-w-full"):
            dialog.mark("trust-dialog")
            ui.label("This label reads a database").classes("text-lg")
            ui.label(
                f'Check the query of "{source.name}" before it runs. {sql_source.access(source)}'
            ).classes("text-grey-8").mark("trust-access")
            ui.label(sql_source.place(source)).classes("text-sm font-medium").mark("trust-place")
            for detail in sql_source.details(source, self.session.data.document_dir):
                ui.label(detail).classes("text-sm").style("overflow-wrap: anywhere").mark(
                    "trust-detail"
                )
            ui.code(source.query, language="sql").classes("w-full").mark("trust-query")
            if source.parameters:
                values = ", ".join(f"{p.name} = {p.value!r}" for p in source.parameters)
                ui.label(f"Parameters: {values}").classes("text-sm")
            with ui.row().classes("w-full justify-end"):
                ui.button("Not now", on_click=lambda: answer(None)).props("flat").mark(
                    "trust-not-now"
                )
                ui.button("Run once", on_click=lambda: answer(False)).props("outline").mark(
                    "trust-once"
                )
                ui.button("Always for this query", on_click=lambda: answer(True)).props(
                    "color=primary"
                ).mark("trust-always")
        dialog.open()

    def source_read(self) -> None:
        """A source was read again: its values and record count may have changed."""
        self.show_record(self.record)
        self.schedule_reads()
        if self.print_dialog:
            self.print_dialog.data_changed()

    def counters_changed(self, state: LabelState) -> None:
        """A job, a test print or a new history changed a label's state file. The editor
        shows the new numbers if that label is still open (#189)."""
        if state is not self.session.state:
            return
        for problem in self.session.update_counters():
            ui.notify(problem, type="warning")
        self.redraw()
        if self.properties is not None:
            self.properties.refresh()
        if self.data_panel is not None:
            self.data_panel.refresh()

    def history_changed(self) -> None:
        present = [i for i in self.selection if self.session.document.find(i) is not None]
        if present != self.selection:  # undo removed a selected element
            self.selection = present
            if self.properties is not None:
                self.properties.show(present)
        self.session.data.sync()  # a linked or removed source
        self.schedule_reads()  # a new or changed server source
        self.record = min(self.record, max(self.record_count - 1, 0))
        self.record_selector.refresh()
        if self.data_panel is not None:
            self.data_panel.refresh()
        self.update_tools()
        self.update_title()
        if self.undo_button is not None and self.redo_button is not None:
            history = self.session.history
            self.undo_button.set_enabled(history.can_undo)
            self.redo_button.set_enabled(history.can_redo)
        self.redraw()
        _schedule_recovery()

    def update_title(self) -> None:
        name = display_name(self.session)
        mark = UNSAVED_MARK if self.session.history.modified else ""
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
        if self.data_panel:
            self.data_panel.form_editor.update_defaults()
        self.redraw()

    def canvas_selected(self, ids: list[str], scope: str | None) -> None:
        self.selection, self.scope = ids, scope
        if self.properties is not None:
            self.properties.show(ids)
        self.update_tools()
        self.selection_status.refresh()
        if self.layers is not None:
            self.layers.refresh()

    def set_selection(self, ids: list[str]) -> None:
        """Select elements from Python, for example the ones just added."""
        self.selection = list(ids)
        if self.canvas is not None:
            self.canvas.select(self.selection)
        if self.properties is not None:
            self.properties.show(self.selection)
        self.update_tools()
        self.selection_status.refresh()
        if self.layers is not None:
            self.layers.refresh()

    def hidden_while_editing(self) -> set[str]:
        """The elements that the layers panel hides, and that still exist."""
        present = {e.id for e in self.session.document.walk()}
        return self.editing_hidden & present

    def toggle_editing_hidden(self, element_id: str) -> None:
        """Hide an element on the canvas while editing, or show it again (ADR-0042). It
        is a view setting: not stored, not undone, and it does not change printing."""
        self.editing_hidden ^= {element_id}
        if element_id in self.editing_hidden:
            element = self.session.document.find(element_id)
            gone = {e.id for e in elements._walk(element)} if element else {element_id}
            self.selection = [i for i in self.selection if i not in gone]
        self.redraw()
        self.set_selection(self.selection)

    def show_all_elements(self) -> None:
        self.editing_hidden.clear()
        self.redraw()
        self.set_selection(self.selection)

    def run_command(self, command: Command) -> None:
        """Run a command from a panel and keep the selection."""
        self._run(lambda: (command, list(self.selection)))

    def update_tools(self) -> None:
        document = self.session.document
        roots = elements.selected_roots(document, self.selection)
        kind = roots[0].type if len(roots) == 1 else "select"
        for name, button in self.rail_tools.items():
            button.props["aria-pressed"] = str(
                name == kind or (name == "shape" and kind == "line")
            ).lower()
        state = {
            "any": bool(roots),
            "clip": _clip is not None,
            "two": len(roots) >= 2,
            "three": len(roots) >= 3,
            "group": any(isinstance(e, GroupElement) for e in roots),
            "unlocked": any(not e.locked for e in roots),
            "locked": any(e.locked for e in roots),
            "printed": any(not e.do_not_print for e in roots),
            "unprinted": any(e.do_not_print for e in roots),
        }
        for item, need in self.context_needs:
            item.set_enabled(state[need])

    # ------------------------------------------------------------ element commands

    def _parent(self) -> str | None:
        """New elements go into the entered group, or the top level."""
        scope = self.scope and self.session.document.find(self.scope)
        return scope.id if isinstance(scope, GroupElement) else None

    def _run(self, make: Callable[[], tuple[Command, list[str]]]) -> None:
        try:
            command, ids = make()
            self.session.history.execute(command)
        except EditError as error:
            ui.notify(str(error), type="negative")
            return
        self.set_selection(ids)

    def add_text(self) -> None:
        element = elements.new_text(self.session.document)
        self._run(lambda: (InsertElement(element, self._parent(), label="Add text"), [element.id]))
        if self.selection == [element.id] and self.properties is not None:
            self.inspector_tabs.set_value("Properties")
            if not self.inspector.value:
                self.toggle_inspector()
            self.properties.select_literal()

    def add_table(self) -> None:
        element = elements.new_table(self.session.document)
        self._run(lambda: (InsertElement(element, self._parent(), label="Add table"), [element.id]))

    def add_barcode(self, symbology: str) -> None:
        element = elements.new_barcode(self.session.document, symbology)
        self._run(
            lambda: (InsertElement(element, self._parent(), label="Add barcode"), [element.id])
        )

    def add_shape(self, kind: str) -> None:
        element = elements.new_shape(self.session.document, kind)
        label = "Add line" if kind in ("line", "arrow") else "Add shape"
        self._run(lambda: (InsertElement(element, self._parent(), label=label), [element.id]))

    async def add_image(self) -> None:
        try:
            picked = await self.files.pick_image()
        except (OSError, images.ImageError) as error:
            ui.notify(f"The image cannot be added: {error}", type="negative")
            return
        if picked is None:
            return
        name, data = picked
        try:
            info = images.inspect(data)
        except images.ImageError as error:
            ui.notify(f"{name} cannot be added: {error}", type="negative")
            return
        sha = hashlib.sha256(data).hexdigest()
        self.session.package.assets.setdefault(sha, data)  # bytes are kept by hash
        asset = Asset(sha256=sha, media_type=info.media_type, name=name)
        element = elements.new_image(self.session.document, sha, info.aspect)
        self._run(
            lambda: (
                Compound([AddAsset(asset), InsertElement(element, self._parent())], "Add image"),
                [element.id],
            )
        )

    def flag_selection(self, flag: str, on: bool) -> None:
        """Lock or unlock, or mark whether the selection prints (ADR-0042)."""
        ids = list(self.selection)
        self._run(lambda: (elements.set_flag(self.session.document, ids, flag, on), ids))

    def delete_selection(self) -> None:
        self._run(lambda: (elements.delete(self.session.document, self.selection), []))

    def duplicate_selection(self) -> None:
        self._run(lambda: elements.duplicate(self.session.document, self.selection))

    def copy_selection(self) -> None:
        global _clip
        if not any(self.session.document.find(i) for i in self.selection):
            return
        _clip = elements.copy(
            self.session.document, self.selection, self.session, self.session.package.assets
        )
        self.update_tools()

    def cut_selection(self) -> None:
        self.copy_selection()
        self.delete_selection()

    def canvas_guides(self, vertical: list[float], horizontal: list[float]) -> None:
        document = self.session.document
        before = len(document.guides.vertical) + len(document.guides.horizontal)
        after = len(vertical) + len(horizontal)
        label = (
            "Add guide" if after > before else "Remove guide" if after < before else "Move guide"
        )
        try:
            command = SetGuides.build(document, vertical, horizontal)
            command.label = label
            self.session.history.execute(command)
        except EditError as error:
            ui.notify(str(error), type="negative")
            self.redraw()

    def canvas_zoomed(self, percent: float, fit: bool) -> None:
        if self.zoom_label is not None:
            self.zoom_label.text = f"{percent:.0f} %"
        if self.fit_button is not None:
            self.fit_button.props["aria-pressed"] = str(fit).lower()

    def shortcut(self, action: str) -> None:
        """Carry out a keyboard shortcut from the canvas."""
        actions = {
            "inspector": self.toggle_inspector,
            "undo": self.session_undo,
            "redo": self.session_redo,
            "save": self.save,
            "save-as": lambda: self.save(save_as=True),
            "new": self.new,
            "open": self.open,
            "copy": self.copy_selection,
            "cut": self.cut_selection,
            "paste": self.paste,
            "duplicate": self.duplicate_selection,
            "delete": self.delete_selection,
            "group": self.group_selection,
            "ungroup": self.ungroup_selection,
            "front": lambda: self.restack("front"),
            "forward": lambda: self.restack("forward"),
            "backward": lambda: self.restack("backward"),
            "back": lambda: self.restack("back"),
            "preview": lambda: self.preview.open() if self.preview else None,
            "print": lambda: self.print_dialog.open() if self.print_dialog else None,
        }
        handler = actions.get(action)
        if handler is None:
            return
        selection_needed = action in {
            "copy",
            "cut",
            "duplicate",
            "delete",
            "group",
            "ungroup",
            "front",
            "forward",
            "backward",
            "back",
        }
        if selection_needed and not self.selection:
            return
        result = handler()
        if inspect.isawaitable(result):  # save, open: they may show a dialog
            background_tasks.create(result, name=f"shortcut {action}")

    def zoom_in(self) -> None:
        if self.canvas is not None:
            self.canvas.zoom_in()

    def zoom_out(self) -> None:
        if self.canvas is not None:
            self.canvas.zoom_out()

    def zoom_fit(self) -> None:
        if self.canvas is not None:
            self.canvas.fit()

    def zoom_actual(self) -> None:
        if self.canvas is not None:
            self.canvas.zoom_to(100)

    # ------------------------------------------------------------ printable area

    def printer_queues(self) -> list[str]:
        if self._queues is None:
            self._queues = [s.queue for s in self.print_backend.printers()]
            self._default_queue = self.print_backend.default()
        return self._queues

    def area_printer(self) -> str | None:
        """The printer whose printable area the editor shows: the one used last for this
        media, else the system default, else the first."""
        queues = self.printer_queues()
        last = self.print_settings.last_printer.get(media_key(self.session.document.media))
        for queue in (last, self._default_queue):
            if queue in queues:
                return queue
        return queues[0] if queues else None

    def area_dpi(self) -> float | None:
        """The resolution of the printer the editor shows, for barcode sizes."""
        queue = self.area_printer()
        if queue is None or self.print_backend.unavailable:
            return None
        return self.print_backend.resolution(queue)

    def unit(self) -> Unit:
        """The unit of the inspector, the rulers and the arrow keys. The document is in mm."""
        return units.unit(self.print_settings.unit, self.area_dpi())

    def choose_unit(self, key: str) -> None:
        try:
            self.print_settings.set_unit(key)
        except OSError as error:
            ui.notify(f"The unit cannot be saved: {error}", type="warning")
        self.redraw()

    def fill_unit_menu(self) -> None:
        self.unit_menu.clear()
        dpi = self.area_dpi()
        with self.unit_menu:
            for key, name in units.NAMES.items():
                if key == "dots":
                    name += f" ({dpi:g} dpi)" if dpi else " (needs a printer)"
                chosen = key == self.unit().key
                item = self.menu_entry(
                    name,
                    "radio_button_checked" if chosen else "radio_button_unchecked",
                    lambda key=key: self.choose_unit(key),
                    f"unit-{key}",
                )
                item.set_enabled(key != "dots" or bool(dpi))

    def area_profile(self) -> Profile | None:
        queue = self.area_printer()
        if queue is None or self.print_backend.unavailable:
            return None
        try:
            store = ProfileStore()
        except ProfileError:
            store = None
        return self.print_backend.profile(queue, self.session.document.media, store)

    def printable_area(self) -> dict | None:
        """The edge of the printable area for the canvas, when it is shown."""
        if not self.print_settings.show_printable:
            return None
        profile = self.area_profile()
        return safe_area(self.session.document.media, profile) if profile else None

    def toggle_printable(self) -> None:
        self.print_settings.set_show_printable(not self.print_settings.show_printable)
        self.after_printable_change()

    def choose_area_printer(self, queue: str) -> None:
        self.print_settings.remember(media_key(self.session.document.media), queue)
        if not self.print_settings.show_printable:
            self.print_settings.set_show_printable(True)
        self.after_printable_change()

    def after_printable_change(self) -> None:
        if self.printable_button is not None:
            on = self.print_settings.show_printable
            self.printable_button.props["color"] = "primary" if on else "grey-9"
            self.printable_button.update()
        self.fill_printable_menu()
        self.redraw()

    def open_printable_menu(self) -> None:
        self._queues = None  # read the printers again
        self.fill_printable_menu()

    def fill_printable_menu(self) -> None:
        """Show the printable area or not, and the printer it is for."""
        if self.printable_menu is None:
            return
        self.printable_menu.clear()
        on = self.print_settings.show_printable
        with self.printable_menu:
            self.menu_entry(
                "Show printable area",
                "check_box" if on else "check_box_outline_blank",
                self.toggle_printable,
                "printable-toggle",
            )
            ui.separator()
            if self.print_backend.unavailable:
                ui.label(self.print_backend.unavailable).classes(
                    "text-xs text-grey-7 px-4 py-2 max-w-xs"
                ).mark("printable-note")
                return
            queues = self.printer_queues()
            if not queues:
                ui.label("No printers are installed.").classes("text-xs text-grey-7 px-4 py-2")
                return
            ui.label("Printer").classes("text-xs text-grey-7 px-4 pt-1")
            chosen = self.area_printer()
            for queue in queues:
                self.menu_entry(
                    queue,
                    "radio_button_checked" if queue == chosen else "radio_button_unchecked",
                    lambda queue=queue: self.choose_area_printer(queue),
                    f"printable-printer-{queue}",
                )
            profile = self.area_profile()
            if profile is not None and not profile.known:
                ui.label(
                    f"The printable area of {profile.printer.queue} for {profile.media} is "
                    "not known."
                ).classes("text-xs text-grey-7 px-4 py-2 max-w-xs").mark("printable-note")

    def toggle_snap(self) -> None:
        self.snap = not self.snap
        if self.canvas is not None:
            self.canvas.set_snap(self.snap)
        if self.snap_button is not None:
            self.snap_button.props["aria-pressed"] = str(self.snap).lower()

    def align(self, how: str) -> None:
        scene = self.last_scene
        if scene is not None:
            document = self.session.document
            self._run(lambda: (arrange.align(document, scene, self.selection, how), self.selection))

    def distribute(self, axis: str) -> None:
        scene = self.last_scene
        if scene is not None:
            document = self.session.document
            self._run(
                lambda: (arrange.distribute(document, scene, self.selection, axis), self.selection)
            )

    def restack(self, how: str) -> None:
        self._run(
            lambda: (arrange.restack(self.session.document, self.selection, how), self.selection)
        )

    def group_selection(self) -> None:
        self._run(lambda: elements.group(self.session.document, self.selection))

    def ungroup_selection(self) -> None:
        self._run(lambda: elements.ungroup(self.session.document, self.selection))

    def paste(self) -> None:
        if _clip is None:
            return
        clip = _clip
        for sha, (_asset, data) in clip.assets.items():
            self.session.package.assets.setdefault(sha, data)  # bytes are kept by hash
        self._run(lambda: elements.paste(self.session.document, clip, self._parent(), self.session))

    def canvas_edited(self, changes: list[dict], nudge: bool = False) -> None:
        """Apply one canvas gesture as one undo step. A gesture that changed nothing
        (a click, or a drag back to the start) leaves no history entry. Arrow-key nudges in
        quick succession merge into one step."""
        try:
            command = self._gesture_command(changes, nudge)
            if command is not None:
                now = time.monotonic()
                if nudge:
                    command.label = "Nudge"
                merge = nudge and now - self._last_nudge < NUDGE_MERGE_SECONDS
                self.session.history.execute(command, merge=merge)
                self._last_nudge = now if nudge else 0.0
                return
        except EditError as error:
            ui.notify(str(error), type="negative")
        self.redraw()  # put the canvas back where the model is

    def _table(self, args: dict) -> TableElement | None:
        found = self.session.document.find(args["id"])
        return found if isinstance(found, TableElement) else None

    def cells_chosen(self, args: dict) -> None:
        """Cells are chosen on the canvas: the inspector shows them."""
        table = self._table(args)
        if table is not None and self.selection == [table.id] and self.properties is not None:
            self.properties.table.choose(tables.whole(table, tuple(args["block"])))

    def _change_table(self, table: TableElement, label: str, changes: dict, merge=False) -> bool:
        try:
            command = SetProperties.build(self.session.document, table.id, label, **changes)
        except EditError as error:
            ui.notify(str(error), type="negative")
            self.redraw()
            return False
        if command.new == command.old:
            return False
        self.session.history.execute(command, merge=merge)
        return True

    def cells_cleared(self, args: dict) -> None:
        if (table := self._table(args)) is not None:
            changes = tables.set_cells(table, tuple(args["block"]), runs=[])
            self._change_table(table, "Clear cells", changes)

    def table_sized(self, args: dict) -> None:
        """A line of a table was dragged. The row or column before it changes."""
        if (table := self._table(args)) is None:
            return
        axis, index = args["axis"], int(args["index"])
        if index < len(table.rows if axis == "row" else table.columns):
            changes = tables.set_size(table, axis, index, index, round(float(args["size"]), 4))
            self._change_table(table, f"Change {axis} size", changes)

    def cell_typed(self, args: dict) -> None:
        """Text typed in a cell. The canvas sends all of it after each pause; from opening
        the cell to leaving it is one undo step."""
        if (table := self._table(args)) is None:
            return
        row, column = int(args["row"]), int(args["column"])
        if row >= len(table.rows) or column >= len(table.columns):
            return
        key = (table.id, row, column, args["session"])
        if self._typing is None or self._typing[0] != key:
            cell = table.cell_at(row, column)
            self._typing = (key, [r.model_copy(deep=True) for r in cell.runs] if cell else [])
            self._typed = False
        runs = tables.typed_runs(self._typing[1], args["parts"])
        changes = tables.set_cells(table, (row, column, row, column), runs=runs)
        if self._change_table(table, "Edit cell text", changes, merge=self._typed):
            self._typed = True

    def _gesture_command(self, changes: list[dict], nudge: bool = False) -> Command | None:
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
            if updates and nudge:
                # Same fields every time, so nudges in any direction merge into one step.
                updates = {"x": round(float(change["x"]), 4), "y": round(float(change["y"]), 4)}
            if updates:
                kinds |= {CANVAS_FIELDS[name] for name in updates}
                if isinstance(element, TableElement) and updates.keys() & {"width", "height"}:
                    width = updates.pop("width", element.width)
                    height = updates.pop("height", element.height)
                    updates |= tables.resized(element, max(width, 0.1), max(height, 0.1))
                commands.append(SetProperties.build(document, element.id, **updates))
            scale_x, scale_y = change.get("scaleX", 1), change.get("scaleY", 1)
            if isinstance(element, GroupElement) and (
                abs(scale_x - 1) > 1e-6 or abs(scale_y - 1) > 1e-6
            ):
                kinds.add("Resize")
                commands += elements.resize_group(document, element.id, scale_x, scale_y)
        if not commands:
            return None
        label = "Rotate" if "Rotate" in kinds else "Resize" if "Resize" in kinds else "Move"
        return Compound(commands, label)

    def redraw(self) -> None:
        # Barcodes at the dots of the editor's printer: as they will print (#275).
        self.last_scene = self.scene(self.record, self.area_dpi(), editor=True)
        data, outlines = canvas_data(self.last_scene, self.fonts)
        data["guides"] = self.session.document.guides.model_dump()
        data["printable"] = self.printable_area()
        data["tables"] = tables.canvas_tables(self.session.document)
        if self.canvas is not None:
            self.canvas.set_ruler(self.unit().ruler())
            self.canvas.show(data, outlines)
            self.unit_button.text = self.unit().suffix
            self.footer_messages.refresh()
            self.selection_status.refresh()
        if self.properties is not None:
            self.properties.refresh()
        if self.layers is not None:
            self.layers.refresh()

    # ------------------------------------------------------------ file commands

    async def keep_changes_safe(self) -> bool:
        """Before the document is replaced: True when it is safe to continue."""
        if not self.session.history.modified:
            return True
        answer = await files.ask_to_save(display_name(self.session))
        if answer == "save":
            return await self.save()
        if answer == "discard":
            _recovery.drop(self.session)
            return True
        return False

    def offer_recovery(self, found: list[recovery.Leftover]) -> None:
        """Recovery copies from a session that did not exit normally: restore or discard."""
        with ui.dialog().props("no-backdrop-dismiss") as dialog:
            dialog.on("hide", dialog.delete)
            frame = Frame("Freepine did not close normally", 640, "recovery-dialog")
        with frame.body:
            ui.label("These documents have unsaved changes:")
            with ui.column().classes("w-full gap-1") as rows:
                for index, leftover in enumerate(found):
                    self._recovery_row(dialog, rows, leftover, index)
            with frame.actions:
                ui.space()
                ui.button("Later", on_click=lambda: _close_dialog(dialog)).props(
                    "flat autofocus"
                ).mark("recovery-later")
        dialog.open()

    def _recovery_row(
        self, dialog: ui.dialog, rows: ui.column, leftover: recovery.Leftover, index: int
    ) -> None:
        def discard() -> None:
            leftover.discard()
            row.delete()
            if not rows.default_slot.children:
                _close_dialog(dialog)

        def restore() -> None:
            try:
                session = leftover.restore()
            except (OSError, ValueError) as error:
                ui.notify(f"The recovery copy cannot be opened: {error}", type="negative")
                return
            self.load(session)
            _recovery.update(session)  # this process's copy, before the old one goes
            leftover.discard()
            _close_dialog(dialog)

        when = leftover.time.astimezone().strftime("%d %b %Y %H:%M")
        with ui.row().classes("w-full items-center no-wrap gap-2") as row:
            ui.button("Discard", on_click=discard).props("flat color=negative").mark(
                "recovery-discard", f"recovery-discard-{index}"
            )
            with ui.column().classes("gap-0 flex-1 min-w-0"):
                ui.label(leftover.name).classes("font-medium")
                where = str(leftover.original.parent) if leftover.original else "never saved"
                ui.label(f"{when} \u00b7 {where}").classes("text-xs text-grey-7")
            ui.button("Restore", on_click=restore).props("color=primary").mark(
                "recovery-restore", f"recovery-restore-{index}"
            )

    async def close_requested(self) -> None:
        """The desktop window was asked to close with unsaved changes (window_guard.py)."""
        if not await self.keep_changes_safe():
            return
        self._quit()

    def _quit(self) -> None:
        window = app.native.main_window
        if window is not None:
            window.set_title(f"{display_name(self.session)} - {TITLE}")  # lets the close through
            window.destroy()

    def new(self) -> None:
        """Choose the media of the new label first (NewDialog), then replace the document."""
        if self.new_dialog is not None:
            self.new_dialog.open()

    async def create_new(self, media: Media) -> None:
        if await self.keep_changes_safe():
            self.load(DocumentSession.new(media))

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
            for face in self.session.left_out:
                ui.notify(f"{face.name} is not saved in the file, because {face.refusal}.")
            self.history_changed()
        return saved

    # ------------------------------------------------------------ page parts

    @ui.refreshable_method
    def record_selector(self) -> None:
        if not self.session.document.sources:
            return
        count = self.record_count
        with ui.row().classes("items-center gap-0 no-wrap").mark("record-selector"):
            ui.label("Record").classes("mr-1")
            ui.button(
                icon="chevron_left", on_click=lambda: self.show_record(self.record - 1)
            ).props("flat dense round color=inherit").mark("previous-record").props(
                'aria-label="Previous record"'
            ).set_enabled(self.record > 0)
            ui.label(f"{self.record + 1} / {count}" if count else "no records").classes(
                "text-xs"
            ).mark("record-number")
            ui.button(
                icon="chevron_right", on_click=lambda: self.show_record(self.record + 1)
            ).props("flat dense round color=inherit").mark("next-record").props(
                'aria-label="Next record"'
            ).set_enabled(self.record + 1 < count)

    @ui.refreshable_method
    def footer_messages(self) -> None:
        messages = self.problems()
        sources = self.session.data.sources
        values = self.session.data.values(self.record)
        provisional = any(value.provisional for value in values.values())
        for variable in self.session.document.variables:
            value = values[variable.id]
            source = sources.get(variable.source)
            if variable.expression is not None:
                continue  # its inputs are reported (ADR-0040)
            if value.provisional and not (source and source.problem):
                messages.append(f"{variable.name}: {value.problem} Showing a provisional value.")
        overflow = []
        if self.last_scene:
            boxes = {node.id: node for node in self.last_scene.walk() if node.text_overflows}
            for element in self.session.document.walk():
                node = boxes.get(element.id)
                if node is None:
                    continue
                name = (element.name or "").strip()
                if node.kind == "table":
                    cells = [c.id.rpartition("/")[2] for c in node.children if c.overflows]
                    name = f"{name or 'Table'} {', '.join(cells[:5])}"
                elif not name:
                    text = " ".join(node.text.text.split())
                    name = text[:36].rstrip() + ("..." if len(text) > 36 else "")
                overflow.append((name or "Text", element.id))
        if messages or overflow:
            if provisional:
                warning = "Provisional values"
            elif overflow:
                warning = "Text overflow"
            else:
                warning = "Warnings"
            with (
                ui.button(warning, icon="warning_amber")
                .props("dense flat no-caps color=brown-9")
                .classes("ol-warning")
                .mark("warnings"),
                ui.menu().classes("p-3 max-w-sm"),
            ):
                for message in messages:
                    ui.label(message).mark("problem")
                if provisional:
                    ui.menu_item("Open Data", on_click=self.show_data).props("dense").mark(
                        "warning-data"
                    )
                if overflow:
                    if messages:
                        ui.separator().classes("my-2")
                    ui.label("Text extends beyond the box").classes("font-medium")
                    ui.label("Enlarge the box or reduce the font size.")
                    for name, element_id in overflow:
                        with ui.column().classes("gap-0 mt-2").style("overflow-wrap: anywhere"):
                            ui.label(name).classes("font-medium").mark("overflow-problem")
                            ui.label(f"ID {element_id}").classes("text-xs text-grey-8")

    @ui.refreshable_method
    def selection_status(self) -> None:
        media = self.session.document.media
        with ui.row().classes("ol-dimensions items-center no-wrap gap-2"):
            ui.icon("straighten", size="16px")
            size = self.unit().size(media.width, media.height)
            ui.label(f"{media.kind.capitalize()}  {size}").mark("media-size")
            if hidden := len(self.hidden_while_editing()):
                ui.label(f"{hidden} hidden while editing").mark("hidden-count")
                ui.button("Show all", on_click=self.show_all_elements, color=None).props(
                    "flat dense no-caps size=sm"
                ).mark("show-all-elements")
            if len(self.selection) > 1:
                ui.label(f"{len(self.selection)} selected")
            elif self.selection and self.last_scene:
                node = self.last_scene.find(self.selection[0])
                if node:
                    size = (
                        f"  {self.unit().size(node.width, node.height)}"
                        if node.width and node.height
                        else ""
                    )
                    ui.label(node.kind.capitalize() + size).classes("ol-selection").mark(
                        "selection-size"
                    )

    def menu_entry(
        self, text: str, icon: str, action: Callable, marker: str, keys: str = ""
    ) -> ui.menu_item:
        item = ui.menu_item(on_click=action).props("dense").mark(marker)
        with item, ui.row().classes("items-center gap-2 no-wrap w-full"):
            ui.icon(icon, size="xs")
            ui.label(text)
            if keys:
                ui.space()
                ui.label(keys).classes("text-xs text-grey-6 ml-4")
        return item

    def edit_entries(self, prefix: str = "") -> None:
        """Keep the rail and right-click menus on the same commands and enabled states."""
        for text, icon, action, marker, keys, need in (
            ("Cut", "content_cut", self.cut_selection, "cut", "Ctrl+X", "any"),
            ("Copy", "content_copy", self.copy_selection, "copy", "Ctrl+C", "any"),
            ("Paste", "content_paste", self.paste, "paste", "Ctrl+V", "clip"),
            ("Duplicate", "library_add", self.duplicate_selection, "duplicate", "Ctrl+D", "any"),
            ("Delete", "delete", self.delete_selection, "delete", "Del", "any"),
            ("Group", "group_work", self.group_selection, "group", "Ctrl+G", "two"),
            ("Ungroup", "layers_clear", self.ungroup_selection, "ungroup", "Ctrl+Shift+G", "group"),
        ):
            item = self.menu_entry(text, icon, action, prefix + marker, keys)
            self.context_needs.append((item, need))
        ui.separator()
        for text, icon, flag, on, marker, need in FLAG_ITEMS:
            item = self.menu_entry(
                text,
                icon,
                lambda f=flag, o=on: self.flag_selection(f, o),
                prefix + marker,
            )
            self.context_needs.append((item, need))
        ui.separator()
        for how, icon, text, keys in STACK_ITEMS:
            item = self.menu_entry(
                text, icon, lambda how=how: self.restack(how), f"{prefix}stack-{how}", keys
            )
            self.context_needs.append((item, "any"))

    def arrange_entries(self) -> None:
        self.edit_entries()
        ui.separator()
        for how, icon, text in ALIGN_ITEMS:
            item = self.menu_entry(text, icon, lambda how=how: self.align(how), f"align-{how}")
            self.context_needs.append((item, "any"))
        ui.separator()
        for axis, icon, text in DISTRIBUTE_ITEMS:
            item = self.menu_entry(
                text, icon, lambda a=axis: self.distribute(a), f"distribute-{axis}"
            )
            self.context_needs.append((item, "three"))

    def context_menu(self) -> None:
        with ui.context_menu().props("auto-close").mark("context-menu"):
            self.edit_entries("ctx-")
        self.update_tools()

    def toggle_inspector(self) -> None:
        self.inspector.toggle()
        self.update_data_tool()
        self.inspector_button.props["aria-expanded"] = str(self.inspector.value).lower()
        if not self.inspector.value:
            self.client.run_javascript(f"getHtmlElement({self.inspector_button.id}).focus()")

    def update_data_tool(self) -> None:
        active = self.inspector_tabs.value == "Data" and self.inspector.value
        self.data_tool.props["aria-pressed"] = str(active).lower()

    def show_data(self) -> None:
        self.inspector_tabs.set_value("Data")
        if not self.inspector.value:
            self.toggle_inspector()

    def rail(self) -> None:
        def tool(
            label: str, icon: str, tip: str, marker: str, action: Callable | None = None
        ) -> ui.button:
            button = ui.button(label, icon=icon, on_click=action, color=None)
            button.props(f'stack flat dense no-caps aria-label="{tip}"')
            return button.mark(marker).tooltip(tip)

        with ui.column().classes("ol-rail no-wrap").mark("tool-rail"):
            tools = self.rail_tools
            tools["select"] = tool(
                "Select",
                "near_me",
                "Clear selection",
                "select-tool",
                lambda: self.set_selection([]),
            )
            ui.separator()
            tools["text"] = tool("Text", "text_fields", "Add text", "add-text", self.add_text)
            tools["table"] = tool("Table", "table_chart", "Add table", "add-table", self.add_table)
            tools["barcode"] = tool("Code", "qr_code_2", "Add barcode", "add-code")
            with tools["barcode"], ui.menu().props("auto-close"):
                self.menu_entry("QR Code", "qr_code_2", lambda: self.add_barcode("qr"), "add-qr")
                self.menu_entry(
                    "Data Matrix", "grid_on", lambda: self.add_barcode("datamatrix"), "add-dm"
                )
            tools["image"] = tool(
                "Image", "image", "Add image (PNG, JPEG or SVG)", "add-image", self.add_image
            )
            tools["shape"] = tool("Shape", "category", "Add shape", "add-shape")
            with tools["shape"], ui.menu().props("auto-close"):
                for kind, icon, text in SHAPE_ITEMS:
                    self.menu_entry(text, icon, lambda k=kind: self.add_shape(k), f"add-{kind}")
            ui.separator()
            with (
                tool("Arrange", "layers", "Edit and arrange", "arrange"),
                ui.menu().props("auto-close"),
            ):
                self.arrange_entries()
            self.data_tool = tool("Data", "table_view", "Show data", "show-data", self.show_data)
            self.inspector_tabs.on_value_change(self.update_data_tool)
            self.update_data_tool()

    def toolbar(self) -> None:
        with ui.row().classes("ol-tools no-wrap items-center").mark("toolbar"):
            self.quick_fields = (
                ui.row().classes("ol-quick ol-inspector no-wrap items-center").mark("quick-fields")
            )
            ui.space()
            self.snap_button = _tool(
                "border_inner",
                "Snap (Alt pauses snapping and resizes from the center. "
                "Turn Snap off to resize from one edge without snapping.)",
                self.toggle_snap,
                "snap",
                "Snap",
            )
            self.snap_button.props["aria-pressed"] = "true"
            self.grid_button = _tool("grid_4x4", "Toggle workspace grid", self.toggle_grid, "grid")
            self.grid_button.props["aria-pressed"] = "false"
            self.hidden_button = _tool(
                "visibility",
                "Show hidden elements: elements whose condition is false for this record",
                self.toggle_hidden,
                "show-hidden",
            )
            self.hidden_button.props["aria-pressed"] = str(self.show_hidden).lower()
            self.printable_button = _tool(
                "margin", "Printable area", self.open_printable_menu, "printable"
            )
            self.printable_button.props["color"] = (
                "primary" if self.print_settings.show_printable else "grey-9"
            )
            with self.printable_button:
                self.printable_menu = ui.menu().props("auto-close").mark("printable-menu")
            self.fill_printable_menu()
            ui.separator().props("vertical inset")
            self.inspector_button = _tool(
                "view_sidebar",
                "Show or hide Properties and Data (F4)",
                self.toggle_inspector,
                "toggle-inspector",
                "Inspector",
            )
            self.inspector_button.props["aria-expanded"] = "true"

    def toggle_hidden(self) -> None:
        """Show elements whose condition is false faded, or leave them out (ADR-0040)."""
        self.show_hidden = not self.show_hidden
        self.hidden_button.props["aria-pressed"] = str(self.show_hidden).lower()
        self.hidden_button.props["icon"] = "visibility" if self.show_hidden else "visibility_off"
        self.redraw()

    def toggle_grid(self) -> None:
        visible = self.grid_button.props["aria-pressed"] != "true"
        self.grid_button.props["aria-pressed"] = str(visible).lower()
        if self.canvas is not None:
            self.canvas.classes(toggle="ol-grid")

    def save_print_defaults(self, settings):
        from freepine.editing.commands import SetPrint

        self._run(lambda: (SetPrint.build(self.session.document, settings), self.selection))

    def reload_print_data(self):
        for source in self.session.document.sources:
            state = self.session.data.sources.get(source.id)
            if state and state.asks:
                self.ask_about(source.id)
                return
            self.session.data.refresh_source(source.id)
        self.source_read()
        if self.data_panel:
            self.data_panel.refresh()

    def build_print(self):
        self.print_dialog = PrintDialog(
            self.scene,
            lambda: self.record_count,
            lambda: self.record,
            lambda: self.session.document,
            lambda: self.session.path.stem if self.session.path else "label",
            self.fonts,
            self.print_backend,
            self.print_settings,
            self.redraw,
            lambda record: self.session.data.values(record),
            label_state=lambda: self.session.state,
            lookups=lambda values: self.session.data.lookups(values),
            counters_changed=self.counters_changed,
            save_defaults=self.save_print_defaults,
            reload_data=self.reload_print_data,
            data=lambda: self.session.data,
            assets=lambda: self.session.images,
        )

    def build(self) -> None:
        self.client = context.client
        ui.colors(primary="var(--ol-accent)")
        ui.add_css(theme.COMPACT + theme.CONTROLS + theme.WORKSPACE + theme.DIALOGS)
        self.updates = UpdateDialog(self.keep_changes_safe, self._quit)
        with ui.header().classes("ol-header"):
            bar = ui.row().classes("ol-top no-wrap items-center")
            with bar:
                ui.image(ASSETS / "freepine-small.svg").classes("ol-brand").props(
                    'aria-hidden="true"'
                )
                ui.label(TITLE).classes("font-bold").mark("app-title")
                ui.separator().props("vertical inset dark")
                with (
                    ui.button("File", color=None)
                    .props("icon-right=arrow_drop_down")
                    .props("flat dense no-caps")
                    .mark("file-menu"),
                    ui.menu().props("auto-close"),
                ):
                    self.menu_entry("New", "note_add", self.new, "new", "Ctrl+N")
                    self.menu_entry(
                        "Operator…",
                        "print",
                        lambda: self.print_dialog.open(operator=True),
                        "open-operator",
                    )
                    self.menu_entry("Open", "folder_open", self.open, "open", "Ctrl+O")
                    self.menu_entry(
                        "Save as",
                        "save_as",
                        lambda: self.save(save_as=True),
                        "save-as",
                        "Ctrl+Shift+S",
                    )
                    ui.separator()
                    self.menu_entry(
                        "Check for updates…", "system_update_alt", self.updates.open, "open-updates"
                    )
                _tool("save", "Save (Ctrl+S)", self.save, "save")
                ui.separator().props("vertical inset dark")
                self.undo_button = _tool("undo", "Undo (Ctrl+Z)", self.session_undo, "undo")
                self.redo_button = _tool("redo", "Redo (Ctrl+Shift+Z)", self.session_redo, "redo")
                self.title = ui.label().classes("ol-title").mark("document-title")
            self.new_dialog = NewDialog(
                lambda: self.library,
                self.create_new,
                lambda: stock_unit(self.print_settings.unit),
            )
            self.preview = PreviewDialog(
                self.scene,
                lambda: self.record_count,
                lambda: self.record,
                self.fonts,
                lambda: self.session.path.stem if self.session.path else "label",
                self.area_dpi,
                lambda: stock_unit(self.print_settings.unit),
            )
            with bar:
                _tool(
                    "visibility",
                    "Preview (Ctrl+Shift+P)",
                    self.preview.open,
                    "open-preview",
                    "Preview / PDF",
                )
            self.build_print()
            with bar:
                _tool(
                    "print", "Print (Ctrl+P)", self.print_dialog.open, "open-print", "Print…"
                ).classes("ol-print")
            self.toolbar()

        self.sql_dialog = SqlDialog(lambda: self.session, self.files.pick_sqlite)
        # Keep the editor docked when the window crosses Quasar's mobile breakpoint.
        self.inspector = ui.right_drawer(value=True, fixed=True, bordered=True)
        with (
            self.inspector.props("width=300 behavior=desktop")
            .classes("ol-drawer")
            .mark("properties-panel")
        ):
            with ui.row().classes("ol-tabs w-full items-center no-wrap gap-0"):
                with ui.tabs().props("dense no-caps").classes("flex-1") as tabs:
                    properties_tab = ui.tab("Properties").mark("tab-properties")
                    ui.tab("Data").mark("tab-data")
                    ui.tab("Layers").mark("tab-layers")
                _tool("close", "Hide inspector (F4)", self.toggle_inspector, "hide-inspector")
            self.inspector_tabs = tabs
            self.inspector.on(
                "show",
                js_handler=f"""() => {{
                    if (!document.activeElement.closest('aside')) {{
                        getHtmlElement({tabs.id}).querySelector('[aria-selected="true"]')?.focus();
                    }}
                }}""",
            )
            panels = ui.tab_panels(tabs, value=properties_tab).classes("w-full")
            with panels.props("animated=false"):
                with ui.tab_panel("Properties").classes("p-0 pt-2"):
                    self.properties = PropertiesPanel(
                        lambda: self.session.document,
                        lambda: self.session.history,
                        lambda: self.last_scene,
                        self.fonts.families,
                        lambda: self.session.package.assets,
                        lambda: self.library,
                        self.area_dpi,
                        self.unit,
                        self.files,
                        lambda: self.session.data.document_dir,
                    )
                    self.properties.build(self.quick_fields)
                with ui.tab_panel("Data").classes("p-0 pt-2"):
                    self.data_panel = DataPanel(
                        lambda: self.session,
                        self.files.pick_data,
                        self.source_read,
                        self.ask_about,
                        lambda source_id: self.sql_dialog.open(source_id),
                        current=lambda: self.record,
                    )
                    self.data_panel.build()
                with ui.tab_panel("Layers").classes("p-0 pt-2"):
                    self.layers = LayersPanel(
                        lambda: self.session.document,
                        lambda: self.selection,
                        self.set_selection,
                        self.run_command,
                        self.hidden_while_editing,
                        self.toggle_editing_hidden,
                    )
                    self.layers.build()

        ui.query(".nicegui-content").classes("p-0")
        with ui.row().classes("ol-area no-wrap").mark("canvas-area"):
            self.rail()
            with ui.element("div").classes("flex-1 min-w-0 h-full"):
                self.canvas = LabelCanvas(
                    self.canvas_selected,
                    self.canvas_edited,
                    self.canvas_guides,
                    self.canvas_zoomed,
                    self.shortcut,
                )
                self.canvas.on("close-requested", self.close_requested)
                self.properties.table.mark = self.canvas.show_cells
                self.canvas.on("cells", lambda e: self.cells_chosen(e.args))
                self.canvas.on("cells-clear", lambda e: self.cells_cleared(e.args))
                self.canvas.on("cell-text", lambda e: self.cell_typed(e.args))
                self.canvas.on("table-size", lambda e: self.table_sized(e.args))
                self.canvas.classes("w-full h-full").mark("label-canvas")
                self.context_menu()
            editor = self.data_panel.form_editor
            editor.build_preview()
            tabs.on_value_change(lambda: editor.hide_preview())
            self.inspector.on_value_change(lambda: editor.hide_preview())
            self.data_panel.switch.on_value_change(lambda: editor.hide_preview())

        with ui.footer().classes("ol-foot no-wrap items-center"):
            self.selection_status()
            ui.space()
            self.footer_messages()
            self.record_selector()
            ui.separator().props("vertical inset")
            self.unit_button = _tool(None, "Unit of lengths", self.fill_unit_menu, "unit", "mm")
            with self.unit_button:
                self.unit_menu = ui.menu().props("auto-close").mark("unit-menu")
            ui.separator().props("vertical inset")
            _tool("zoom_out", "Zoom out (Ctrl+-)", self.zoom_out, "zoom-out")
            self.zoom_label = ui.label("100 %").classes("text-center").mark("zoom")
            _tool("zoom_in", "Zoom in (Ctrl+=)", self.zoom_in, "zoom-in")
            self.fit_button = _tool("fit_screen", "Fit (Ctrl+0)", self.zoom_fit, "zoom-fit")
            self.fit_button.props["aria-pressed"] = "true"
            _tool(None, "Actual size (Ctrl+1)", self.zoom_actual, "zoom-100", "1:1")
            ui.separator().props("vertical inset")
            version = f"{TITLE} {display_version()}"
            ui.label(version).classes("ol-version").props(f'title="{version}"').mark("app-version")

        self.load(self.session, self.open_error)

    def session_undo(self) -> None:
        self.session.history.undo()

    def session_redo(self) -> None:
        self.session.history.redo()


def operator_root() -> None:
    session = _current_session()
    ui.colors(primary="var(--ol-accent)")
    ui.add_css(theme.COMPACT + theme.CONTROLS + theme.DIALOGS)
    if _open_error:
        ui.label(_open_error)
        return
    view = LabelView(session)
    view.client = context.client
    view.build_print()

    def start():
        view.print_dialog.open(operator=True)
        view.schedule_reads()
        view.review_queries()

    ui.label(session.path.name if session.path else "Freepine").classes("text-lg")
    ui.button("Open Operator", icon="print", on_click=start).mark("start-operator")
    start()


def root() -> None:
    """Build the main page."""
    global _recovery_offered
    session = _current_session()
    view = LabelView(session, _open_error)
    view.build()
    if not _recovery_offered:
        _recovery_offered = True
        try:
            found = recovery.leftovers()
        except OSError:
            found = []
        if found:
            view.offer_recovery(found)


def configure_native_backend() -> None:
    """Select the pywebview backend for this platform.

    Linux uses Qt through PySide6 (LGPL). PyQt6 is GPL, so it must not be used.
    Windows uses the pywebview default (Edge WebView2).
    """
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyside6")
        app.native.start_args["gui"] = "qt"
    app.native.start_args["func"] = guard_window  # runs in the window process


def run(
    *,
    native: bool = True,
    port: int | None = None,
    file: str | None = None,
    show: bool = True,
    operator: bool = False,
) -> None:
    set_document(file)
    # Only this launch's window may use the server (#229).
    from nicegui import core
    from nicegui.native import find_open_port

    port = port or (find_open_port(host="127.0.0.1") if native else 8080)
    token = local_access.new_token()
    url = local_access.start_url(port, token)
    local_access.protect(app, core.sio, port, token)
    if native:
        configure_native_backend()
        app.native.start_args["icon"] = str(ASSETS / "freepine.ico")
        app.native.window_args["url"] = url  # NiceGUI would open the address without the token
        ui.run(
            operator_root if operator else root,
            title=TITLE,
            favicon=ASSETS / "freepine.ico",
            native=True,
            window_size=WINDOW_SIZE,
            port=port,
            reload=False,
            show_welcome_message=False,
        )
    else:
        print(f"{TITLE} is at {url}", flush=True)
        if show:
            app.on_startup(lambda: webbrowser.open(url))
        ui.run(
            operator_root if operator else root,
            title=TITLE,
            favicon=ASSETS / "freepine.ico",
            host="127.0.0.1",
            port=port,
            reload=False,
            show=False,
            show_welcome_message=False,
        )
