"""The Print dialog: printer, records, copies, a preview at printer dots and the pre-print
check (ADR-0021). Printing goes through the OS driver (printing.jobs)."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import Any

import skia
from nicegui import background_tasks, run, ui

from freepine.calibration_dialog import CalibrationDialog
from freepine.data.dataset import DataSet, DrivingRead, Value
from freepine.dialogs import Frame
from freepine.document.model import LabelDocument, Media
from freepine.form_view import FormView
from freepine.lookup_feedback import LookupFeedback
from freepine.media.library import describe
from freepine.printing import planner
from freepine.printing.check import Problem, TextFitCache, record_list, used_counters
from freepine.printing.compose import (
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
from freepine.printing.cups import NoAnswer, PrintError
from freepine.printing.form import (
    FormState,
    HeldLabel,
    LabelStep,
    LabelSteps,
    Remembered,
    StaleProof,
    form,
)
from freepine.printing.history import (
    Reprint,
    ReprintError,
    history_groups,
    job_details,
    label_entries,
    reprint,
    series_title,
)
from freepine.printing.planner import MAX_COPIES, Choices, Job, clamp
from freepine.printing.profiles import (
    PrinterIdentity,
    Profile,
    ProfileError,
    ProfileStore,
    media_key,
)
from freepine.printing.selection import RangeError, Snapshot, selected
from freepine.printing.settings import PrintSettings
from freepine.printing.state import SOFT_PROBLEMS, LabelState, Reservation, SeriesStep, StateError
from freepine.record_review import MODES, RecordReview
from freepine.recovery import data_dir
from freepine.render.chosen import ImageFiles
from freepine.render.dots import dots_image, page_dots
from freepine.render.scene import Scene, build_scene
from freepine.render.skia_output import draw
from freepine.text.fonts import FontLibrary
from freepine.units import stock_unit

MAX_PREVIEW_WIDTH = 560  # CSS px
MAX_SHEET_HEIGHT = 420  # CSS px: a whole sheet fits without scrolling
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


REVIEW_ROWS = 10  # labels on one page of the review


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
        label_state: Callable[[], LabelState] | None = None,
        lookups: Callable[[Mapping[str, Value]], Mapping[str, Value]] | None = None,
        counters_changed: Callable[[LabelState], None] = lambda _state: None,
        save_defaults: Callable | None = None,
        reload_data: Callable = lambda: None,
        data: Callable[[], DataSet] | None = None,
        assets: Callable[[], ImageFiles] = lambda: ImageFiles({}),
    ) -> None:
        self.assets = assets
        self.data = data
        self.reload_data = reload_data
        self.scene_for = scene_for
        self.values_for = values_for
        # The open label's counters and print history (ADR-0036). A job keeps the state of
        # the label that submitted it, also if another label is open when it ends (#189).
        self.label_state = label_state or (lambda: LabelState(self.document()))
        # Fills looked-up fields again when an input is their key (ADR-0037)
        self.lookups = lookups or (lambda values: values)
        self.counters_changed = counters_changed
        self.first: dict[str, int] = {}  # the first number of each counter in this job
        self.chosen: set[str] = set()  # counters whose first number the user typed
        self.state_problem: tuple[str, str] | None = None
        self.first_inputs: dict[str, Any] = {}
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
        self.job: Job | None = None  # the job that the dialog shows
        self.fits: TextFitCache = {}  # text measurements, kept between refreshes (#239)
        self.blocked: str | None = None
        self.busy = False
        self.states: dict[str, Any] = {}
        self.profile_changed = profile_changed
        self.calibration = CalibrationDialog(backend, fonts, self._calibrated)

        self.save_defaults = save_defaults
        self.memory = Remembered(data_dir() / "form-values.json")
        self.syncing = False
        self.generation = 0
        self.waiting_enter = None
        self.pending_lookup = False
        self.started = False
        self.steps = None
        with ui.dialog() as self.dialog:
            self.frame = frame = Frame("Print", 1120, "print", self._stop)
        with frame.body:
            self.page = (
                ui.toggle(
                    {"job": "Job", "records": "Records", "preflight": "Preflight"}, value="job"
                )
                .props("dense no-caps unelevated")
                .mark("print-view")
            )
            self.page.on_value_change(self._page)
            self.review = RecordReview(self._selection_changed, self._reload_records)
            self.history_box = ui.column().classes("w-full")
            with ui.element("div").classes("ol-job-grid") as self.layout:
                self.form_box = ui.column().classes("ol-inspector ol-live-form")
                with ui.column().classes("ol-job-controls") as self.job_controls:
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
                    self.mode_text = ui.label().classes("text-xs").mark("print-mode")
                    self.quantity = ui.label().mark("print-quantity")
                    self.media = ui.label().classes("text-sm").mark("print-media")
                    with ui.row().classes("w-full items-center gap-4"):
                        self.records = (
                            ui.radio(
                                {False: "This record", True: "All records"},
                                value=False,
                                on_change=self._quick_mode,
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
                    self.new_history = (
                        ui.button("Start new history", on_click=self._start_new_history)
                        .props("flat dense no-caps")
                        .mark("print-new-history")
                    )
                    self.new_history.set_visibility(False)
                with ui.column().classes("ol-job-proof") as self.proof_box:
                    with ui.element("div").classes("ol-proof"):
                        self.image = (
                            ui.element("img").props('alt="Print proof"').mark("print-image")
                        )
                    with ui.row().classes("w-full items-center justify-between gap-1") as self.nav:
                        self.back = ui.button(
                            icon="chevron_left", on_click=lambda: self._navigate(-1)
                        ).props('flat round dense aria-label="Previous selected record"')
                        self.which = ui.label().classes("text-xs").mark("proof-record")
                        self.forward = ui.button(
                            icon="chevron_right", on_click=lambda: self._navigate(1)
                        ).props('flat round dense aria-label="Next selected record"')
                    self.caption = ui.label().classes("text-xs text-grey-8").mark("print-caption")
            with ui.row().classes("w-full items-center no-wrap"):
                self.problem_list = (
                    ui.column()
                    .classes("flex-1 min-w-0 gap-1 ol-job-errors")
                    .props('tabindex=0 aria-label="Print problems"')
                    .mark("print-problems")
                )
                self.calibrate = (
                    ui.button("Calibrate", icon="straighten", on_click=self._open_calibration)
                    .props("flat dense no-caps")
                    .tooltip("Measure the printable area and offset of this printer")
                    .mark("print-calibrate")
                )
        with frame.actions:
            self.summary = ui.label().classes("flex-1 min-w-0 font-medium").mark("print-summary")
            self.stop = ui.button("Stop", on_click=self._stop).props("outline").mark("print-stop")
            self.cancel = (
                ui.button("Cancel", on_click=self._stop).props("flat").mark("print-cancel")
            )
            self.test = (
                ui.button("Test print", on_click=self.test_print)
                .props("outline")
                .tooltip("One label of the current record")
                .mark("print-test")
            )
            self.send = ui.button("Print", icon="print", on_click=self.print).mark("print-send")

    # ------------------------------------------------------------ state

    def open(self, *, operator: bool = False) -> None:
        if self.busy:
            return
        self.operator = operator
        self.steps = None
        self.started = False
        self.first, self.chosen = {}, set()  # start from each counter's next value
        self._counter_ids = ()
        self.position = 0
        self.job = None
        self.fits = {}
        self.proof = None
        self.page.value = "job"
        self.syncing = True
        self.records.value = False
        self.syncing = False
        doc = self.document()
        self.review.reset(doc, None if operator else self.save_defaults)
        self.frame.heading.text = f"Operator · {self.title()}" if operator else "Print"
        self.frame.card.style(
            f"width:{'96vw' if operator else '1120px' if form(doc).fields else '880px'}"
        )
        self.page.options = {"job": "Job", "records": "Records", "preflight": "Preflight"}
        if operator:
            self.page.options["history"] = "History"
        self.page.update()
        self.cancel.text = "Close" if operator else "Cancel"
        self._new_form()
        self._page()
        self.reload()
        self.dialog.open()
        self._focus()

    def _new_form(self):
        self.driving: DrivingRead | None = None
        self.query = None
        self.request = None
        definition = form(self.document())
        self.key = self.document().document_id
        saved = self.memory.load(self.key) if self.key else {}
        keyed = self.memory.load_keyed(self.key, definition) if self.key else {}
        self.state = FormState.start(definition, saved, keyed)
        self.level = "job" if definition.job_fields else "label"
        self._inputs()

    def _inputs(self):
        self.form_box.clear()
        self.form_box.set_visibility(not self.state.form.empty())
        self.layout.classes(
            remove="ol-with-form" if self.state.form.empty() else None,
            add="ol-with-form" if not self.state.form.empty() else None,
        )
        with self.form_box:
            if self.level == "label" and self.state.form.job_fields and not self.started:
                ui.button("Job inputs", icon="arrow_back", on_click=self._back_to_job).props(
                    "dense flat"
                ).mark("job-inputs")
            if self._holding():
                with ui.row().classes("w-full items-center gap-1"):
                    if self.steps.current():
                        ui.button(
                            "Previous label",
                            icon="arrow_back",
                            on_click=lambda: self._go(self.steps.index - 1),
                        ).props("dense flat no-caps").mark("previous-label").set_enabled(
                            self.steps.index > 0
                        )
                    ui.space()
                    ui.button("Start over", on_click=self._start_over).props(
                        "dense flat no-caps"
                    ).mark("start-over")
            self.step_text = ui.label().classes("font-medium").mark("step-title")
            self.form_view = FormView(self.state, "live")
            if self._reviewing():
                self.review_box = ui.column().classes("w-full gap-0").mark("held-labels")
            else:
                self.form_view.section(
                    self.level, "Once per job" if self.level == "job" else "Each label"
                )
            self.feedback = LookupFeedback(self.document(), self.form_view)
            self.editing_key = None
            self.cue = ui.label().classes("ol-note").props("role=status").mark("form-cue")
            for key, widget in self.form_view.inputs.items():
                if key in self.feedback.keys and isinstance(widget, ui.input):
                    widget.on_value_change(lambda k=key: self._edit_key(k))
                    widget.on("blur", lambda k=key: self._commit_key(k))
                else:
                    widget.on_value_change(self._changed)
                widget.on(
                    "keydown.enter",
                    self._enter_handler(key),
                    js_handler="""e => {
                    if(e.repeat || e.isComposing) return
                    if(e.target.getAttribute('aria-expanded')==='true') return
                    e.preventDefault()
                    e.stopPropagation()
                    emit()
                }""",
                )

    def _edit_key(self, key):
        if self.form_view.showing or self.busy or not self.dialog.value:
            return
        self.editing_key = key
        self.waiting_enter = None
        self.generation += 1
        self.job = None
        self.proof = None
        self.proof_box.set_visibility(False)
        self.feedback.clear()
        self.problem_list.clear()
        self.cue.text = "Press Enter or leave the field to look up the value."
        self.summary.text = "Editing lookup key"
        self.send.disable()
        self.test.disable()

    def _commit_key(self, key):
        if self.editing_key == key and self.dialog.value:
            self.editing_key = None
            self.refresh()

    def _enter_handler(self, key):
        def enter():
            if self.busy or self.page.value != "job" or key not in self.form_view.inputs:
                return
            if not self.dialog.value:
                return
            result = self.state.check(key)
            if result.blocks:
                self.form_view.messages[key].text = result.message
                self._focus(key)
                return
            self._commit_key(key)
            keys = list(self.form_view.inputs)
            index = keys.index(key)
            if index + 1 < len(keys):
                self._focus(keys[index + 1])
            elif self.state.blocking(self.level):
                self._focus(self.state.blocking(self.level)[0])
            elif self._reading():
                self.waiting_enter = key
            elif self.level == "job" and self.state.form.label_fields:
                self._begin()
            elif self.level == "label" and self._together():
                self._next()  # holds the label: nothing prints (ADR-0049)
            elif (
                self.document().print
                and self.document().print.print_when_complete
                and self.state.complete(self.level)
                and not self.problems
                and not self.large
            ):
                return self._print_from_enter(self.generation)
            else:
                self._focus_button()

        return enter

    async def _print_from_enter(self, generation):
        if generation == self.generation and self.page.value == "job":
            await self.print()

    def _reading(self):
        return (
            self.job is None
            or self.pending_lookup
            or (self.query is not None and self.driving is None)
        )

    async def _resume_enter(self, generation):
        if generation != self.generation or not self.waiting_enter or self._reading():
            return
        key, self.waiting_enter = self.waiting_enter, None
        if self.blocked and not (self.level == "job" and self.state.form.label_fields):
            return
        with self.dialog.client:
            send = self._enter_handler(key)()
            if send is not None:
                await send

    def _focus_button(self):
        self.dialog.client.run_javascript(f"getHtmlElement({self.send.id})?.focus()")

    def _focus(self, key=None):
        if self.form_view.inputs:
            key = key or next(iter(self.form_view.inputs))
            widget = self.form_view.inputs[key]
            self.dialog.client.run_javascript(f"""requestAnimationFrame(()=>{{
              let el=getHtmlElement({widget.id})
              if(el) (el.querySelector('input:not([type=hidden]),[tabindex="0"]')||el).focus()
            }})""")

    def _back_to_job(self):
        if self.started or self.busy:
            return
        self.level = "job"
        self._inputs()
        self.refresh()
        self._focus()

    def _begin(self):
        if (
            self.busy
            or self.pending_lookup
            or not self.state.complete("job")
            or self.invalid
            or not self.job
            or not self.job.choices.records
        ):
            return
        self.level = "label"
        self._inputs()
        self.page.value = "job"
        self.refresh()
        self._focus()

    # ---- labels that print together (ADR-0049)

    def _together(self) -> bool:
        settings = self.document().print
        return settings is not None and settings.per_label_output == "together"

    def _holding(self) -> bool:
        """Labels are held: the records, the copies and the job inputs cannot change."""
        return bool(self.started and self.steps and self.steps.together)

    def _reviewing(self) -> bool:
        return bool(self.steps and self.steps.reviewing)

    def _next(self) -> None:
        """Hold the current label and open the next one, or the review."""
        if self.busy or self.pending_lookup or self.blocked or not self.steps or not self.proof:
            return
        try:
            self.steps.hold(self.proof, self.step_values)
        except StaleProof:
            self.refresh()
            return
        self.started = True
        self._show_step()

    def _go(self, index: int) -> None:
        if not self.busy and self.steps:
            self.steps.go(index)
            self._show_step()

    def _show_step(self) -> None:
        self.waiting_enter = None
        self.editing_key = None
        self.position = 0
        self._inputs()
        self.refresh()
        if not self._reviewing():
            self._focus()
        elif not self.problems and not self.blocked:
            self._focus_button()

    async def _discard(self, question: str, action: str) -> bool:
        """Ask before held labels are lost."""
        if not self._holding():
            return True
        with ui.dialog() as confirm, ui.card():
            ui.label(question)
            ui.label("Nothing was printed. The values that you entered are lost.")
            with ui.row():
                ui.button("Keep them", on_click=lambda: confirm.submit(False)).props(
                    "autofocus"
                ).mark("keep-held")
                ui.button(action, on_click=lambda: confirm.submit(True)).props("flat").mark(
                    "discard-held"
                )
        approved = await confirm
        confirm.delete()
        return bool(approved) and not self.busy and self.dialog.value

    async def _start_over(self) -> None:
        if self.busy or not await self._discard("Start over?", "Start over"):
            return
        entered = dict(self.state.typed)
        self.steps, self.started, self.position = None, False, 0
        self._new_form()
        for item in self.state.form.job_fields:  # the job inputs stay, to be changed
            if item.id in entered:
                self.state.set(item.id, entered[item.id])
        self._inputs()
        self.refresh()
        self._focus()

    async def _stop(self):
        if self.busy or not await self._discard("Discard the held labels?", "Discard"):
            return
        self.waiting_enter = None
        if self.steps:
            self.steps.stop()
        self.dialog.close()

    def _page(self):
        page = self.page.value
        if page != "job":
            self.waiting_enter = None
        target = self.review.grid if page == "records" else self.layout
        if self.proof_box.parent_slot.parent is not target:
            self.proof_box.move(target)
        self.layout.set_visibility(page == "job")
        self.review.controls.set_visibility(page == "records")
        self.review.results.set_visibility(page == "preflight")
        self.history_box.set_visibility(page == "history")
        for control in (self.summary, self.problem_list, self.test):
            control.set_visibility(page != "history")
        if page == "history":
            self._history()
        if self.job:
            self.review.display(self.job, page)
            self._show_problems()
        if page == "job":
            self._focus()

    def _quick_mode(self):
        if not self.syncing:
            self.review.mode.value = "all" if self.records.value else "current"

    def _selection_changed(self):
        self.syncing = True
        mode = self.review.mode.value
        self.records.value = {"current": False, "all": True}.get(mode)
        self.syncing = False
        self.position = 0
        self._changed()

    def _reload_records(self):
        if self.document().driving_inputs():
            self.query = None
            self.refresh()
        else:
            self.reload_data()

    def data_changed(self):
        if not self.dialog.value or self.busy or self.editing_key:
            return
        if self.started:
            # Keep the original series, but resolve the current step against the new lookup.
            if self.pending_lookup:
                self._data_ready()
            return
        if self.driving and self.driving.status == "failed":
            self.query = None
        self.review.rematch(self.snapshot())
        self.position = 0
        self._data_ready()

    def _reset_selection(self):
        self.review.new_records()
        self.syncing = True
        self.records.value = False
        self.syncing = False

    def _update_query(self):
        wanted = self.document().driving_inputs()
        if not wanted or self.started:
            return
        inputs = self.state.values("job")
        key = tuple((f, inputs[f].text.strip() if f in inputs else "") for f in wanted)
        if key == self.query:
            return
        self.query = key
        self.request = object()
        self.position = 0
        self._reset_selection()
        missing = tuple(f for f, value in key if not value)
        self.driving = DrivingRead("needs-input", key, missing) if missing else None
        if not missing and self.data:
            background_tasks.create(self._read_records(self.request, self.data(), inputs))

    async def _read_records(self, request, data, inputs):
        # Debounce typing. A new request also invalidates an older read of the same key.
        await asyncio.sleep(0.2)
        if request is not self.request or not self.dialog.value:
            return
        read = await run.io_bound(data.read_driving, inputs)
        if (
            not read
            or request is not self.request
            or not self.dialog.value
            or not read.matches(self.state.values("job"))
        ):
            return
        with self.dialog.client:
            self.driving = read
            self._reset_selection()
            self._data_ready()

    def _current(self):
        return 0 if self.query else self.current_record()

    def snapshot(self):
        data = self.data().with_driving(self.driving) if self.data and self.driving else None
        return Snapshot(
            self.document().model_copy(update={"print": self.review.settings()}),
            data.records() if data else 0 if self.query else self.record_count(),
            data.values if data else self.values_for,
            inputs=self.state.values(),
            lookup=data.lookups if data else self.lookups,
            driving=self.driving,
            images=self.assets().copy(),
        )

    def _navigate(self, delta):
        self.position += delta
        self.refresh()

    def _scene(self, record, dpi, counters):
        return self.scene_for(record, dpi, {**self.job.snapshot.values(record), **counters})

    # ---- counters (ADR-0026)

    def _counter_fields(self) -> None:
        """One "first number" field per counter that the label uses."""
        counters = used_counters(self.document())
        ids = tuple(v.id for v in counters)
        state = self.label_state()
        self.state_problem = state.problem()
        next_values = state.next_values() if counters else {}
        for variable in counters:
            if variable.id not in self.chosen:
                self.first[variable.id] = next_values[variable.id]
        self.first = {k: v for k, v in self.first.items() if k in ids}
        self.chosen &= set(ids)
        self.counter_row.set_visibility(bool(counters))
        self.numbers.set_visibility(bool(counters) and not self.query and self.record_count() == 0)
        unsaved = state.file is None
        self.counter_note.text = "Save the label to keep the counter." if unsaved else ""
        self.new_history.set_visibility(
            self.state_problem is not None and self.state_problem[0] == "foreign"
        )
        if ids == self._counter_ids:
            for variable in counters:  # the next values can change between refreshes
                field = self.first_inputs.get(variable.id)
                if field is not None and field.value != self.first[variable.id]:
                    field.value = self.first[variable.id]
            return
        self._counter_ids = ids
        self.first_fields.clear()
        self.first_inputs = {}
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
                self.first_inputs[variable.id] = field

    def _set_first(self, variable_id: str, value: float | None) -> None:
        if value is not None and value >= 0 and self.first.get(variable_id) != int(value):
            self.first[variable_id] = int(value)
            self.chosen.add(variable_id)
            self._changed()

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
        if self.dialog.value and not self.form_view.showing:
            self.refresh()

    def _profile(self) -> Profile | None:
        try:
            store = ProfileStore()
        except ProfileError as error:
            self.problems.append(Problem(f"{error} Your own printer values are not used."))
            store = None
        return self.backend.profile(self.queue, self.document().media, store)

    def choices(self, records) -> Choices:
        return Choices(
            records=records,
            copies=clamp(self.copies.value),
            numbers=clamp(self.numbers.value),
            start=int(self.start.value or 1),
            first=dict(self.first),
        )

    def _data_ready(self):
        self.refresh(keep_enter=True)
        if self.waiting_enter and not self._reading():
            background_tasks.create(self._resume_enter(self.generation))

    def refresh(self, *, keep_enter=False):
        if self.busy or self.editing_key:
            return
        if not keep_enter:
            self.waiting_enter = None
        self.generation += 1
        self._update_query()
        snapshot = self.snapshot()
        if self._update_defaults(snapshot):  # a job default can change the query
            self._update_query()
            snapshot = self.snapshot()
        self._counter_fields()
        self.invalid = None
        try:
            records = (
                []
                if self.query and not snapshot.count
                else selected(self.review.selection(self._current()), snapshot)
            )
        except (RangeError, ValueError) as error:
            self.invalid = str(error)
            records = []
        choices = self.choices(records)
        if self.started:
            job = self.steps.job
            if self.steps.together:  # nothing is reserved yet, and the start slot can change
                job.choices = replace(job.choices, start=choices.start, first=choices.first)
            self._present(job)
            return
        self.steps = None
        self.job = None
        if len(records) > 40:
            self.blocked = "Checking records…"
            self.summary.text = self.blocked
            self.send.disable()
            self.test.disable()
            background_tasks.create(self._calculate(snapshot, choices, self.generation))
        else:
            self._present(self._plan(snapshot, choices))

    def _update_defaults(self, snapshot) -> bool:
        """Defaults that use fields, and values remembered for a key, change with the
        inputs, lookups and the record: find them again and show them where nobody typed
        (#346, ADR-0049)."""
        if not any(f.prompt.default or f.prompt.remember_by for f in self.state.form.fields):
            return False
        if self._reviewing():
            return False
        step = self.steps.current() if self.started and self.steps else None
        if step is not None:
            return self._show_defaults(snapshot, step.record)
        # The first label's record is not known before the job is planned: `_present`
        # calculates the per-label defaults then (#393).
        return self._show_defaults(
            snapshot, self._current(), "job" if self.level == "label" else None
        )

    def _show_defaults(self, snapshot, record, level=None) -> bool:
        changed = set()
        try:
            values = snapshot.values(record)
            # A remembered value can change a default, and a default can be a key.
            for _ in self.state.form.fields:
                found = self.state.update_remembered(values, level)
                found += self.state.update_defaults(values, level)
                if not found:
                    break
                changed.update(found)
                values = {**snapshot.values_for(record), **self.state.values()}
                values = snapshot.lookup(values) if snapshot.lookup else values
        except (IndexError, KeyError, ValueError):
            return False
        if getattr(self, "form_view", None) is not None:
            self.form_view.show(changed)
        return bool(changed)

    async def _calculate(self, snapshot, choices, generation):
        await asyncio.sleep(0.15)
        if generation != self.generation:
            return
        job = await run.io_bound(self._plan, snapshot, choices)
        if job and generation == self.generation and self.dialog.value:
            with self.dialog.client:
                self._present(job)
                await self._resume_enter(generation)

    def _plan(self, snapshot, choices):
        job = planner.plan_snapshot(
            snapshot.document, snapshot, choices, self.fonts, self.fits, self.label_state()
        )
        # A per-label barcode cannot be checked until that label has its inputs.
        per_label = {v.id for v in snapshot.document.variables if v.prompt and v.prompt.per_label}
        job.unasked = frozenset(per_label)
        if per_label:
            job.failures = [
                f
                for f in job.failures
                if not any(getattr(part, "variable", None) in per_label for part in f.element.data)
            ]
        job.record_plans()
        return job

    def _check_printer(self, job) -> int:
        """Start the lists of problems with those of the printer. Returns its dpi."""
        media = job.document.media
        self.problems, self.blocked, self.profile = [], None, None
        self.skipped = job.skipped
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
        return dpi

    def _present(self, job):
        document = self.document()
        self.job = job
        self.proof = None
        self.total_labels = sum(p.quantity for p in job.record_plans()) * (
            clamp(job.choices.numbers) if job.counted else 1
        )
        self.large = self.total_labels > planner.LARGE_JOB
        self.pending_lookup = job.snapshot.pending
        self.review.display(job, self.page.value)
        self.mode_text.set_visibility(
            bool(self.review.filters) or self.review.mode.value in ("checked", "ranges")
        )
        self.mode_text.text = MODES[self.review.mode.value] + (
            " · filtered" if self.review.filters else ""
        )
        quantity = job.quantity_field() if not job.counted else None
        self.copies.set_visibility(quantity is None)
        self.quantity.text = f"Quantity · {quantity.name}" if quantity else ""
        self.quantity.set_visibility(bool(quantity))
        if self.level == "label" and self.state.form.label_fields and not self.steps:
            self.steps = LabelSteps(job, self.state, self._together())
        step = self.steps.current() if self.steps else None
        together = bool(self.steps and self.steps.together)
        if step and not self.started:
            self._show_defaults(job.snapshot, step.record, "label")
        self.step_text.text = _step_title(step) if step else ""
        holding = self._holding()
        self.stop.set_visibility(bool(step) and not together)
        self.cancel.set_visibility(not step or together)
        self.cancel.text = "Close" if self.operator and not holding else "Cancel"
        locked = self.started and not together
        self.job_controls.props("inert" if locked else "", remove="" if locked else "inert")
        # The printer and the start slot can change until the labels are sent.
        for control in (self.records, self.copies, self.numbers, *self.first_inputs.values()):
            control.set_enabled(not holding)
        self.dialog.props("persistent" if holding else "", remove="" if holding else "persistent")
        self.page.set_enabled(not self.started)
        self.proof_box.set_visibility(bool(job.choices.records))
        self.review.controls.props(
            "inert" if self.started else "", remove="" if self.started else "inert"
        )
        if self._reviewing():
            self._present_review(job)
            return
        missing = self.state.blocking(self.level)
        fields = self.state.fields(self.level)
        self.cue.text = (
            (
                "Next input · " + self.state.form.field(missing[0]).caption
                if missing
                else "Ready"
                if together
                else "Ready to print"
            )
            if fields
            else ""
        )
        if step and step.copy > 1 and fields:  # it looks almost the same as the last one
            self.cue.text = f"Another label of record {step.record + 1} · {self.cue.text}"
        record_ids = list(job.choices.records)
        self.position = max(0, min(self.position, len(record_ids) - 1))
        record = (
            step.record if step else record_ids[self.position] if record_ids else self._current()
        )
        position = (
            step.position
            if step
            else sum(p.quantity > 0 for p in job.record_plans()[: self.position])
        )
        self.nav.set_visibility(len(record_ids) > 1 and not step)
        self.back.set_enabled(self.position > 0)
        self.forward.set_enabled(self.position + 1 < len(record_ids))
        self.which.text = f"Record {record + 1} · {self.position + 1} of {len(record_ids)}"

        media = document.media
        self.media.text = describe(media, stock_unit(self.settings.unit))
        count = job.snapshot.count
        self.records.set_visibility(count > 1)
        self.records.options = {False: "This record", True: f"All {count} records"}
        self.records.update()
        dpi = self._check_printer(job)
        if self.query and not count:
            self.feedback.clear()
            self.blocked = job.blocked() if self.driving else "Reading records…"
            for field in self.state.form.label_fields:
                if field.id in document.driving_inputs():
                    self.blocked = f'Ask "{field.caption}" once per job. The records depend on it.'
                    break
            self.cue.text = self.blocked
            self.summary.text = "0 records" if self.driving else "Reading records…"
            self._show_problems()
            return
        if self.query and not missing:
            self.cue.text = "1 record returned" if count == 1 else f"{count:,} records returned"
        labels = self.total_labels
        used: list[list[int]] = [[]]
        try:
            used = job.used_slots()
        except ComposeError as error:
            self.blocked = self.blocked or str(error)
        if step:
            self.step_values = job.snapshot.lookup(
                {**job.snapshot.values(step.record), **self.state.values()}
            )
            self.proof = self.steps.prepare(
                lambda current, values: self.scene_for(
                    current.record,
                    dpi,
                    {**self.step_values, **job.counter_values(current.position)},
                )
            )
            scene = self.proof.scene
            # Check the values for this step with its own counter numbers.
            snapshot = Snapshot(
                document,
                job.snapshot.count,
                job.snapshot.values,
                inputs=self.state.values(),
                lookup=job.snapshot.lookup,
                driving=job.snapshot.driving,
                images=job.snapshot.images,
            )
            first = {
                v.id: job.choices.first[v.id] + step.position * v.counter.step
                for v in used_counters(document)
            }
            actual = planner.plan_snapshot(
                document,
                snapshot,
                Choices([record], first=first),
                self.fonts,
                self.fits,
                self.label_state(),
            )
            self.pending_lookup = snapshot.pending or (not self.started and self.pending_lookup)
            if actual.failures:
                self.blocked = "This label has a barcode that cannot be encoded."
            labels = step.copies
            if used[0] and together and media.kind == "sheet":
                used = _step_slots(used, self.steps.steps, step)
            elif used[0]:
                used = used_slots(media, labels, job.slots())
        else:
            scene = self._scene(record, dpi, job.counter_values(position))
        checked = sorted({n for page in used for n in page}) if imposed(media) else None
        self.problems += (
            job.problems(job.snapshot.values, scene, self.profile, dpi, checked)
            if not step
            else actual.problems(actual.snapshot.values, scene, self.profile, dpi, checked)
        )
        if step and job.skipped:
            self.problems.append(Problem("Skipped " + record_list(job.skipped) + "."))
        if missing:
            self.blocked = self.blocked or self.cue.text
        self.blocked = self.invalid or self.blocked
        self.blocked = self.blocked or job.blocked()
        if self.state_problem is not None:
            kind, message = self.state_problem
            if kind in SOFT_PROBLEMS:
                self.problems.insert(0, Problem(message))
            else:
                self.blocked = self.blocked or message
        if imposed(media) and used:
            shown = [scene] * len(used[0]) if step else [scene] if self.position else None
            self._preview_page(job, used[0], dpi, shown)
        else:
            self._preview_label(scene, dpi)
        pages_count = len(used) if imposed(media) else labels
        self.summary.text = count_text(labels, pages_count, media)
        if step:
            self.summary.text = f"Label {step.index + 1} of {step.total}" + (
                f" · {step.copies} copies" if step.copies > 1 else ""
            )
        elif len(record_ids) > 1:
            self.summary.text += f" · {len(record_ids)} selected"
        if self.large and not self.started:
            self.summary.text += " · Confirmation required"
        self._caption(dpi)
        if self.feedback.dependencies:
            shown = actual if step else job
            self.feedback.display(shown.snapshot.values(record), record)
            if not missing and any(note.text for note in self.feedback.notes.values()):
                self.cue.text = ""
        if self.pending_lookup:
            self.cue.text = "Waiting for lookup results…"
        self._show_problems()

    def _caption(self, dpi: int) -> None:
        shaded = self.profile is not None and self.profile.known
        dots_note = (
            "Black dots only. " if self.profile is not None and self.profile.black_only else ""
        )
        self.caption.text = f"{dpi} dpi. {dots_note}" + ("Grey: does not print." if shaded else "")

    def _preview_label(self, scene: Scene, dpi: int) -> None:
        """One label on tape or a single roll."""
        media = self.document().media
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

    def _present_review(self, job) -> None:
        """All held labels, before they are sent as one job (ADR-0049)."""
        media = job.document.media
        self.media.text = describe(media, stock_unit(self.settings.unit))
        self.step_text.text = f"Review · {_label_count(self.total_labels)}"
        self.cue.text = "Select a label to change it."
        dpi = self._check_printer(job)
        used: list[list[int]] = [[]]
        try:
            used = job.used_slots()
        except ComposeError as error:
            self.blocked = self.blocked or str(error)
        args = (job, self.steps.labels(), used, self.profile, dpi, self.label_state())
        args += (self.assets().copy(),)
        if len(self.steps.steps) <= 40:
            self._show_review(job, self._check_held(*args), used, dpi)
            return
        self.summary.text = "Checking labels…"
        self.send.disable()
        self.test.disable()
        self.pending_lookup = True  # Print waits
        background_tasks.create(self._review_later(args, self.generation))

    async def _review_later(self, args, generation) -> None:
        await asyncio.sleep(0.15)
        if generation != self.generation:
            return
        checked = await run.io_bound(self._check_held, *args)
        if checked is not None and generation == self.generation and self.dialog.value:
            with self.dialog.client:
                self.pending_lookup = False
                self._show_review(args[0], checked, args[2], args[4])
                if not self.problems and not self.blocked:
                    self._focus_button()

    def _check_held(self, job, labels, used, profile, dpi, state, assets) -> list[_Checked]:
        """Draw and check each held label with its own values, numbers and slots."""
        slots = [n for page in used for n in page]
        found, done = [], 0
        for step, held in labels:
            values = {**held.values, **job.counter_values(step.position)}
            scene = build_scene(job.document, values, self.fonts, dpi, assets)
            one = planner.plan_snapshot(
                job.document,
                _fixed(job, held.values),
                Choices([step.record], first=job.numbers_at(step.position)),
                self.fonts,
                self.fits,
                state,
            )
            mine = slots[done : done + step.copies]
            done += step.copies
            checked = sorted(set(mine)) if imposed(job.document.media) else None
            problems = one.problems(one.snapshot.values, scene, profile, dpi, checked)
            found.append(_Checked(step, held, scene, problems, bool(one.failures)))
        return found

    def _show_review(self, job, checked, used, dpi) -> None:
        media = job.document.media
        failed = [c.step.index + 1 for c in checked if c.failed]
        if failed:
            self.blocked = self.blocked or (
                f"Label {failed[0]} has a barcode that cannot be encoded."
            )
        where: dict[str, tuple[Problem, list[int]]] = {}
        for c in checked:
            for problem in c.problems:
                where.setdefault(problem.message, (problem, []))[1].append(c.step.index + 1)
        for message, (problem, numbers) in where.items():
            if len(set(numbers)) < len(checked):
                message = f"{_label_numbers(sorted(set(numbers)))}: {message}"
            self.problems.append(Problem(message, problem.element_id))
        if job.skipped:
            self.problems.append(Problem("Skipped " + record_list(job.skipped) + "."))
        if self.state_problem is not None:
            kind, message = self.state_problem
            if kind in SOFT_PROBLEMS:
                self.problems.insert(0, Problem(message))
            else:
                self.blocked = self.blocked or message
        # A problem of the printer is not a problem of each label: the list shows it once.
        general = {
            message
            for message, (problem, numbers) in where.items()
            if problem.element_id is None and len(set(numbers)) == len(checked) > 1
        }
        self._review_rows(checked, general)

        scenes = [c.scene for c in checked for _ in range(c.step.copies)]
        views = len(used) if imposed(media) else len(checked)
        self.position = max(0, min(self.position, views - 1))
        what = "Sheet" if media.kind == "sheet" else "Row" if imposed(media) else "Label"
        self.nav.set_visibility(views > 1)
        self.back.set_enabled(self.position > 0)
        self.forward.set_enabled(self.position + 1 < views)
        self.which.text = f"{what} {self.position + 1} of {views}"
        if not imposed(media):
            self._preview_label(checked[self.position].scene, dpi)
        elif used[0]:
            before = sum(len(page) for page in used[: self.position])
            page = used[self.position]
            self._preview_page(job, page, dpi, scenes[before : before + len(page)])
        self._caption(dpi)
        self.summary.text = count_text(len(scenes), len(used), media)
        if self.large:
            self.summary.text += " · Confirmation required"
        self._show_problems()

    def _review_rows(self, checked, general) -> None:
        def row(c):
            fields = [
                f"{f.caption}: {c.held.state.value(f.id) or '(empty)'}"
                + (" (remembered)" if c.held.state.remembered_note(f.id) else "")
                for f in self.state.form.label_fields
            ]
            warned = any(p.message not in general for p in c.problems)
            result = "Problem" if c.failed else "Warning" if warned else "OK"
            index = c.step.index
            button = (
                ui.button(on_click=lambda: self._go(index))
                .props("flat dense no-caps align=left")
                .classes("ol-form-row")
                .mark(f"held-{index + 1}")
            )
            button.props["aria-label"] = f"Change label {index + 1}"
            with button, ui.column().classes("w-full gap-0 text-left"):
                ui.label(f"{index + 1} · {_step_place(c.step)} · {result}").classes(
                    "font-medium"
                ).mark(f"held-{index + 1}-title")
                ui.label(" · ".join(fields)).classes("ol-note break-all").mark(
                    f"held-{index + 1}-values"
                )

        def show(page):
            rows.clear()
            with rows:
                for c in checked[(page - 1) * REVIEW_ROWS : page * REVIEW_ROWS]:
                    row(c)

        self.review_box.clear()
        with self.review_box:
            if len(checked) > REVIEW_ROWS:
                count = (len(checked) + REVIEW_ROWS - 1) // REVIEW_ROWS
                ui.pagination(1, count, on_change=lambda e: show(e.value)).props(
                    "dense max-pages=5"
                )
            rows = ui.column().classes("w-full gap-0")
            show(1)

    def _held_scenes(self, job, labels, dpi, assets) -> list[Scene]:
        """The scenes of the held labels, with the reserved numbers and one print time."""
        job.moment = job.moment or datetime.now()
        scenes = []
        for step, held in labels:
            values = {**held.values, **job.counter_values(step.position, job.moment)}
            scene = build_scene(job.document, values, self.fonts, dpi, assets)
            scenes += [scene] * step.copies
        return scenes

    def _preview_page(self, job: Job, first: list[int], dpi: int, shown=None) -> None:
        """The first page of an imposed job: its labels, the empty slots and the margins.
        `shown`: these scenes instead of the job's first labels."""
        media = job.document.media
        width, height = page_size(media)
        profile = self.profile or Profile(PrinterIdentity("", "", "", ""), "")
        plan = [] if shown else job.plan(limit=len(first))
        scenes = shown or [self._scene(r, dpi, job.counter_values(p)) for r, p in plan]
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
            if self.blocked and (self.blocked != self.cue.text or self.page.value != "job"):
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.icon("block", color="negative", size="xs")
                    ui.label(self.blocked).classes("text-sm").mark("print-blocked")
            for problem in self.problems:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.icon("warning", color="warning", size="xs")
                    ui.label(problem.message).classes("text-sm").mark("print-problem")
        self.calibrate.set_visibility(not self.operator)
        self.calibrate.set_enabled(
            not self.started and self.queue is not None and not self.backend.unavailable
        )
        self.send.text = "Print anyway" if self.problems else "Print"
        self.send.set_icon("print")
        if self.steps and self.steps.together:
            if self.steps.current():  # warnings are approved in the review
                self.send.text = "Review" if self.steps.last else "Next label"
                self.send.set_icon("arrow_forward")
        elif self.steps and not self.problems:
            self.send.text = "Print label"
        if self.level == "job" and self.state.form.label_fields:
            self.send.text = "Next · Label 1"
        if self.page.value == "history" or (
            self.page.value != "job" and not self.state.form.empty()
        ):
            self.send.text = "Return to job" if self.page.value == "history" else "Review job"
            self.send.set_enabled(not self.busy)
            self.test.disable()
            return
        self.test.set_enabled(self._can_test() and not self.busy)
        if self.pending_lookup:
            self.send.text = "Waiting for data…"
            self.send.disable()
            return
        self.send.set_enabled(self.blocked is None and not self.busy)
        if (
            self.level == "job"
            and self.state.form.label_fields
            and self.state.complete("job")
            and not self.invalid
            and self.job
            and self.job.choices.records
        ):
            self.send.set_enabled(not self.busy)

    def _can_test(self) -> bool:
        """A test print needs a printer, and a current record that is not skipped."""
        if self.backend.unavailable or self.queue is None or self.profile is None:
            return False
        if self.level == "job" and self.state.form.label_fields:
            return False
        if not self.job or self.state.blocking(self.level) or self.invalid:
            return False
        if self.blocked:
            return False
        if self.steps:
            return bool(self.proof)
        current = self._current()
        if current not in self.job.choices.records:
            return not planner.barcode_failures(
                self.document(), self.job.snapshot.values, [current]
            )
        return current not in self.skipped

    # ------------------------------------------------------------ printing

    async def print(self) -> None:
        if self.busy or not self.dialog.value:
            return
        if self.page.value == "history" or (
            self.page.value != "job" and not self.state.form.empty()
        ):
            self.page.value = "job"
            return
        if self.pending_lookup:
            return
        if self.level == "job" and self.state.form.label_fields:
            self._begin()
            return
        reviewing = self._reviewing()
        if self.steps and self.steps.together and not reviewing:
            self._next()
            return
        if self.blocked or self.queue is None or self.profile is None or not self.job:
            return
        if self.large and (reviewing or not self.started):
            generation = self.generation
            with ui.dialog() as confirm, ui.card():
                ui.label(f"Send {self.total_labels:,} labels to {self.queue}?")
                ui.button("Cancel", on_click=lambda: confirm.submit(False)).props("autofocus").mark(
                    "cancel-large"
                )
                ui.button("Continue", on_click=lambda: confirm.submit(True)).mark("confirm-large")
            approved = await confirm
            confirm.delete()
            if not approved or self.generation != generation or self.busy or not self.dialog.value:
                return
        job = self.job
        skipped = f" Skipped {record_list(job.skipped)}." if job.skipped else ""
        state = self.label_state()  # the dialog can change while the printer works (#189)
        counters = used_counters(job.document)
        held = self.steps.labels() if reviewing else None
        if self.steps and not reviewing:
            proof = self.proof
            if (
                not proof
                or proof.revision != self.state.revision
                or proof.step != self.steps.current()
            ):
                self.refresh()
                return
            # The first label of a record uses the next numbers; they are those the proof
            # shows unless another computer printed meanwhile.
            shown = {
                v.id: job.choices.first[v.id] + proof.step.position * v.counter.step
                for v in counters
            }
            counts = dict.fromkeys(shown, 1) if proof.step.copy == 1 else {}
            first = {k: n for k, n in shown.items() if k in self.chosen}
            step = proof.step
            series = SeriesStep(
                self.steps.series_id,
                step.index + 1,
                step.total,
                step.record + 1,
                step.copy,
                self.queue,
            )
            reserved = await self._reserve(state, counts, first, series)
            if reserved is None:
                return
            job_id, made = reserved
            if any(r.first != shown[r.variable] for r in made):
                await self._record(state, job_id, False, "The numbers were printed meanwhile.")
                ui.notify(
                    "Nothing was printed: another computer printed numbers of this label. "
                    "Stop and start the job again.",
                    type="negative",
                    multi_line=True,
                )
                return
            scenes = [proof.scene] * step.copies
        else:
            counts = {k: n for k, n in job.counter_counts().items() if n > 0}
            first = {k: n for k, n in job.choices.first.items() if k in self.chosen}
            reserved = await self._reserve(state, counts, first)
            if reserved is None:
                return
            job_id, made = reserved
            job = job.with_first({r.variable: r.first for r in made})
            scenes = None
        await self._send(scenes, job, self.title(), skipped, state, job_id, held=held)

    def _history(self):
        state = self.label_state()
        jobs = state.jobs()
        self.history_box.clear()
        with self.history_box:
            if not jobs:
                problem = state.problem()
                if state.file is None:
                    ui.label("Save the label to keep a print history.")
                else:
                    ui.label(problem[1] if problem else "No saved jobs for this label.")
                return
            groups = history_groups(jobs)
            sources = {job.job_id: job for job in jobs}
            ready = (
                self.queue is not None and self.profile is not None and not self.backend.unavailable
            )
            with ui.row().classes("w-full items-center"):
                ui.label(
                    f"Reprint to {self.queue}"
                    if ready
                    else "Choose a printer on the Job tab to reprint."
                ).classes("flex-1 font-medium")

            def show_group(group):
                def show_entry(entry):
                    self._history_row(entry, sources[entry.job_id], ready)

                if group[0].series:
                    with (
                        ui.expansion(series_title(group), icon="layers")
                        .classes("w-full")
                        .props("dense")
                        .mark("history-series")
                    ):
                        self._history_pages(group, show_entry)
                    ui.separator()
                else:
                    show_entry(group[0])

            self._history_pages(groups, show_group)

    @staticmethod
    def _history_pages(items, render):
        def display(page):
            rows.clear()
            with rows:
                for item in items[(page - 1) * 8 : page * 8]:
                    render(item)

        if len(items) > 8:
            ui.pagination(1, (len(items) + 7) // 8, on_change=lambda e: display(e.value)).props(
                "dense max-pages=5"
            )
        rows = ui.column().classes("w-full gap-0")
        display(1)

    def _history_row(self, entry, source, ready):
        with ui.row().classes("w-full items-center py-1"):
            with ui.column().classes("flex-1 min-w-0 gap-0"):
                ui.label(
                    " · ".join(
                        filter(
                            None,
                            (
                                f"Label {entry.series.number}"
                                + _copy_text(entry.series, entry.label_count)
                                if entry.series
                                else "",
                                entry.time.replace("T", " "),
                                entry.printer,
                                _label_count(entry.label_count) if entry.label_count else "",
                                "Reprint" if entry.reprint_of else "",
                            ),
                        )
                    )
                ).classes("font-medium")
                info = [entry.user, entry.computer]
                if entry.records:
                    info.append(record_list([n - 1 for n in entry.records]))
                numbers = _numbers(entry, source)
                if numbers:
                    info.append("Numbers " + numbers)
                ui.label(" · ".join(filter(None, info))).classes("text-xs break-all")
                if entry.error:
                    ui.label(entry.error).classes("text-negative text-xs")
            ui.label(entry.outcome_text).classes(
                "text-positive" if entry.can_reprint else "font-medium"
            )
            if entry.can_reprint:
                ui.button(
                    "Reprint…",
                    on_click=partial(self._confirm_reprint, source, numbers),
                ).props("outline dense no-caps").mark("history-reprint").set_enabled(ready)
            elif entry.outcome == "submitted":
                ui.label("No stored labels").classes("text-xs")
        ui.separator()

    async def _confirm_reprint(self, source, numbers):
        if self.busy or self.page.value != "history":
            return
        generation = self.generation
        queue = self.queue
        with self._working():  # it can read the files of images
            again = await run.io_bound(reprint, self.document(), source, self.assets().copy())
        if generation != self.generation or not self.dialog.value:
            return
        details = source.details or {}
        with ui.dialog() as confirm:
            frame = Frame("Confirm reprint", 460, "reprint-dialog")
            with frame.body:
                ui.label(f"Send {_label_count(len(again.labels))} to {queue}?").classes(
                    "font-medium"
                )
                ui.label(
                    f"Original job · {details.get('time', '').replace('T', ' ')}"
                    f" · {details.get('printer', '')}"
                )
                if step := SeriesStep.read(source.reserve):
                    ui.label(
                        f"Label {step.number} of {step.total} · Record {step.record}"
                        + _copy_text(step, len(again.labels))
                    )
                if again.warning:
                    ui.label(again.warning).classes("text-negative font-medium")
                ui.label(
                    "The current design will use the saved values. No new numbers will be assigned."
                )
                if numbers:
                    ui.label(f"Reuse numbers {numbers}").classes("break-all")
            with frame.actions:
                ui.button("Cancel", on_click=lambda: confirm.submit(False)).props(
                    "flat autofocus"
                ).mark("cancel-reprint")
                ui.button("Reprint", icon="print", on_click=lambda: confirm.submit(True)).mark(
                    "confirm-reprint"
                )
        approved = await confirm
        confirm.delete()
        if (
            approved
            and generation == self.generation
            and queue == self.queue
            and self.dialog.value
            and self.page.value == "history"
        ):
            await self.reprint(source.job_id)
            if self.dialog.value and self.page.value == "history":
                self._page()

    async def reprint(self, job_id: str) -> None:
        """Send a job of the label's history again: the same values and serial numbers,
        no new numbers (ADR-0036). The current design draws it; the History view shows
        `Reprint.warning` first when the design changed. Needs a chosen printer."""
        if self.busy or self.queue is None or self.profile is None:
            return
        state = self.label_state()
        source = next((j for j in state.jobs() if j.job_id == job_id), None)
        if source is None:
            ui.notify("This job is not in the label's history.", type="negative")
            return
        document = self.document()
        try:
            again = reprint(document, source)
            with self._working():
                new_id = await run.io_bound(state.reserve_reprint, job_id)
        except (ReprintError, StateError) as error:
            ui.notify(f"Nothing was printed. {error}", type="negative", multi_line=True)
            return
        title = f"{self.title()} (reprint)"
        await self._send(None, again.job(document), title, "", state, new_id, again=again)

    async def _reserve(
        self,
        state: LabelState,
        counts: Mapping[str, int],
        first: Mapping[str, int],
        series: SeriesStep | None = None,
    ) -> tuple[str | None, list[Reservation]] | None:
        """Reserve the numbers of a job before it is sent (ADR-0036). Every job of a saved
        label is written, also without counters. None: nothing may print."""
        if not counts and state.file is None:
            return None, []
        try:
            with self._working():
                return await run.io_bound(state.reserve, counts, first, series)
        except StateError as error:
            ui.notify(f"Nothing was printed. {error}", type="negative", multi_line=True)
            return None

    async def _record(
        self,
        state: LabelState,
        job_id: str | None,
        submitted: bool | None,
        error: str = "",
        details: Mapping[str, Any] | None = None,
        test_printer: str | None = None,
    ) -> None:
        """Write the result of a job to the state file. A problem here does not undo the
        job: the numbers are reserved already."""
        try:
            if test_printer is not None:
                await run.io_bound(state.test, test_printer)
            else:
                await run.io_bound(state.finish, job_id, submitted, error, details)
        except StateError as error_:
            ui.notify(f"The print history cannot be written: {error_}", type="warning")
        self.counters_changed(state)

    def _start_new_history(self) -> None:
        """The state file belongs to another label: keep it as ….old and start again."""
        state = self.label_state()
        try:
            old = state.start_new_history()
        except OSError as error:
            ui.notify(f"The print history cannot be moved: {error.strerror}.", type="negative")
            return
        ui.notify(f"The old print history is now {old.name}.", type="info")
        self.counters_changed(state)
        self.refresh()

    def _accepted(self, saved_state, held=()):
        try:
            if self.key:
                self.memory.save(self.key, self.state.form, *(held or [saved_state]))
        except OSError as error:
            ui.notify(f"Could not remember inputs: {error}", type="warning")
        if self.steps and self.steps.current():
            self.state.keep_sent(saved_state)
            self.started = True
            self._inputs()
            self.refresh()
            self._focus()
            return
        if self.operator and self.dialog.value:
            self.started = False
            self.steps = None
            self.first, self.chosen = {}, set()
            self._counter_ids = ()
            self._new_form()
            self.page.value = "job"
            self.refresh()
            self._focus()
        else:
            self.dialog.close()

    async def test_print(self) -> None:
        """One label of the current record, without a mark (ADR-0025). It does not count
        as a print of the job: when counters exist, it consumes no values (#21)."""
        if not self._can_test() or self.busy:
            return
        assert self.queue is not None
        dpi = self.backend.resolution(self.queue)
        job = self.job
        scene = (
            self.proof.scene
            if self.proof
            else self._scene(self._current(), dpi, job.counter_values(0))
        )
        state = self.label_state()
        await self._send([scene], job, f"{self.title()} (test)", "", state, test=True)

    @contextmanager
    def _working(self):
        self.busy = True
        self.dialog.props("persistent")
        self.frame.card.props("inert")
        try:
            yield
        finally:
            if not self._holding():
                self.dialog.props(remove="persistent")
            self.frame.card.props(remove="inert")
            self.busy = False

    async def _send(
        self,
        scenes: list[Scene] | None,
        job: Job,
        title: str,
        note: str,
        state: LabelState,
        job_id: str | None = None,
        test: bool = False,
        again: Reprint | None = None,
        held: list[tuple[LabelStep, HeldLabel]] | None = None,
    ) -> None:
        """Submit the job, then write the print system's answer to the state file. The
        reserved numbers stay used also when the job fails (ADR-0036). A test print
        uses no numbers. `again` is a reprint: its labels are stored as they were. `held`
        are labels with their own inputs that print together (ADR-0049)."""
        assert self.queue is not None and self.profile is not None
        queue, profile, media = self.queue, self.profile, job.document.media
        document = self.document()  # another label can be open when the job ends (#189)
        saved_state = deepcopy(self.state)
        stepping = bool(self.steps) and held is None and not test and again is None
        step = self.proof.step if stepping and self.proof else None
        self.send.set_enabled(False)
        self.test.set_enabled(False)
        try:
            with self._working():
                if scenes is None:
                    dpi = self.backend.resolution(queue)
                    if again is not None:
                        scenes = await run.io_bound(again.scenes, self.scene_for, dpi)
                    elif held is not None:
                        assets = self.assets().copy()
                        scenes = await run.io_bound(self._held_scenes, job, held, dpi, assets)
                    else:
                        assets = self.assets().copy()
                        fonts = self.fonts

                        def draw(record, resolution, counters):
                            values = {**job.snapshot.values(record), **counters}
                            return build_scene(job.document, values, fonts, resolution, assets)

                        scenes = await run.io_bound(job.scenes, draw, dpi)
                send = partial(
                    planner.submit, self.backend, queue, scenes, job, self.fonts, title, profile
                )
                if stepping:
                    result = await run.io_bound(self.steps.send, self.proof, lambda proof: send())
                else:
                    result = await run.io_bound(send)
        except (PrintError, ComposeError, StaleProof) as error:
            ui.notify(str(error), type="negative", multi_line=True)
            failed = str(error)
            answered = not isinstance(error, NoAnswer)
        except Exception as error:  # the history keeps the job as unknown (#407)
            ui.notify(
                f"Something went wrong: {error}. Check the printer before you print again.",
                type="negative",
                multi_line=True,
            )
            raise
        else:
            failed = None
        finally:
            self.send.set_enabled(self.blocked is None and not self.pending_lookup)
            self.test.set_enabled(self._can_test())
        if failed is not None:  # after the dialog works again: the write can be slow
            if not test:
                await self._record(state, job_id, False if answered else None, failed)
            if held is not None:  # the labels are still held; their next numbers changed
                self.refresh()
            return
        if test:
            await self._record(state, None, True, test_printer=queue)
        else:
            if again is not None:
                labels = (again.source.details or {}).get("labels", [])
            elif step:
                labels = label_entries(
                    job, saved_state.values(), [(step.record, step.position)] * step.copies
                )
            elif held is not None:
                labels = []
                for each, label in held:
                    fixed = replace(job, snapshot=_fixed(job, label.values))
                    labels += label_entries(
                        fixed, plan=[(each.record, each.position)] * each.copies
                    )
            else:
                labels = label_entries(job)
            details = job_details(document, job, queue, profile, result.job_id, labels)
            if step:
                details["copies"] = step.copies
            await self._record(state, job_id, True, details=details if job_id else None)
            if not self.steps and again is None:
                self.first, self.chosen = {}, set()
        try:  # a preference: it must not stop the counters or the report (#188)
            changed = self.settings.last_printer.get(media_key(media)) != queue
            self.settings.remember(media_key(media), queue)
        except OSError as error:
            ui.notify(f"The printer choice cannot be saved: {error}", type="warning")
        else:
            if changed:  # the editor now shows this printer's area and barcode dots (#275)
                self.profile_changed()
        count = (
            "a test label"
            if test
            else count_text(result.labels or len(scenes), result.pages, media)
        )
        ui.notify(f"Sent {count} to {queue} (job {result.job_id}).{note}", type="positive")
        if again is not None:
            self.refresh()
            return
        if not test:
            self._accepted(saved_state, [label.state for _, label in held or ()])
        elif not self.operator and not self.steps:
            self.dialog.close()


@dataclass(frozen=True)
class _Checked:
    """A held label as the review shows it."""

    step: LabelStep
    held: HeldLabel
    scene: Scene
    problems: list[Problem]
    failed: bool  # a barcode cannot be encoded


def _fixed(job: Job, values: Mapping[str, Value]) -> Snapshot:
    """A snapshot that gives a held label its stored values."""
    count, driving = job.snapshot.count, job.snapshot.driving
    images = job.snapshot.images
    return Snapshot(job.document, count, lambda _record: values, driving=driving, images=images)


def _step_slots(used, steps, step) -> list[list[int]]:
    """The slots of one step's labels, for each sheet that they are on."""
    before = sum(s.copies for s in steps[: step.index])
    found = []
    for page in used:
        mine = page[max(before, 0) : max(before + step.copies, 0)]
        if mine:
            found.append(mine)
        before -= len(page)
    return found


def _label_numbers(numbers):
    shown = ", ".join(map(str, numbers[:5])) + (", …" if len(numbers) > 5 else "")
    return f"Label {shown}" if len(numbers) == 1 else f"Labels {shown}"


def _step_title(step):
    return f"Label {step.index + 1} of {step.total} · {_step_place(step)}"


def _step_place(step):
    parts = [f"Record {step.record + 1}"]
    if step.quantity > 1:
        parts.append(f"{step.copy} of {step.quantity} for this record")
    if step.copies > 1:
        parts.append(f"{step.copies} copies")
    return " · ".join(parts)


def _copy_text(series, labels):
    """Which label of its record a job of a series printed. Not for identical copies."""
    return "" if labels > 1 else f" · Copy {series.copy}"


def _label_count(count):
    return f"{count:,} label" if count == 1 else f"{count:,} labels"


def _numbers(entry, source):
    if entry.numbers:
        return ", ".join(
            str(r.first) if r.first == r.last else f"{r.first} to {r.last}" for r in entry.numbers
        )
    labels = (source.details or {}).get("labels", [])
    if not labels:
        return ""
    first = labels[0].get("serials", {})
    last = labels[-1].get("serials", {})
    return ", ".join(
        f"{v} to {last[k]}" if k in last and last[k] != v else str(v) for k, v in first.items()
    )
