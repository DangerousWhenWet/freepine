"""The Print dialog: printer, records, copies, a preview at printer dots and the pre-print
check (ADR-0021). Printing goes through the OS driver (printing.jobs)."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from functools import partial
from typing import Any

import skia
from nicegui import run, ui

from open_label.calibration_dialog import CalibrationDialog
from open_label.data.dataset import Value
from open_label.data.formats import clock_text
from open_label.dialogs import Frame
from open_label.document.model import LabelDocument, Media
from open_label.media.library import describe
from open_label.printing.check import (
    Problem,
    barcode_failures,
    data_problems,
    preflight,
    record_list,
    reprinted_problems,
    used_counters,
)
from open_label.printing.compose import (
    IDENTITY,
    ComposeError,
    JobSlots,
    PrinterPage,
    imposed,
    page_size,
    pages,
    slot_origins,
    used_slots,
)
from open_label.printing.cups import PrintError
from open_label.printing.profiles import (
    PrinterIdentity,
    Profile,
    ProfileError,
    ProfileStore,
    media_key,
)
from open_label.printing.settings import PrintSettings
from open_label.render.dots import dots_image, page_dots
from open_label.render.scene import Scene
from open_label.render.skia_output import draw
from open_label.text.fonts import FontLibrary

MAX_PREVIEW_WIDTH = 560  # CSS px
MAX_SHEET_HEIGHT = 420  # CSS px: a whole sheet fits without scrolling
MAX_COPIES = 999
NO_PRINT = skia.Color4f(0.62, 0.62, 0.62, 0.55)  # shading of the zones that do not print
SLOT = skia.ColorSetRGB(0xBD, 0xBD, 0xBD)  # outline of an empty slot


def preview_png(
    width: float,
    height: float,
    placed: Sequence[tuple[Scene, Sequence[float]]],
    fonts: FontLibrary,
    dpi: float,
    profile: Profile | None,
    *,
    smooth: bool = False,
    slots: Sequence[tuple[float, float, float, float]] = (),
    dots: tuple[PrinterPage, float, bool] | None = None,
) -> bytes:
    """A label or a page at `dpi`, with the zones that do not print shaded. `slots`: the
    outlines of empty slots (x, y, width, height), drawn in light grey.

    `dots`: (printer page, printer dpi, back): for a black-only printer, show the dots
    that printer page gets (ADR-0023) instead of `placed`. With `back`, the page is
    turned back into the label's own coordinates."""
    scale = dpi / 25.4
    surface = skia.Surface(max(1, round(width * scale)), max(1, round(height * scale)))
    with surface as canvas:
        canvas.clear(skia.ColorWHITE)
        canvas.scale(scale, scale)
        outline = skia.Paint(Color=SLOT, Style=skia.Paint.kStroke_Style, AntiAlias=smooth)
        for x, y, w, h in slots:
            canvas.drawRect(skia.Rect.MakeXYWH(x, y, w, h), outline)
        if dots is not None:
            _draw_dots(canvas, *dots, fonts, smooth)
        for scene, transform in placed if dots is None else ():
            canvas.save()
            canvas.concat(skia.Matrix.MakeAll(*transform, 0, 0, 1))
            draw(canvas, scene, fonts, antialias=smooth)
            canvas.restore()
        if profile is not None and profile.known:
            paint = skia.Paint(Color4f=NO_PRINT)
            left, top = profile.margin_left, profile.margin_top
            right, bottom = profile.margin_right, profile.margin_bottom
            for rect in (
                skia.Rect.MakeXYWH(0, 0, width, top),
                skia.Rect.MakeXYWH(0, height - bottom, width, bottom),
                skia.Rect.MakeXYWH(0, top, left, height - top - bottom),
                skia.Rect.MakeXYWH(width - right, top, right, height - top - bottom),
            ):
                if rect.width() > 0 and rect.height() > 0:
                    canvas.drawRect(rect, paint)
    return surface.makeImageSnapshot().encodeToData().bytes()


def _draw_dots(
    canvas: skia.Canvas,
    page: PrinterPage,
    dpi: float,
    back: bool,
    fonts: FontLibrary,
    smooth: bool,
) -> None:
    placed = [(c.scene, c.transform) for c in page.placements]
    image = dots_image(page_dots(page.width, page.height, placed, fonts, dpi))
    canvas.save()
    if back and page.placements:
        matrix, inverse = skia.Matrix.MakeAll(*page.placements[0].transform, 0, 0, 1), skia.Matrix()
        if matrix.invert(inverse):
            canvas.concat(inverse)
    size = 25.4 / dpi
    sampling = skia.SamplingOptions(skia.FilterMode.kLinear if smooth else skia.FilterMode.kNearest)
    canvas.drawImageRect(
        image, skia.Rect.MakeWH(image.width() * size, image.height() * size), sampling
    )
    canvas.restore()


