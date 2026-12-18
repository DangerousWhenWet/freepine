"""The calibration label and the profile values computed from its readings (ADR-0021).

The label has a scale at each edge: a staircase of small blocks, block k starting
k x STEP mm from the edge. The printer cuts off what is outside its printable area, so
the cut blocks line up along the cut, and the first complete block shows, without
tools, where printing starts. The number at it is its distance from the edge in design
millimetres: the reading r.

A scale cannot show where the ink is relative to the media edge, because the printer
cannot print at the edge. So the user also measures, with a ruler or calipers, the gap
g from the media edge to that first complete block. The block is designed at r and
prints at g, so the ink is e = g - r further from that edge than designed.

On one axis e is taken as the mean of both sides. The new offset is the old one minus
e; the margins are the readings moved by e. When the two sides of an axis disagree,
the print is not just shifted (for example, the cutter cut a tape label longer), and
the mean is only a best guess: `disagreements` reports it.
"""

from __future__ import annotations

from dataclasses import dataclass

from open_label.document.model import (
    Fill,
    LabelDocument,
    LiteralRun,
    Media,
    ShapeElement,
    Stroke,
    TextElement,
    TextStyle,
    new_id,
)
from open_label.printing.profiles import Profile, ProfileValues

STEP = 0.25  # mm between the blocks of a scale
BLOCK_DEPTH = 1.2  # mm, a block's size across the scale
BLOCK_WIDTH = 1.0  # mm, a block's size along the scale
PITCH = 1.5  # mm from one block to the next along the edge
EDGE_RANGE = 6.0  # mm: the scales read up to this far from the edge, at most
TAPE_LENGTH = 100.0  # mm: the calibration label on tape
NUMBER_SIZE = 4.5  # pt
SIDES = ("left", "top", "right", "bottom")


@dataclass
class Readings:
    """What the user reads on the printed label, in mm. None: not read."""

    start: dict[str, float | None]  # scale reading per side: the first block not cut
    gap: dict[str, float | None]  # ruler: media edge to that block


@dataclass
class CalibrationLabel:
    document: LabelDocument


def calibration_media(media: Media) -> Media:
    """The media the calibration label is printed on: tape gets a fixed length."""
    if media.kind != "tape":
        return media
    values = {**media.model_dump(), "width": TAPE_LENGTH, "pitch_x": TAPE_LENGTH}
    return Media.model_validate({**values, "name": media.name, "library_id": None})


def _block(x: float, y: float, w: float, h: float) -> ShapeElement:
    return ShapeElement(
        id=new_id(),
        shape="rectangle",
        x=x,
        y=y,
        width=w,
        height=h,
        fill=Fill(kind="solid"),
        stroke=Stroke(width=0),
    )


def _text(text: str, x: float, y: float, w: float, h: float, size: float, align="center"):
    return TextElement(
        id=new_id(),
        x=x,
        y=y,
        width=w,
        height=h,
        style=TextStyle(size=size),
        align=align,
        vertical_align="middle",
        wrap=False,
        runs=[LiteralRun(text=text)],
    )


def _count(reach: float) -> int:
    return int(min(EDGE_RANGE, reach) / STEP + 1e-9) + 1


