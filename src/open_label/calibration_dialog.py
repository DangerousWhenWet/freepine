"""The Calibrate dialog: print the calibration label, enter its readings, and save the
computed values as the user's layer of the printer profile (ADR-0021)."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import run, ui

from open_label.document.model import Media
from open_label.printing.calibration import (
    CalibrationLabel,
    Readings,
    calibration_label,
    calibration_media,
    compute,
    disagreements,
)
from open_label.printing.compose import ComposeError, imposed
from open_label.printing.cups import PrintError
from open_label.printing.profiles import (
    FIELDS,
    Profile,
    ProfileError,
    ProfileStore,
    ProfileValues,
    media_key,
)
from open_label.render.scene import build_scene
from open_label.text.fonts import FontLibrary

FIELD_NAMES = {
    "margin_left": "Left margin",
    "margin_top": "Top margin",
    "margin_right": "Right margin",
    "margin_bottom": "Bottom margin",
    "offset_x": "Offset x",
    "offset_y": "Offset y",
}
SOURCE_NAMES = {"none": "not known", "driver": "driver", "built-in": "built-in", "user": "yours"}
TAPE_SIDES = {"top": "Top edge", "bottom": "Bottom edge", "left": "Left end", "right": "Right end"}
LABEL_SIDES = {"top": "Top", "bottom": "Bottom", "left": "Left", "right": "Right"}


class CalibrationDialog:
    """Opened from the Print dialog for its printer and the document's media.
    `changed` is called after the user's values are saved or reset."""

    def __init__(self, backend: Any, fonts: FontLibrary, changed: Callable[[], None]) -> None:
        self.backend = backend
        self.fonts = fonts
        self.changed = changed
        self.queue: str | None = None
        self.media: Media | None = None
        self.profile: Profile | None = None
        self.label: CalibrationLabel | None = None
        self.result: ProfileValues | None = None
        self.starts: dict[str, ui.number] = {}
        self.gaps: dict[str, ui.number] = {}

        with ui.dialog() as self.dialog, ui.card().classes("min-w-[600px]").mark("calibrate"):
            with ui.row().classes("w-full items-center"):
                self.heading = ui.label().classes("text-lg font-medium").mark("cal-heading")
                ui.space()
                ui.button(icon="close", on_click=self.dialog.close).props("flat round dense")
            self.body = ui.column().classes("w-full gap-2")

    def open(self, queue: str, media: Media) -> None:
        self.queue, self.media = queue, media
        self.heading.text = f"Calibrate {queue}, {media_key(media)}"
        self._load()
        self.dialog.open()

    def _store(self) -> ProfileStore | None:
        try:
            return ProfileStore()
        except ProfileError as error:
            ui.notify(str(error), type="negative")
            return None

    def _load(self) -> None:
        assert self.queue is not None and self.media is not None
        self.profile = self.backend.profile(self.queue, self.media, self._store())
        title = f"OpenLabel calibration: {self.queue}, {media_key(self.media)}"
        self.label = (
            None if imposed(self.media) else calibration_label(self.media, self.profile, title)
        )
        self._build()

    def _build(self) -> None:
        assert self.profile is not None and self.media is not None
        self.body.clear()
        self.starts, self.gaps = {}, {}
        with self.body:
            if self.label is None:
                ui.label(
                    "Calibration for sheets and for rolls with labels side by side is not "
                    "ready yet."
                ).mark("cal-not-ready")
                return
            ui.label("Current values").classes("text-sm font-medium")
            with ui.grid(columns=4).classes("w-full gap-x-4 gap-y-0 text-sm").mark("cal-current"):
                for name in FIELDS:
                    ui.label(FIELD_NAMES[name])
                    value = getattr(self.profile, name)
                    ui.label(f"{value:.2f} mm").mark(f"cal-value-{name}")
                    ui.label(SOURCE_NAMES[self.profile.sources[name]]).classes("text-grey-7")
                    ui.element("div")
            ui.separator()
            ui.label(
                "1. Print the calibration label. It is printed with the current values."
            ).classes("text-sm")
            ui.button("Print calibration label", icon="print", on_click=self.print).props(
                "outline"
            ).mark("cal-print")
            ui.label(
                "2. Hold the label as it shows in the editor. On each scale, find the first "
                "block that is not cut: the cut blocks line up along the cut. Read its number "
                "(the numbered blocks are 1 mm apart, the others 0.25 mm). Then measure the "
                "gap from the edge of the label to that block, with a ruler or calipers."
            ).classes("text-sm")
            sides = TAPE_SIDES if self.media.kind == "tape" else LABEL_SIDES
            with ui.grid(columns=3).classes("w-full items-center gap-x-4 gap-y-1"):
                ui.label("")
                ui.label("Scale reading").classes("text-xs text-grey-7")
                ui.label("Gap to that block").classes("text-xs text-grey-7")
                for side in ("top", "bottom", "left", "right"):
                    ui.label(sides[side]).classes("text-sm")
                    self.starts[side] = self._number(f"cal-start-{side}")
                    self.gaps[side] = self._number(f"cal-gap-{side}")
            ui.separator()
            self.preview = ui.label().classes("text-sm").mark("cal-result")
            self.notes = ui.label().classes("text-sm text-orange-9").mark("cal-notes")
            with ui.row().classes("w-full items-center"):
                ui.button("Reset to built-in values", on_click=self.reset).props("flat").mark(
                    "cal-reset"
                ).set_visibility("user" in self.profile.sources.values())
                ui.space()
                ui.button("Cancel", on_click=self.dialog.close).props("flat")
                self.save_button = ui.button("Save", on_click=self.save).mark("cal-save")
        self._compute()

    def _number(self, marker: str) -> ui.number:
        widget = ui.number(step=0.05, min=0, format="%.2f").props('dense suffix="mm"').mark(marker)
        widget.on_value_change(self._compute)
        return widget

    def readings(self) -> Readings:
        def value(widget: ui.number) -> float | None:
            return None if widget.value in (None, "") else float(widget.value)

        return Readings(
            start={side: value(w) for side, w in self.starts.items()},
            gap={side: value(w) for side, w in self.gaps.items()},
        )

    def _compute(self, _event: object = None) -> None:
        assert self.profile is not None and self.label is not None
        readings = self.readings()
        given = any(v is not None for v in (*readings.start.values(), *readings.gap.values()))
        self.result = compute(self.profile, readings) if given else None
        self.notes.text = " ".join(disagreements(readings))
        if self.result is None:
            self.preview.text = "Enter the readings to see the new values."
        else:
            r = self.result
            self.preview.text = (
                f"New values: margins {r.margin_left:.2f} / {r.margin_top:.2f} / "
                f"{r.margin_right:.2f} / {r.margin_bottom:.2f} mm (left / top / right / "
                f"bottom), offset {r.offset_x:.2f}, {r.offset_y:.2f} mm."
            )
        self.save_button.set_enabled(self.result is not None)

    async def print(self) -> None:
        assert self.label is not None and self.profile is not None and self.media is not None
        dpi = self.backend.resolution(self.queue)
        scene = build_scene(self.label.document, None, self.fonts, dpi)
        job = partial(
            self.backend.print,
            self.queue,
            [scene],
            calibration_media(self.media),
            self.fonts,
            "OpenLabel calibration",
            self.profile,
        )
        try:
            result = await run.io_bound(job)
        except (PrintError, ComposeError) as error:
            ui.notify(str(error), type="negative", multi_line=True)
            return
        ui.notify(f"Sent the calibration label to {self.queue} (job {result.job_id}).")

    def save(self) -> None:
        store = self._store()
        if store is None or self.result is None:
            return
        try:
            store.set(self.queue, media_key(self.media), self.result)
        except (OSError, ProfileError) as error:
            ui.notify(f"The values cannot be saved: {error}", type="negative")
            return
        ui.notify(f"Saved the values for {self.queue}, {media_key(self.media)}.", type="positive")
        self.dialog.close()
        self.changed()

    def reset(self) -> None:
        store = self._store()
        if store is None:
            return
        store.reset(self.queue, media_key(self.media))
        ui.notify("Your values are removed. The built-in or driver values apply again.")
        self._load()
        self.changed()
