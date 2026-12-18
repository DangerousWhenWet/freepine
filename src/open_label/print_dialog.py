"""The Print dialog: printer, records, copies, a preview at printer dots and the pre-print
check (ADR-0021). Printing goes through the OS driver (printing.jobs)."""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any

import skia
from nicegui import run, ui

from open_label.document.model import LabelDocument, Media
from open_label.printing.check import Problem, preflight
from open_label.printing.compose import ComposeError
from open_label.printing.cups import PrintError
from open_label.printing.profiles import Profile, ProfileError, ProfileStore, media_key
from open_label.printing.settings import PrintSettings
from open_label.render.scene import Scene
from open_label.render.skia_output import draw
from open_label.text.fonts import FontLibrary

MAX_PREVIEW_WIDTH = 560  # CSS px
MAX_COPIES = 999
NO_PRINT = skia.Color4f(0.62, 0.62, 0.62, 0.55)  # shading of the zones that do not print


def media_text(media: Media) -> str:
    if media.kind == "tape":
        return f"{media.height:g} mm tape, labels {media.width:g} mm long"
    if media.kind == "sheet":
        assert media.page is not None
        return (
            f"Sheet {media.page.width:g} x {media.page.height:g} mm, "
            f"labels {media.width:g} x {media.height:g} mm"
        )
    return f"Roll, labels {media.width:g} x {media.height:g} mm"


def preview_png(scene: Scene, fonts: FontLibrary, dpi: float, profile: Profile | None) -> bytes:
    """The label at printer dots, without smoothing, with the zones that do not print shaded."""
    scale = dpi / 25.4
    surface = skia.Surface(max(1, round(scene.width * scale)), max(1, round(scene.height * scale)))
    with surface as canvas:
        canvas.clear(skia.ColorWHITE)
        canvas.scale(scale, scale)
        draw(canvas, scene, fonts, antialias=False)
        if profile is not None and profile.known:
            paint = skia.Paint(Color4f=NO_PRINT)
            w, h = scene.width, scene.height
            left, top, right, bottom = (
                profile.margin_left,
                profile.margin_top,
                profile.margin_right,
                profile.margin_bottom,
            )
            for rect in (
                skia.Rect.MakeXYWH(0, 0, w, top),
                skia.Rect.MakeXYWH(0, h - bottom, w, bottom),
                skia.Rect.MakeXYWH(0, top, left, h - top - bottom),
                skia.Rect.MakeXYWH(w - right, top, right, h - top - bottom),
            ):
                if rect.width() > 0 and rect.height() > 0:
                    canvas.drawRect(rect, paint)
    return surface.makeImageSnapshot().encodeToData().bytes()


