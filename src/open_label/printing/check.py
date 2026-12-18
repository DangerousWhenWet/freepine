"""The pre-print check: what will not print as designed (ADR-0021).

The user can print anyway. Each problem has a message for the user.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from open_label.barcode.encode import BarcodeError, encode
from open_label.data.dataset import Value
from open_label.document.model import (
    BarcodeElement,
    ElementBase,
    LabelDocument,
    TextElement,
    VariablePart,
    VariableRun,
)
from open_label.editing.arrange import Box, box
from open_label.printing.compose import printable_areas
from open_label.printing.profiles import Profile
from open_label.render.scene import Node, Scene, barcode_data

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


SIDES = ("left", "top", "right", "bottom")


def _overs(marks: Box, area: tuple[float, float, float, float]) -> dict[str, float] | None:
    """How far the marks reach past each side of the area. None when wholly outside."""
    left, top, width, height = area
    right, bottom = left + width, top + height
    if marks.right <= left or marks.left >= right or marks.bottom <= top or marks.top >= bottom:
        return None
    amounts = (left - marks.left, top - marks.top, marks.right - right, marks.bottom - bottom)
    return {side: amount for side, amount in zip(SIDES, amounts, strict=True) if amount > TOLERANCE}


def _slot_text(slots: list[int | None]) -> str:
    """ " in slots 1, 4 and 7", or nothing for a label that has no slots."""
    if slots[0] is None:
        return ""
    if len(slots) == 1:
        return f" in slot {slots[0]}"
    return f" in slots {', '.join(map(str, slots[:-1]))} and {slots[-1]}"


def missing_font_problems(document: LabelDocument, scene: Scene) -> list[Problem]:
    """One problem for each family that is not available: printing needs "Print anyway"
    (ADR-0009, ADR-0024)."""
    first: dict[str, tuple[str, str]] = {}  # family: (family used, first element)
    for element in document.walk():
        node = scene.find(element.id)
        for family, used in node.missing if node is not None else []:
            first.setdefault(family, (used, element.id))
    return [
        Problem(f'The font "{family}" is not installed. {used} prints in its place.', element_id)
        for family, (used, element_id) in sorted(first.items())
    ]


MAX_LISTED = 10  # record numbers listed in one message


def used_variables(document: LabelDocument) -> list[str]:
    """The IDs of the variables that text and barcodes use, in document order."""
    found: dict[str, None] = {}
    for element in document.walk():
        if isinstance(element, TextElement):
            found.update((r.variable, None) for r in element.runs if isinstance(r, VariableRun))
        elif isinstance(element, BarcodeElement):
            found.update((p.variable, None) for p in element.data if isinstance(p, VariablePart))
    return list(found)


def record_list(records: Sequence[int]) -> str:
    """ "record 3", "records 3 and 7", "records 1, 2, 5 and 9 more" (1-based numbers)."""
    numbers = [str(r + 1) for r in records[:MAX_LISTED]]
    rest = len(records) - len(numbers)
    if rest:
        return f"records {', '.join(numbers)} and {rest} more"
    if len(numbers) == 1:
        return f"record {numbers[0]}"
    return f"records {', '.join(numbers[:-1])} and {numbers[-1]}"


def data_problems(
    document: LabelDocument,
    values_for: Callable[[int], Mapping[str, Value]],
    records: Sequence[int],
) -> list[Problem]:
    """Provisional and empty values in the records that print (ADR-0025)."""
    used = used_variables(document)
    names = {v.id: v.name for v in document.variables}
    provisional: dict[str, Value] = {}
    empty: dict[str, list[int]] = {}
    for record in sorted(set(records)):
        values = values_for(record)
        for variable in used:
            value = values.get(variable)
            if value is None:
                continue
            if value.provisional:
                provisional.setdefault(variable, value)
            elif not value.text.strip():
                empty.setdefault(variable, []).append(record)
    problems = []
    for variable in used:
        if variable in provisional:
            value = provisional[variable]
            reason = f": {value.problem}" if value.problem else "."
            problems.append(
                Problem(f'"{names[variable]}" uses its provisional value "{value.text}"{reason}')
            )
        if variable in empty:
            problems.append(
                Problem(f'"{names[variable]}" is empty in {record_list(empty[variable])}.')
            )
    return problems


def used_counters(document: LabelDocument) -> list:
    """The counter variables that text and barcodes use, in document order."""
    used = set(used_variables(document))
    return [v for v in document.variables if v.counter is not None and v.id in used]


def reprinted_problems(
    document: LabelDocument, first: Mapping[str, int], count: int
) -> list[Problem]:
    """Numbers of the job below a counter's next value: they were printed before
    (ADR-0026). `count` is the number of distinct numbers in the job."""
    problems = []
    for variable in used_counters(document):
        counter = variable.counter
        start = first.get(variable.id, counter.next)
        if count < 1 or start >= counter.next:
            continue
        last = min(start + (count - 1) * counter.step, counter.next - 1)
        last -= (last - start) % counter.step  # a number of the job
        if last == start:
            text = f'Number {counter.text(start)} of "{variable.name}" was printed before.'
        else:
            text = (
                f'Numbers {counter.text(start)} to {counter.text(last)} of "{variable.name}" '
                "were printed before."
            )
        problems.append(Problem(text))
    return problems


@dataclass
class BarcodeFailure:
    """A barcode that cannot be encoded in some records: they are skipped (ADR-0025)."""

    element: BarcodeElement
    error: str  # for the first such record
    records: list[int]

    @property
    def problem(self) -> Problem:
        them = "it is" if len(self.records) == 1 else "they are"
        error = self.error if self.error.endswith(".") else self.error + "."
        return Problem(
            f"{element_name(self.element)} cannot be encoded for {record_list(self.records)}, "
            f"so {them} skipped. {error}",
            self.element.id,
        )


def barcode_failures(
    document: LabelDocument,
    values_for: Callable[[int], Mapping[str, Value]],
    records: Sequence[int],
) -> list[BarcodeFailure]:
    """The barcodes that cannot be encoded, and in which of the records."""
    barcodes = [e for e in document.walk() if isinstance(e, BarcodeElement)]
    failures: dict[str, BarcodeFailure] = {}
    for record in sorted(set(records)) if barcodes else []:
        values = values_for(record)
        for element in barcodes:
            try:
                encode(
                    element.symbology,
                    barcode_data(element, values),
                    error_correction=element.error_correction,
                    allow_rectangle=element.allow_rectangle,
                )
            except BarcodeError as error:
                failure = failures.setdefault(element.id, BarcodeFailure(element, str(error), []))
                failure.records.append(record)
    return list(failures.values())


def preflight(
    document: LabelDocument,
    scene: Scene,
    profile: Profile,
    slots: Sequence[int] | None = None,
) -> list[Problem]:
    """Problems for printing this label with this printer profile. On sheets and rolls with
    labels side by side, each slot in `slots` (all when None) is checked."""
    media = document.media
    problems: list[Problem] = []
    if not profile.known:
        problems.append(
            Problem(
                f"The printable area of {profile.printer.queue} for {profile.media} is not "
                "known. The whole label is assumed to print. Use Calibrate to measure it."
            )
        )
    problems += missing_font_problems(document, scene)
    areas = printable_areas(media, profile, slots)
    for element in document.elements:
        node = scene.find(element.id)
        marks = _marks(node) if node is not None else None
        if marks is None:
            continue
        outside: list[int | None] = []
        over: dict[str, float] = {}
        reaching: list[int | None] = []
        for slot, area in areas:
            found = _overs(marks, area)
            if found is None:
                outside.append(slot)
            elif found:
                reaching.append(slot)
                for side, amount in found.items():
                    over[side] = max(over.get(side, 0.0), amount)
        name = element_name(element)
        if outside:
            problems.append(
                Problem(f"{name} is outside the printable area{_slot_text(outside)}.", element.id)
            )
        if reaching:
            parts = ", ".join(f"{_mm(over[side])} {side}" for side in SIDES if side in over)
            problems.append(
                Problem(
                    f"{name} reaches past the printable area{_slot_text(reaching)} ({parts}).",
                    element.id,
                )
            )
    return problems