def calibration_label(media: Media, profile: Profile, title: str) -> CalibrationLabel:
    """The calibration label for this media. Scales are placed inside the area that the
    profile says prints, so that each one can be read."""
    media = calibration_media(media)
    width, height = media.width, media.height
    number_h = NUMBER_SIZE * 0.3528 + 0.3
    elements = []

    # Top and bottom scales: they read up to a quarter of the height.
    across = _count(height / 4)
    # The band that prints across the label. When it is not known, guess 20 % margins.
    guess = 0.2 * height
    top_margin = profile.margin_top if profile.known else guess
    bottom_margin = profile.margin_bottom if profile.known else guess
    band_top = min(top_margin + 0.5, height / 2 - 1.5)
    band_bottom = max(height - bottom_margin - 0.5, height / 2 + 1.5)
    # End scales: as many blocks as fit across the band, at most EDGE_RANGE.
    along = max(2, min(_count(width / 8), int((band_bottom - band_top) / PITCH)))
    end_depth = (along - 1) * STEP + BLOCK_DEPTH + 3.5
    x0 = end_depth + 1.0
    for k in range(across):
        x = x0 + k * PITCH
        d = k * STEP
        elements.append(_block(x, d, BLOCK_WIDTH, BLOCK_DEPTH))
        elements.append(_block(x, height - d - BLOCK_DEPTH, BLOCK_WIDTH, BLOCK_DEPTH))
        if k % 4 == 0:
            label = f"{d:g}"
            top_y = (across - 1) * STEP + BLOCK_DEPTH + 0.3
            elements.append(_text(label, x - 1.5, top_y, 4, number_h, NUMBER_SIZE))
            elements.append(
                _text(label, x - 1.5, height - top_y - number_h, 4, number_h, NUMBER_SIZE)
            )
    y0 = band_top + max(0.0, (band_bottom - band_top - along * PITCH) / 2)
    for k in range(along):
        y = y0 + k * PITCH
        d = k * STEP
        elements.append(_block(d, y, BLOCK_DEPTH, BLOCK_WIDTH))
        elements.append(_block(width - d - BLOCK_DEPTH, y, BLOCK_DEPTH, BLOCK_WIDTH))
        if k % 4 == 0:
            label = f"{d:g}"
            nx = (along - 1) * STEP + BLOCK_DEPTH + 0.3
            elements.append(_text(label, nx, y - 0.6, 3, number_h, NUMBER_SIZE, "left"))
            elements.append(
                _text(label, width - nx - 3, y - 0.6, 3, number_h, NUMBER_SIZE, "right")
            )

    # The title and a hint, between the top and bottom scales and the right end scale.
    left = x0 + across * PITCH + 2.0
    room_w = width - left - end_depth - 3.0
    room_h = band_bottom - band_top - 1.0
    hint = (
        "Read each scale at the first block that is not cut. "
        "Measure the gap from the edge to that block."
    )
    size = max(3.5, min(6.0, room_w / (0.55 * 0.3528 * len(title)), room_h / 3 / 0.3528 / 1.3))
    small = max(3.5, min(size - 1, room_w * 2 / (0.55 * 0.3528 * len(hint))))
    title_h, hint_h = size * 0.3528 * 1.3, small * 0.3528 * 1.3 * 2
    top = (band_top + band_bottom - title_h - hint_h) / 2
    elements.append(_text(title, left, top, room_w, title_h, size))
    note = _text(hint, left, top + title_h, room_w, hint_h, small)
    note.wrap = True
    elements.append(note)
    return CalibrationLabel(LabelDocument(media=media, elements=elements))


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


NEAR = 1  # the sides where the reading counts from the low edge (left, top)
DISAGREE = 0.3  # mm: two sides of an axis that differ more than this are reported
AXES = {"x": ("left", "right"), "y": ("top", "bottom")}


def side_errors(readings: Readings) -> dict[str, float]:
    """e per side: how much further from that edge the ink is than designed, in design
    coordinates (positive: towards larger x or y)."""
    errors = {}
    for side in SIDES:
        r, g = readings.start.get(side), readings.gap.get(side)
        if r is None or g is None:
            continue
        errors[side] = g - r if side in ("left", "top") else r - g
    return errors


def disagreements(readings: Readings) -> list[str]:
    """Axes whose two sides give different shifts, for the user."""
    errors = side_errors(readings)
    notes = []
    for axis, (low, high) in AXES.items():
        if low in errors and high in errors and abs(errors[low] - errors[high]) > DISAGREE:
            difference = abs(errors[low] - errors[high])
            notes.append(
                f"The {low} and {high} readings differ by {difference:.2f} mm. The label is not "
                f"just shifted on this axis; the {axis} offset is their mean."
            )
    return notes


def compute(profile: Profile, readings: Readings) -> ProfileValues:
    """New profile values from the readings of a label printed with `profile`."""
    errors = side_errors(readings)
    shift = {
        axis: sum(found) / len(found)
        if (found := [errors[s] for s in sides if s in errors])
        else 0.0
        for axis, sides in AXES.items()
    }

    def margin(side: str, current: float) -> float:
        error = shift["x" if side in ("left", "right") else "y"]
        sign = 1 if side in ("left", "top") else -1
        reading = readings.start.get(side)
        base = current if reading is None else reading
        return round(max(0.0, base + sign * error), 2)

    return ProfileValues(
        margin_left=margin("left", profile.margin_left),
        margin_top=margin("top", profile.margin_top),
        margin_right=margin("right", profile.margin_right),
        margin_bottom=margin("bottom", profile.margin_bottom),
        offset_x=round(profile.offset_x - shift["x"], 2),
        offset_y=round(profile.offset_y - shift["y"], 2),
    )