class PrintDialog:
    """The app gives `scene_for(record, dpi)`, `record_count()`, `current_record()`,
    `document()` and `title()`. The backend talks to the printing system."""

    def __init__(
        self,
        scene_for: Callable[[int, float | None], Scene],
        record_count: Callable[[], int],
        current_record: Callable[[], int],
        document: Callable[[], LabelDocument],
        title: Callable[[], str],
        fonts: FontLibrary,
        backend: Any,
        settings: PrintSettings | None = None,
    ) -> None:
        self.scene_for = scene_for
        self.record_count = record_count
        self.current_record = current_record
        self.document = document
        self.title = title
        self.fonts = fonts
        self.backend = backend
        self.settings = settings or PrintSettings()
        self.queue: str | None = None
        self.profile: Profile | None = None
        self.problems: list[Problem] = []
        self.blocked: str | None = None
        self.busy = False
        self.states: dict[str, Any] = {}

        with ui.dialog() as self.dialog, ui.card().classes("min-w-[620px]").mark("print"):
            with ui.row().classes("w-full items-center"):
                ui.label("Print").classes("text-lg font-medium")
                ui.space()
                ui.button(icon="close", on_click=self.dialog.close).props("flat round dense")
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                self.printer = (
                    ui.select({}, label="Printer", on_change=lambda e: self._choose(e.value))
                    .classes("flex-1")
                    .mark("print-printer")
                )
                ui.button(icon="refresh", on_click=self.reload).props("flat round dense").tooltip(
                    "Look for printers again"
                ).mark("print-reload")
            self.media = ui.label().classes("text-sm").mark("print-media")
            with ui.row().classes("w-full items-center gap-4"):
                self.records = (
                    ui.radio({False: "This record", True: "All records"}, value=False)
                    .props("inline")
                    .mark("print-records")
                )
                ui.space()
                self.copies = (
                    ui.number("Copies", value=1, min=1, max=MAX_COPIES, step=1, format="%d")
                    .props("dense")
                    .classes("w-24")
                    .mark("print-copies")
                )
            with ui.element("div").classes("w-full bg-grey-3 p-4 flex justify-center"):
                self.image = (
                    ui.element("img")
                    .style("image-rendering: pixelated; background: white")
                    .mark("print-image")
                )
            self.caption = ui.label().classes("text-xs text-grey-8").mark("print-caption")
            self.problem_list = ui.column().classes("w-full gap-1").mark("print-problems")
            with ui.row().classes("w-full items-center"):
                ui.space()
                ui.button("Cancel", on_click=self.dialog.close).props("flat").mark("print-cancel")
                self.send = ui.button("Print", icon="print", on_click=self.print).mark("print-send")

    # ------------------------------------------------------------ state

    def open(self) -> None:
        self.reload()
        self.dialog.open()

    def reload(self) -> None:
        """Read the printers again and choose one: the last one used for this media, the
        system default, or the first."""
        self.backend.refresh()
        states = self.backend.printers()
        options = {s.queue: f"{s.queue} ({s.state})" for s in states}
        self.printer.set_options(options)
        key = media_key(self.document().media)
        wanted = [self.settings.last_printer.get(key), self.queue, self.backend.default()]
        choice = next((q for q in wanted if q in options), next(iter(options), None))
        self.states = {s.queue: s for s in states}
        if self.printer.value != choice:
            self.printer.value = choice  # calls _choose
        else:
            self._choose(choice)

    def _choose(self, queue: str | None) -> None:
        self.queue = queue
        self.refresh()

    def _profile(self) -> Profile | None:
        try:
            store = ProfileStore()
        except ProfileError as error:
            self.problems.append(Problem(f"{error} Your own printer values are not used."))
            store = None
        return self.backend.profile(self.queue, self.document().media, store)

    def refresh(self) -> None:
        document = self.document()
        media = document.media
        self.media.text = media_text(media)
        count = self.record_count()
        self.records.set_visibility(count > 1)
        self.records.options = {False: "This record", True: f"All {count} records"}
        self.records.update()
        self.problems, self.blocked, self.profile = [], None, None
        if self.backend.unavailable:
            self.blocked = self.backend.unavailable
        elif self.queue is None:
            self.blocked = "No printers are installed."
        else:
            self.profile = self._profile()
            state = self.states.get(self.queue)
            if state is not None and not state.accepting:
                message = f" ({state.message})" if state.message else ""
                self.problems.append(Problem(f"{self.queue} is stopped{message}."))
            if (problem := self.backend.media_problem(self.queue, media)) is not None:
                self.problems.append(Problem(problem))
            if media.kind == "sheet" or media.columns > 1:
                self.blocked = (
                    "Printing sheets and rolls with labels side by side is not ready yet."
                )
        dpi = self.backend.resolution(self.queue) if self.profile is not None else 300
        scene = self.scene_for(self.current_record(), dpi)
        if self.profile is not None:
            self.problems += preflight(document, scene, self.profile)
        png = preview_png(scene, self.fonts, dpi, self.profile)
        dots_w = round(scene.width * dpi / 25.4)
        zoom = max(1, MAX_PREVIEW_WIDTH // max(dots_w, 1))
        self.image.props(f'src="data:image/png;base64,{base64.b64encode(png).decode()}"')
        self.image.style(f"width: {min(dots_w * zoom, MAX_PREVIEW_WIDTH)}px")
        shaded = self.profile is not None and self.profile.known
        self.caption.text = f"{dpi} dpi. " + ("Grey: does not print." if shaded else "")
        self._show_problems()

    def _show_problems(self) -> None:
        self.problem_list.clear()
        with self.problem_list:
            if self.blocked:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.icon("block", color="negative", size="xs")
                    ui.label(self.blocked).classes("text-sm").mark("print-blocked")
            for problem in self.problems:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.icon("warning", color="warning", size="xs")
                    ui.label(problem.message).classes("text-sm").mark("print-problem")
        self.send.text = "Print anyway" if self.problems else "Print"
        self.send.set_enabled(self.blocked is None and not self.busy)

    # ------------------------------------------------------------ printing

    def labels(self, dpi: float) -> list[Scene]:
        """One scene per printed label: each record in turn, each as many times as copies."""
        count = self.record_count()
        records = range(count) if self.records.value and count > 1 else [self.current_record()]
        copies = max(1, min(MAX_COPIES, int(self.copies.value or 1)))
        return [self.scene_for(r, dpi) for r in records for _ in range(copies)]

    async def print(self) -> None:
        if self.blocked or self.queue is None or self.profile is None or self.busy:
            return
        queue, profile, media = self.queue, self.profile, self.document().media
        scenes = self.labels(self.backend.resolution(queue))
        self.busy = True
        self.send.set_enabled(False)
        try:
            result = await run.io_bound(
                self.backend.print, queue, scenes, media, self.fonts, self.title(), profile
            )
        except (PrintError, ComposeError) as error:
            ui.notify(str(error), type="negative", multi_line=True)
            return
        finally:
            self.busy = False
            self.send.set_enabled(self.blocked is None)
        self.settings.remember(media_key(media), queue)
        count = f"{result.pages} label{'s' if result.pages != 1 else ''}"
        ui.notify(f"Sent {count} to {queue} (job {result.job_id}).", type="positive")
        self.dialog.close()
