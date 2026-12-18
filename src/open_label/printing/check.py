"""The pre-print check: what will not print as designed (ADR-0021).

The user can print anyway. Each problem has a message for the user.
"""

from __future__ import annotations

from dataclasses import dataclass

from open_label.document.model import ElementBase, LabelDocument
from open_label.editing.arrange import Box, box
from open_label.printing.profiles import Profile
from open_label.render.scene import Node, Scene

TOLERANCE = 0.05  # mm: less than this outside the printable area is not reported
KIND_NAMES = {
    "text": "Text",
    "barcode": "Barcode",
    "image": "Image",
    "group": "Group",
    "line": "Line",
}


@dataclass
class Problem:
    message: str
    element_id: str | None = None


def element_name(element: ElementBase) -> str:
    if element.name:
        return f'"{element.name}"'
    if element.type == "shape":
        return getattr(element, "shape", "shape").capitalize()
    if element.type == "text":
        text = "".join(getattr(run, "text", "…") for run in getattr(element, "runs", []))
        text = " ".join(text.split())
        return f'Text "{text[:20]}{"…" if len(text) > 20 else ""}"' if text else "Text"
    return KIND_NAMES.get(element.type, element.type.capitalize())


def _marks(node: Node) -> Box | None:
    """The part of a node that prints: a barcode without its quiet zone."""
    found = box(node)
    if found is None or node.kind != "barcode" or node.rotation % 90:
        return found
    inset = node.quiet_zone * node.module
    return Box(found.left + inset, found.top + inset, found.right - inset, found.bottom - inset)


def _mm(value: float) -> str:
    return f"{value:.1f} mm"


def preflight(document: LabelDocument, scene: Scene, profile: Profile) -> list[Problem]:
    """Problems for printing this label with this printer profile."""
    media = document.media
    problems: list[Problem] = []
    if not profile.known:
        problems.append(
            Problem(
                f"The printable area of {profile.printer.queue} for {profile.media} is not "
                "known. The whole label is assumed to print."
            )
        )
    left, top, width, height = profile.printable(media)
    right, bottom = left + width, top + height
    edges = (
        ("left", lambda b: left - b.left),
        ("top", lambda b: top - b.top),
        ("right", lambda b: b.right - right),
        ("bottom", lambda b: b.bottom - bottom),
    )
    for element in document.elements:
        node = scene.find(element.id)
        marks = _marks(node) if node is not None else None
        if marks is None:
            continue
        name = element_name(element)
        if marks.right <= left or marks.left >= right or marks.bottom <= top or marks.top >= bottom:
            problems.append(Problem(f"{name} is outside the printable area.", element.id))
            continue
        over = [(side, amount) for side, measure in edges if (amount := measure(marks)) > TOLERANCE]
        if over:
            parts = ", ".join(f"{_mm(amount)} {side}" for side, amount in over)
            problems.append(
                Problem(f"{name} reaches past the printable area ({parts}).", element.id)
            )
    return problems
