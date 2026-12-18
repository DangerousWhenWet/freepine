"""Build the pages a printer gets from labels, the media and the printer profile (ADR-0021).

The order is fixed: the design, then the media, then the printer profile. The profile's
offset moves the content on the page; it never changes the design.

A transform maps design millimetres to page millimetres, both with the origin at the top
left and y down, as the six Skia matrix values (scale_x, skew_x, trans_x, skew_y, scale_y,
trans_y): page_x = scale_x * x + skew_x * y + trans_x, and so on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from open_label.document.model import Media
from open_label.printing.profiles import Profile
from open_label.render.scene import Scene

Transform = tuple[float, float, float, float, float, float]


class ComposeError(ValueError):
    """The media cannot be printed this way yet. The message is for the user."""


@dataclass
class PrinterPage:
    width: float  # mm, as the printer gets it
    height: float  # mm
    scene: Scene
    transform: Transform

    def place(self, x: float, y: float) -> tuple[float, float]:
        """Where a design point lands on the page."""
        sx, kx, tx, ky, sy, ty = self.transform
        return (sx * x + kx * y + tx, ky * x + sy * y + ty)


def straight(profile: Profile) -> Transform:
    """The design as it is, moved by the offset."""
    return (1.0, 0.0, profile.offset_x, 0.0, 1.0, profile.offset_y)


def tape_across(media: Media, profile: Profile) -> Transform:
    """Tape with the page across the tape (CUPS): a quarter turn counter-clockwise.

    page_x = y + offset_y (the design's top edge is the page's left edge), and
    page_y = length - (x + offset_x) (the design's left end is the page's bottom).
    """
    return (0.0, 1.0, profile.offset_y, -1.0, 0.0, media.width - profile.offset_x)


def pages(
    scenes: Sequence[Scene], media: Media, profile: Profile, *, tape_page_across: bool
) -> list[PrinterPage]:
    """One page per label, in order. `tape_page_across`: the driver's page for tape runs
    across the tape (CUPS) rather than along it (Windows, in landscape)."""
    if media.kind == "sheet" or media.columns > 1:
        raise ComposeError("Printing sheets and rolls with labels side by side is not ready yet.")
    if media.kind == "tape" and tape_page_across:
        size, transform = (media.height, media.width), tape_across(media, profile)
    else:
        size, transform = (media.width, media.height), straight(profile)
    return [PrinterPage(size[0], size[1], scene, transform) for scene in scenes]