def count_text(labels: int, pages: int, media: Media) -> str:
    text = f"{labels} label{'s' if labels != 1 else ''}"
    if media.kind == "sheet":
        text += f" on {pages} sheet{'s' if pages != 1 else ''}"
    elif imposed(media):
        text += f" in {pages} row{'s' if pages != 1 else ''}"
    return text


class PrintDialog:
    """The app gives `scene_for(record, dpi, counter values)`, `record_count()`, `current_record()`,
    `document()` and `title()`. The backend talks to the printing system."""

    def __init__(
        self,
        scene_for: Callable[[int, float | None, Mapping[str, Value]], Scene],
        record_count: Callable[[], int],
        current_record: Callable[[], int],
        document: Callable[[], LabelDocument],
        title: Callable[[], str],
        fonts: FontLibrary,
        backend: Any,
        settings: PrintSettings | None = None,
        profile_changed: Callable[[], None] = lambda: None,
        values_for: Callable[[int], Mapping[str, Value]] = lambda _record: {},
        counters_printed: Callable[[dict[str, int]], None] = lambda _next: None,
        has_file: Callable[[], bool] = lambda: True,
        bind_counters: Callable[[], Callable[[dict[str, int]], None]] | None = None,
    ) -> None:
        self.scene_for = scene_for
        self.values_for = values_for
        self.counters_printed = counters_printed
        # At submission: where the counter advances of the job go when it is accepted.
        self.bind_counters = bind_counters or (lambda: self.counters_printed)
        self.has_file = has_file
        self.first: dict[str, int] = {}  # the first number of each counter in this job
        self.job_time: datetime | None = None  # set while the labels of a job are made
        self._counter_ids: tuple[str, ...] = ()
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
        self.skipped: list[int] = []  # records with a barcode that cannot be encoded
        self.blocked: str | None = None
        self.busy = False
        self.states: dict[str, Any] = {}
        self.profile_changed = profile_changed
        self.calibration = CalibrationDialog(backend, fonts, self._calibrated)

        with ui.dialog() as self.dialog:
            frame = Frame("Print", 840, "print", self.dialog.close)
        with frame.body:
            with ui.element("div").classes("ol-split"):
                with ui.column():
                    ui.label("Job summary").classes("font-medium")
                    with ui.row().classes("w-full items-center no-wrap gap-2"):
                        self.printer = (
                            ui.select(
                                {}, label="Printer", on_change=lambda e: self._choose(e.value)
                            )
                            .props("dense outlined")
                            .classes("flex-1")
                            .mark("print-printer")
                        )
                        ui.button(icon="refresh", on_click=self.reload).props(
                            "flat round dense"
                        ).tooltip("Look for printers again").mark("print-reload")
                    self.media = ui.label().classes("text-sm").mark("print-media")
                    with ui.row().classes("w-full items-center gap-4"):
                        self.records = (
                            ui.radio(
                                {False: "This record", True: "All records"},
                                value=False,
                                on_change=self._changed,
                            )
                            .props("inline dense")
                            .mark("print-records")
                        )
                        ui.space()
                        self.start = (
                            ui.number("Start at slot", value=1, min=1, step=1, format="%d")
                            .props("dense outlined")
                            .classes("w-28")
                            .mark("print-start")
                        )
                        self.start.on("blur", self._changed)
                        self.start.on_value_change(self._changed)
                        self.copies = (
                            ui.number("Copies", value=1, min=1, max=MAX_COPIES, step=1, format="%d")
                            .props("dense outlined")
                            .classes("w-24")
                            .mark("print-copies")
                        )
                        self.copies.on_value_change(self._changed)
                    with (
                        ui.row().classes("w-full items-center gap-4").mark("print-counters") as row
                    ):
                        self.counter_row = row
                        self.numbers = (
                            ui.number(
                                "Numbers", value=1, min=1, max=MAX_COPIES, step=1, format="%d"
                            )
                            .props("dense outlined")
                            .classes("w-24")
                            .tooltip("How many numbers to print")
                            .mark("print-numbers")
                        )
                        self.numbers.on_value_change(self._changed)
                        self.first_fields = ui.row().classes("items-center gap-4")
                        self.counter_note = (
                            ui.label().classes("text-xs text-grey-8").mark("print-counter-note")
                        )
                with ui.column():
                    with ui.element("div").classes("ol-proof"):
                        self.image = (
                            ui.element("img").props('alt="Print proof"').mark("print-image")
                        )
                    self.caption = ui.label().classes("text-xs text-grey-8").mark("print-caption")
            with ui.row().classes("w-full items-center no-wrap"):
                self.problem_list = (
                    ui.column().classes("flex-1 min-w-0 gap-1").mark("print-problems")
                )
                self.calibrate = (
                    ui.button("Calibrate", icon="straighten", on_click=self._open_calibration)
                    .props("flat dense no-caps")
                    .tooltip("Measure the printable area and offset of this printer")
                    .mark("print-calibrate")
                )
        with frame.actions:
            self.summary = ui.label().classes("flex-1 min-w-0 font-medium").mark("print-summary")
            ui.button("Cancel", on_click=self.dialog.close).props("flat").mark("print-cancel")
            self.test = (
                ui.button("Test print", on_click=self.test_print)
                .props("outline")
                .tooltip("One label of the current record")
                .mark("print-test")
            )
            self.send = ui.button("Print", icon="print", on_click=self.print).mark("print-send")

    # ------------------------------------------------------------ state

    def open(self) -> None:
        self.first = {}  # start from each counter's next value
        self._counter_ids = ()
        self.reload()
        self.dialog.open()

    # ---- counters (ADR-0026)

    def _counter_fields(self) -> None:
        """One "first number" field per counter that the label uses."""
        counters = used_counters(self.document())
        ids = tuple(v.id for v in counters)
        for variable in counters:
            self.first.setdefault(variable.id, variable.counter.next)
        self.first = {k: v for k, v in self.first.items() if k in ids}
        self.counter_row.set_visibility(bool(counters))
        self.numbers.set_visibility(bool(counters) and self.record_count() == 0)
        self.counter_note.text = "" if self.has_file() else "Save the label to keep the counter."
        if ids == self._counter_ids:
            return
        self._counter_ids = ids
        self.first_fields.clear()
        with self.first_fields:
            for variable in counters:
                label = "First number" if len(counters) == 1 else f"First {variable.name}"
                field = (
                    ui.number(label, value=self.first[variable.id], min=0, step=1, format="%d")
                    .props("dense")
                    .classes("w-32")
                    .mark(f"print-first-{variable.id}")
                )
                field.on_value_change(lambda e, i=variable.id: self._set_first(i, e.value))

    def _set_first(self, variable_id: str, value: float | None) -> None:
        if value is not None and value >= 0:
            self.first[variable_id] = int(value)
            self._changed()

    def counter_values(self, position: int) -> dict[str, Value]:
        """The counter values of the label at this position among the numbers of the job,
        and the print date and time: one time for the whole job (ADR-0027)."""
        document = self.document()
        moment = self.job_time or datetime.now()
        values = {
            v.id: Value(clock_text(v.clock, v.format, moment))
            for v in document.variables
            if v.clock is not None
        }
        for variable in used_counters(document):
            counter = variable.counter
            number = self.first.get(variable.id, counter.next) + position * counter.step
            values[variable.id] = Value(counter.text(number))
        return values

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

    def _open_calibration(self) -> None:
        if self.queue is not None and not self.backend.unavailable:
            self.calibration.open(self.queue, self.document().media)

    def _calibrated(self) -> None:
        self.refresh()
        self.profile_changed()

    def _changed(self, _event: object = None) -> None:
        if self.dialog.value:  # only while open: open() refreshes anyway
            self.refresh()

    def chosen_records(self) -> list[int]:
        """The records that the user chose to print, each once."""
        count = self.record_count()
        return list(range(count)) if self.records.value and count > 1 else [self.current_record()]

    def printed_records(self) -> list[int]:
        """Each record that prints, once. A label with counters and no data source prints
        its one record as many times as "Numbers". Skipped records do not print
        (ADR-0025). The position in this list gives the counter numbers (ADR-0026)."""
        skipped = set(self.skipped)
        records = [r for r in self.chosen_records() if r not in skipped]
        if self.numbers.visible and records:
            count = max(1, min(MAX_COPIES, int(self.numbers.value or 1)))
            records = records[:1] * count
        return records

    def label_plan(self) -> list[tuple[int, int]]:
        """(record, position) of each printed label: copies repeat each in turn."""
        copies = max(1, min(MAX_COPIES, int(self.copies.value or 1)))
        return [(r, p) for p, r in enumerate(self.printed_records()) for _ in range(copies)]

    def label_records(self) -> list[int]:
        """The record of each printed label."""
        return [r for r, _ in self.label_plan()]

    def job_slots(self) -> JobSlots:
        media = self.document().media
        if media.kind != "sheet":
            return JobSlots()
        return JobSlots(start=int(self.start.value or 1))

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
        self.media.text = describe(media)
        count = self.record_count()
        self.records.set_visibility(count > 1)
        self.records.options = {False: "This record", True: f"All {count} records"}
        self.records.update()
        self.problems, self.blocked, self.profile = [], None, None
        self._counter_fields()
        chosen = self.chosen_records()
        failures = barcode_failures(document, self.values_for, chosen)
        self.skipped = sorted({r for f in failures for r in f.records})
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
        dpi = self.backend.resolution(self.queue) if self.profile is not None else 300
        self.start.set_visibility(media.kind == "sheet")
        if media.kind == "sheet":
            self.start.max = len(slot_origins(media))
            self.start.update()
        labels = self.label_records()
        used: list[list[int]] = [[]]
        if imposed(media):
            try:
                used = used_slots(media, len(labels), self.job_slots())
            except ComposeError as error:
                self.blocked = self.blocked or str(error)
        scene = self.scene_for(self.current_record(), dpi, self.counter_values(0))
        if self.profile is not None:
            checked = sorted({n for page in used for n in page}) if imposed(media) else None
            self.problems += preflight(document, scene, self.profile, checked, dpi)
        self.problems += data_problems(document, self.values_for, chosen)
        self.problems += [f.problem for f in failures]
        self.problems += reprinted_problems(document, self.first, len(self.printed_records()))
        if not labels:
            self.blocked = self.blocked or "No label can print: every record is skipped."
        if imposed(media):
            self._preview_page(media, labels, used[0], dpi)
        else:
            dots = None
            if self.profile is not None and self.profile.black_only:
                across = getattr(self.backend, "tape_page_across", True)
                page = pages([scene], media, self.profile, tape_page_across=across)[0]
                dots = (page, dpi, True)
            png = preview_png(
                scene.width,
                scene.height,
                [(scene, IDENTITY)],
                self.fonts,
                dpi,
                self.profile,
                dots=dots,
            )
            self._show_image(png, round(scene.width * dpi / 25.4), pixelated=True)
        pages_count = len(used) if imposed(media) else len(labels)
        self.summary.text = count_text(len(labels), pages_count, media)
        shaded = self.profile is not None and self.profile.known
        dots_note = (
            "Black dots only. " if self.profile is not None and self.profile.black_only else ""
        )
        self.caption.text = f"{dpi} dpi. {dots_note}" + ("Grey: does not print." if shaded else "")
        self._show_problems()

    def _preview_page(self, media: Media, labels: list[int], first: list[int], dpi: int) -> None:
        """The first page of an imposed job: its labels, the empty slots and the margins."""
        width, height = page_size(media)
        profile = self.profile or Profile(PrinterIdentity("", "", "", ""), "")
        plan = self.label_plan()[: len(first)]
        scenes = [self.scene_for(r, dpi, self.counter_values(p)) for r, p in plan]
        slots = JobSlots(start=first[0]) if first and media.kind == "sheet" else JobSlots()
        placed, dots = [], None
        if scenes:
            page = pages(scenes, media, profile, tape_page_across=False, slots=slots)[0]
            placed = [(c.scene, c.transform) for c in page.placements]
            if profile.black_only:
                dots = (page, dpi, False)
        empty = [
            (x, y, media.width, media.height)
            for n, (x, y) in enumerate(slot_origins(media), start=1)
            if n not in first
        ]
        if media.kind == "sheet":  # a page much larger than the preview: smooth, scaled down
            view = min(dpi, 2 * MAX_PREVIEW_WIDTH * 25.4 / width)
            png = preview_png(
                width,
                height,
                placed,
                self.fonts,
                view,
                self.profile,
                smooth=True,
                slots=empty,
                dots=dots,
            )
            shown = min(MAX_PREVIEW_WIDTH, round(MAX_SHEET_HEIGHT * width / height))
            self._show_image(png, shown, pixelated=False, fixed=True)
        else:
            png = preview_png(
                width, height, placed, self.fonts, dpi, self.profile, slots=empty, dots=dots
            )
            self._show_image(png, round(width * dpi / 25.4), pixelated=True)

    def _show_image(self, png: bytes, dots_w: int, *, pixelated: bool, fixed: bool = False) -> None:
        if fixed:
            shown = min(dots_w, MAX_PREVIEW_WIDTH)
        else:
            zoom = max(1, MAX_PREVIEW_WIDTH // max(dots_w, 1))
            shown = min(dots_w * zoom, MAX_PREVIEW_WIDTH)
        rendering = "pixelated" if pixelated else "auto"
        self.image.props(f'src="data:image/png;base64,{base64.b64encode(png).decode()}"')
        self.image.style(f"width: {shown}px; image-rendering: {rendering}")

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
        self.calibrate.set_enabled(self.queue is not None and not self.backend.unavailable)
        self.send.text = "Print anyway" if self.problems else "Print"
        self.send.set_enabled(self.blocked is None and not self.busy)
        self.test.set_enabled(self._can_test() and not self.busy)

    def counter_advances(self) -> dict[str, int]:
        """Each counter's next value after the job that the dialog shows now: past its
        numbers, never lower than before (ADR-0026)."""
        count = len(self.printed_records())
        advanced = {}
        for variable in used_counters(self.document()):
            counter = variable.counter
            last_next = self.first.get(variable.id, counter.next) + count * counter.step
            advanced[variable.id] = max(counter.next, last_next)
        return advanced

    def _can_test(self) -> bool:
        """A test print needs a printer, and a current record that is not skipped."""
        if self.backend.unavailable or self.queue is None or self.profile is None:
            return False
        return self.current_record() not in self.skipped

    # ------------------------------------------------------------ printing

    def labels(self, dpi: float) -> list[Scene]:
        """One scene per printed label, in order. All labels get the same print time."""
        self.job_time = datetime.now()
        try:
            return [self.scene_for(r, dpi, self.counter_values(p)) for r, p in self.label_plan()]
        finally:
            self.job_time = None

    async def print(self) -> None:
        if self.blocked or self.queue is None or self.profile is None or self.busy:
            return
        dpi = self.backend.resolution(self.queue)
        skipped = f" Skipped {record_list(self.skipped)}." if self.skipped else ""
        # The numbers of the submitted labels, and the document they belong to. The
        # dialog can change while the printer works on the job (#189).
        advanced = self.counter_advances()
        apply = self.bind_counters() if advanced else None
        await self._send(self.labels(dpi), self.title(), skipped, advanced, apply)

    async def test_print(self) -> None:
        """One label of the current record, without a mark (ADR-0025). It does not count
        as a print of the job: when counters exist, it consumes no values (#21)."""
        if not self._can_test() or self.busy:
            return
        assert self.queue is not None
        dpi = self.backend.resolution(self.queue)
        scene = self.scene_for(self.current_record(), dpi, self.counter_values(0))
        await self._send([scene], f"{self.title()} (test)", "", test=True)

    async def _send(
        self,
        scenes: list[Scene],
        title: str,
        note: str,
        advanced: dict[str, int] | None = None,
        apply: Callable[[dict[str, int]], None] | None = None,
        test: bool = False,
    ) -> None:
        """Submit the job. When the printer accepts it, apply the counter advances that
        were captured with the scenes. A test print or a failed job uses no numbers."""
        assert self.queue is not None and self.profile is not None
        queue, profile, media = self.queue, self.profile, self.document().media
        self.busy = True
        self.send.set_enabled(False)
        self.test.set_enabled(False)
        try:
            job = partial(
                self.backend.print,
                queue,
                scenes,
                media,
                self.fonts,
                title,
                profile,
                slots=self.job_slots(),
            )
            result = await run.io_bound(job)
        except (PrintError, ComposeError) as error:
            ui.notify(str(error), type="negative", multi_line=True)
            return
        finally:
            self.busy = False
            self.send.set_enabled(self.blocked is None)
            self.test.set_enabled(self._can_test())
        if advanced and apply is not None and not test:
            apply(advanced)
            self.first = {}
        try:  # a preference: it must not stop the counters or the report (#188)
            self.settings.remember(media_key(media), queue)
        except OSError as error:
            ui.notify(f"The printer choice cannot be saved: {error}", type="warning")
        count = (
            "a test label"
            if test
            else count_text(result.labels or len(scenes), result.pages, media)
        )
        ui.notify(f"Sent {count} to {queue} (job {result.job_id}).{note}", type="positive")
        self.dialog.close()
