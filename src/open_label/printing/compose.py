"""Build the pages a printer gets from labels, the media and the printer profile (ADR-0021).

The order is fixed: the design, then the media, then the printer profile. The profile's
offset moves the content on the page; it never changes the design.

A transform maps design millimetres to page millimetres, both with the origin at the top
left and y down, as the six Skia matrix values (scale_x, skew_x, trans_x, skew_y, scale_y,
trans_y): page_x = scale_x * x + skew_x * y + trans_x, and so on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from open_label.document.model import Media
from open_label.printing.profiles import Profile
from open_label.render.scene import Scene

Transform = tuple[float, float, float, float, float, float]
IDENTITY: Transform = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


class ComposeError(ValueError):
    """The labels cannot be placed this way. The message is for the user."""


@dataclass(frozen=True)
class JobSlots:
    """Where a job starts on a sheet (ADR-0017). Slots are numbered from 1 in the slot
    order of the media. The start slot and the skipped slots apply to the first sheet
    only; a job that needs more sheets continues on a new sheet at slot 1."""

    start: int = 1
    skip: frozenset[int] = frozenset()


FIRST_SLOT = JobSlots()  # start at slot 1, skip none


@dataclass
class Placement:
    scene: Scene
    transform: Transform
    slot: int | None = None  # the slot number on a sheet or roll row


@dataclass
class PrinterPage:
    width: float  # mm, as the printer gets it
    height: float  # mm
    placements: list[Placement] = field(default_factory=list)

    def place(self, x: float, y: float, index: int = 0) -> tuple[float, float]:
        """Where a design point of one placed label lands on the page."""
        sx, kx, tx, ky, sy, ty = self.placements[index].transform
        return (sx * x + kx * y + tx, ky * x + sy * y + ty)


def straight(profile: Profile, x: float = 0.0, y: float = 0.0) -> Transform:
    """The design as it is, at (x, y) on the page, moved by the offset."""
    return (1.0, 0.0, x + profile.offset_x, 0.0, 1.0, y + profile.offset_y)


def tape_across(media: Media, profile: Profile) -> Transform:
    """Tape with the page across the tape (CUPS): a quarter turn counter-clockwise.

    page_x = y + offset_y (the design's top edge is the page's left edge), and
    page_y = length - (x + offset_x) (the design's left end is the page's bottom).
    """
    return (0.0, 1.0, profile.offset_y, -1.0, 0.0, media.width - profile.offset_x)


def imposed(media: Media) -> bool:
    """True when a page holds a grid of slots: sheets, and rolls with labels side by side."""
    return media.kind == "sheet" or media.columns > 1


def page_size(media: Media) -> tuple[float, float]:
    """The page of an imposed media. A sheet: its page. A roll with labels side by side:
    one row of labels, with the left margin on both sides."""
    if media.kind == "sheet":
        assert media.page is not None
        return (media.page.width, media.page.height)
    span = (media.columns - 1) * media.pitch_x + media.width
    return (2 * media.margin_left + span, media.height)


def slot_origins(media: Media) -> list[tuple[float, float]]:
    """The top-left corner of each slot on the page, in slot order. Slot n is index n - 1."""
    rows = media.rows if media.kind == "sheet" else 1
    cells = [(row, column) for row in range(rows) for column in range(media.columns)]
    if media.slot_order == "columns":
        cells.sort(key=lambda cell: (cell[1], cell[0]))
    top = media.margin_top if media.kind == "sheet" else 0.0
    return [
        (media.margin_left + column * media.pitch_x, top + row * media.pitch_y)
        for row, column in cells
    ]


def free_slots(media: Media, slots: JobSlots, first: bool) -> list[int]:
    """The slot numbers a page fills, in order."""
    count = len(slot_origins(media))
    if not first:
        return list(range(1, count + 1))
    if not 1 <= slots.start <= count:
        raise ComposeError(f"The start slot must be from 1 to {count}.")
    free = [n for n in range(slots.start, count + 1) if n not in slots.skip]
    if not free:
        raise ComposeError("No slot on the first sheet is free.")
    return free


def used_slots(media: Media, labels: int, slots: JobSlots = FIRST_SLOT) -> list[list[int]]:
    """The slots each page uses for a number of labels: one list per page."""
    used: list[list[int]] = []
    while labels > 0:
        free = free_slots(media, slots, first=not used)
        used.append(free[:labels])
        labels -= len(used[-1])
    return used


def pages(
    scenes: Sequence[Scene],
    media: Media,
    profile: Profile,
    *,
    tape_page_across: bool,
    slots: JobSlots = FIRST_SLOT,
) -> list[PrinterPage]:
    """The pages for the labels, in order. Tape and single rolls: one page per label.
    Sheets and rolls with labels side by side: the labels fill the slots in order.

    `tape_page_across`: the driver's page for tape runs across the tape (CUPS) rather
    than along it (Windows, in landscape)."""
    if imposed(media):
        width, height = page_size(media)
        origins = slot_origins(media)
        result, remaining = [], list(scenes)
        for numbers in used_slots(
            media, len(scenes), slots if media.kind == "sheet" else FIRST_SLOT
        ):
            page = PrinterPage(width, height)
            for number in numbers:
                x, y = origins[number - 1]
                page.placements.append(Placement(remaining.pop(0), straight(profile, x, y), number))
            result.append(page)
        return result
    if media.kind == "tape" and tape_page_across:
        size, transform = (media.height, media.width), tape_across(media, profile)
    else:
        size, transform = (media.width, media.height), straight(profile)
    return [PrinterPage(size[0], size[1], [Placement(scene, transform)]) for scene in scenes]


def printable_areas(
    media: Media, profile: Profile, slots: Sequence[int] | None = None
) -> list[tuple[int | None, tuple[float, float, float, float]]]:
    """The printable rectangle in design coordinates (x, y, width, height), for each slot.

    Tape and single rolls: the profile margins are on the label; one area, slot None.
    Imposed media: the margins are on the page, so each slot has its own area. `slots`:
    the slot numbers to give; all when None."""
    if not imposed(media):
        return [(None, profile.printable(media))]
    width, height = page_size(media)
    origins = slot_origins(media)
    numbers = range(1, len(origins) + 1) if slots is None else slots
    areas = []
    for number in numbers:
        x, y = origins[number - 1]
        left = profile.margin_left - x - profile.offset_x
        top = profile.margin_top - y - profile.offset_y
        right = width - profile.margin_right - x - profile.offset_x
        bottom = height - profile.margin_bottom - y - profile.offset_y
        areas.append((number, (left, top, max(0.0, right - left), max(0.0, bottom - top))))
    return areas


EDGE = 0.01  # mm: a margin smaller than this is no margin


def safe_area(media: Media, profile: Profile) -> dict | None:
    """The part of the label that prints, for the editor: x, y, w, h in mm and which sides
    (left, top, right, bottom) have a margin. On imposed media, the part that prints in
    every slot. None when the printable area is not known or the whole label prints."""
    if not profile.known:
        return None
    areas = [area for _, area in printable_areas(media, profile)]
    left = max(0.0, *(x for x, _, _, _ in areas))
    top = max(0.0, *(y for _, y, _, _ in areas))
    right = min(media.width, *(x + w for x, _, w, _ in areas))
    bottom = min(media.height, *(y + h for _, y, _, h in areas))
    sides = [left > EDGE, top > EDGE, right < media.width - EDGE, bottom < media.height - EDGE]
    if not any(sides):
        return None
    width, height = max(0.0, right - left), max(0.0, bottom - top)
    return {"x": left, "y": top, "w": width, "h": height, "sides": sides}
