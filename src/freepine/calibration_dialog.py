"""The Calibrate dialog: print the calibration label, enter its readings, and save the
computed values as the user's layer of the printer profile (ADR-0021)."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import run, ui

from freepine.dialogs import Frame
from freepine.document.model import Media
from freepine.printing.calibration import (
    CalibrationLabel,
    Readings,
    calibration_label,
    calibration_media,
    compute,
    disagreements,
)
from freepine.printing.compose import ComposeError, imposed
from freepine.printing.cups import PrintError
from freepine.printing.profiles import (
    FIELDS,
    Profile,
    ProfileError,
    ProfileStore,
    ProfileValues,
    media_key,
)
from freepine.render.scene import build_scene
from freepine.text.fonts import FontLibrary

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


def _guide() -> str:
    """Illustrate a top scale at 24 px/mm with the first five blocks clipped."""
    blocks = []
    for i in range(10):
        y = 30 + i * 6
        top = max(56, y)
        x = 24 + i * 22
        color = "var(--ol-accent)" if i == 5 else "var(--ol-muted)"
        blocks.append(
            f'<rect x="{x}" y="{top}" width="15" height="{y + 29 - top}" fill="{color}"/>'
        )
        if i % 4 == 0:
            blocks.append(f'<text x="{x + 7}" y="130" text-anchor="middle">{i // 4}</text>')
    return f"""<svg id="guide" viewBox="0 0 310 169" role="img"
 aria-label="Five clipped blocks. The first whole block is at 1.25 mm with a 1.50 mm gap.">
 <g font-family="system-ui" font-size="12" fill="var(--ol-ink)">
 <text x="12" y="16">Tape edge</text>
 <path d="M10 24H300V144H10Z" fill="white" stroke="var(--ol-line)"/>
 {"".join(blocks)}
 <path d="M14 56H129" stroke="#ab5b12" stroke-width="1.5" stroke-dasharray="4 2"/>
 <text x="24" y="47" fill="#914a0a">Clipped</text>
 <path d="M142 60V24m-4 4 4-4 4 4m-8 28 4 4 4-4" stroke="var(--ol-accent)"
       fill="none" stroke-width="1.5"/>
 <text x="151" y="42" fill="var(--ol-accent)">Gap 1.50 mm</text>
 <path d="M142 92v12H119" fill="none" stroke="var(--ol-accent)"/>
 <text x="18" y="108" fill="var(--ol-accent)">First whole block</text>
 <text x="12" y="161">Scale steps · 0.25 mm</text></g></svg>"""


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

        with ui.dialog() as self.dialog:
            frame = Frame("Calibrate", 790, "calibrate", self.dialog.close)
            self.heading = frame.heading.mark("cal-heading")
            self.body = frame.body
            self.actions = frame.actions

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
        title = f"Freepine calibration: {self.queue}, {media_key(self.media)}"
        self.label = (
            None if imposed(self.media) else calibration_label(self.media, self.profile, title)
        )
        self._build()

    def _build(self) -> None:
        assert self.profile is not None and self.media is not None
        self.body.clear()
        self.actions.clear()
        self.starts, self.gaps = {}, {}
        with self.body:
            if self.label is None:
                ui.label(
                    "Calibration for sheets and for rolls with labels side by side is not "
                    "ready yet."
                ).mark("cal-not-ready")
                return
            with ui.element("div").classes("ol-split"):
                with ui.column():
                    ui.label("How to read the top scale").classes("font-medium")
                    ui.html(_guide(), sanitize=False).classes("w-full max-w-[310px]").mark(
                        "cal-guide"
                    )
                    ui.label(
                        "Find the first whole block. One step past 1 gives a 1.25 mm scale reading."
                    )
                    ui.label(
                        "Measure from the tape edge to that block with a ruler or calipers. "
                        " The example gap is 1.50 mm."
                    )
                with ui.column():
                    ui.button("Print calibration label", icon="print", on_click=self.print).props(
                        "outline"
                    ).mark("cal-print")
                    ui.label(
                        "Hold the label as shown in the editor. Enter your own readings in mm."
                    )
                    sides = TAPE_SIDES if self.media.kind == "tape" else LABEL_SIDES
                    with ui.grid(columns="1fr 1fr 1fr").classes(
                        "w-full items-center gap-x-4 gap-y-1"
                    ):
                        ui.label("")
                        ui.label("Scale reading").classes("text-xs text-grey-7")
                        ui.label("Measured gap").classes("text-xs text-grey-7")
                        for side in ("top", "bottom", "left", "right"):
                            ui.label(sides[side]).classes("text-sm")
                            self.starts[side] = self._number(
                                f"cal-start-{side}", f"{sides[side]} scale reading", 0.25
                            )
                            self.gaps[side] = self._number(
                                f"cal-gap-{side}", f"{sides[side]} gap", 0.05
                            )
            with (
                ui.expansion("Current values").classes("w-full").props("dense"),
                ui.grid(columns=4).classes("w-full gap-x-4 gap-y-0 text-sm").mark("cal-current"),
            ):
                for name in FIELDS:
                    ui.label(FIELD_NAMES[name])
                    value = getattr(self.profile, name)
                    ui.label(f"{value:.2f} mm").mark(f"cal-value-{name}")
                    ui.label(SOURCE_NAMES[self.profile.sources[name]]).classes("text-grey-7")
                    ui.element("div")
            ui.separator()
            self.preview = ui.label().classes("text-sm").mark("cal-result")
            self.notes = ui.label().classes("text-sm text-orange-9").mark("cal-notes")
        with self.actions:
            ui.button("Reset to built-in values", on_click=self.reset).props("flat").mark(
                "cal-reset"
            ).set_visibility("user" in self.profile.sources.values())
            ui.space()
            ui.button("Cancel", on_click=self.dialog.close).props("flat")
            self.save_button = ui.button("Save", on_click=self.save).mark("cal-save")
        self._compute()

    def _number(self, marker: str, caption: str, step: float) -> ui.number:
        widget = (
            ui.number(step=step, min=0, format="%.2f")
            .props(f'dense outlined aria-label="{caption} in mm"')
            .mark(marker)
        )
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
            "Freepine calibration",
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
