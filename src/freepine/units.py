"""The unit in which the editor shows lengths (#241). The document always stores mm: a
change of the unit changes no label."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

DECIMALS = 4  # of a length in mm, as in the file (ADR-0015)

# Ruler steps: the labelled step, and the number of parts between two labels.
TENS = (
    (1, 5), (2, 4), (5, 5), (10, 5), (20, 4), (50, 5), (100, 5), (200, 4), (500, 5), (1000, 5),
)  # fmt: skip
INCHES = ((0.0625, 2), (0.125, 2), (0.25, 4), (0.5, 4), (1, 8), (2, 4), (5, 5), (10, 5), (20, 4))
DOTS = ((1, 1), (2, 2), *TENS[2:], (2000, 4), (5000, 5))


@dataclass(frozen=True)
class Unit:
    key: str
    suffix: str
    mm: float  # the size of one unit
    decimals: int  # shown for a length that has 2 decimals in mm
    nudge: float  # one press of an arrow key, in this unit; Shift: 10 times
    steps: tuple[tuple[float, int], ...] = TENS

    def from_mm(self, length: float) -> float:
        return length if self.mm == 1 else round(length / self.mm, 6)

    def to_mm(self, length: float) -> float:
        return length if self.mm == 1 else round(length * self.mm, DECIMALS)

    def places(self, decimals: int = 2) -> int:
        """The decimals to show, for a length that has `decimals` in mm."""
        return max(self.decimals + decimals - 2, 0)

    def step(self, step: float = 0.1) -> float:
        """The step of an input that has this step in mm."""
        if self.mm == 1:
            return step
        scaled = round(self.nudge * step / 0.1, 6)
        return max(scaled, 1) if self.key == "dots" else scaled

    def number(self, length: float) -> str:
        """A length for a text, without the unit and without trailing zeros."""
        if self.mm == 1:
            return f"{length:g}"
        text = f"{self.from_mm(length):.{self.decimals}f}"
        return text.rstrip("0").rstrip(".") if "." in text else text

    def fixed(self, length: float, decimals: int = 2) -> str:
        return f"{self.from_mm(length):.{self.places(decimals)}f}"

    def size(self, width: float, height: float) -> str:
        return f"{self.number(width)} \u00d7 {self.number(height)} {self.suffix}"

    def ruler(self) -> dict[str, Any]:
        """What the canvas needs for its rulers, guides and arrow keys."""
        return {
            "suffix": self.suffix,
            "mm": self.mm,
            "nudge": self.nudge,
            "steps": [list(step) for step in self.steps],
        }


MM = Unit("mm", "mm", 1, 2, 0.1)
INCH = Unit("in", "in", 25.4, 4, 0.005, INCHES)
POINT = Unit("pt", "pt", 25.4 / 72, 2, 0.25)
NAMES: Mapping[str, str] = {
    "mm": "Millimetres (mm)",
    "in": "Inches (in)",
    "pt": "Points (pt)",
    "dots": "Printer dots",
}


def unit(key: str, dpi: float | None = None) -> Unit:
    """The unit for a stored key. Dots need the resolution of a printer: without it, and
    for an unknown key, lengths are in mm."""
    if key == "dots" and dpi:
        return Unit("dots", "dots", 25.4 / dpi, 1, 1, DOTS)
    return {"in": INCH, "pt": POINT}.get(key, MM)


def stock_unit(key: str) -> Unit:
    """The unit for a description of label stock. Nobody sells labels by the dot."""
    return unit(key)
