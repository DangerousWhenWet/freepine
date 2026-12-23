"""The pre-print check: what will not print as designed (ADR-0021).

The user can print anyway. Each problem has a message for the user.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from freepine.barcode.encode import LINEAR, SYMBOLOGIES, BarcodeError, encode
from freepine.data.computed import Expressions
from freepine.data.dataset import Value
from freepine.document.model import (
    BarcodeElement,
    ElementBase,
    ImageElement,
    LabelDocument,
    TableElement,
    TextElement,
    VariablePart,
    VariableRun,
    cell_name,
    field_inputs,
    text_boxes,
)
from freepine.editing.arrange import Box, box
from freepine.printing.compose import printable_areas
from freepine.printing.profiles import Profile
from freepine.render.scene import Node, Scene, barcode_data, text_layout, text_spans
from freepine.text.fonts import FontLibrary
from freepine.text.layout import Span

TOLERANCE = 0.05  # mm: less than this outside the printable area is not reported
KIND_NAMES = {
    "text": "Text",
    "barcode": "Barcode",
    "image": "Image",
    "group": "Group",
    "line": "Line",
    "table": "Table",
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
    if node.kind != "barcode" or node.symbol is None:
        return box(node)
    _, (left, top, right, bottom) = _barcode_ink(node)
    points = [
        _place(x, y, [node])
        for x, y in ((left, top), (right, top), (left, bottom), (right, bottom))
    ]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return Box(min(xs), min(ys), max(xs), max(ys))


# ------------------------------------------------------------ barcodes (ADR-0029)

# The smallest quiet zone in modules of 2D symbols. 1D symbols include theirs.
MIN_QUIET_ZONES = {
    "qr": 4,
    "gs1_qr": 4,
    "datamatrix": 1,
    "gs1_datamatrix": 1,
    "pdf417": 2,
    "aztec": 0,
}
# The narrow bar (X-dimension) for retail point of sale, GS1 General Specifications.
GS1_NARROW_BARS = dict.fromkeys(("ean13", "ean8", "upca", "upce"), (0.264, 0.660))

Rect = tuple[float, float, float, float]  # left, top, right, bottom


def _place(x: float, y: float, chain: Sequence[Node]) -> tuple[float, float]:
    """A point of the last node in `chain` in label coordinates."""
    for node in reversed(chain):
        angle = math.radians(node.rotation)
        cos, sin = math.cos(angle), math.sin(angle)
        x, y = node.x + x * cos - y * sin, node.y + x * sin + y * cos
    return x, y


def _barcode_ink(node: Node) -> tuple[Rect, Rect]:
    """The bars, and the bars with the readable line, in node coordinates (mm)."""
    m, q = node.module, node.quiet_zone
    rects = node.symbol.rectangles()
    bars = (
        min((q + x) * m for x, _, _, _ in rects),
        min((q + y) * m for _, y, _, _ in rects),
        max((q + x + w) * m for x, _, w, _ in rects),
        max((q + y + h) * m for _, y, _, h in rects),
    )
    left, top, right, bottom = bars
    for line in node.text.lines if node.text is not None else []:
        left, right = min(left, line.x), max(right, line.x + line.width)
        top = min(top, line.baseline - line.ascent)
        bottom = max(bottom, line.baseline + line.descent)
    return bars, (left, top, right, bottom)


def _chains(nodes: Sequence[Node], parents: tuple[Node, ...] = ()) -> dict[str, tuple[Node, ...]]:
    found: dict[str, tuple[Node, ...]] = {}
    for node in nodes:
        found[node.id] = (*parents, node)
        found.update(_chains(node.children, (*parents, node)))
    return found


def barcode_problems(document: LabelDocument, scene: Scene, dpi: float | None) -> list[Problem]:
    """Quiet zones and GS1 narrow bars, checked on the scene at the printer dpi."""
    problems: list[Problem] = []
    chains = _chains(scene.nodes)
    for element in document.walk():
        chain = chains.get(element.id)
        if not isinstance(element, BarcodeElement) or chain is None:
            continue
        node = chain[-1]
        if node.symbol is None:
            continue  # cannot be encoded: reported with the skipped records
        name = element_name(element)
        symbology = SYMBOLOGIES[element.symbology]
        m, symbol = node.module, node.symbol
        if element.symbology in LINEAR:
            rects = symbol.rectangles()
            left = min(x for x, _, _, _ in rects)
            right = symbol.width - max(x + w for x, _, w, _ in rects)
            need = (left * m, 0.0, right * m, 0.0)
        else:
            minimum = MIN_QUIET_ZONES.get(element.symbology, 0)
            need = (minimum * m,) * 4
            if node.quiet_zone < minimum:
                problems.append(
                    Problem(
                        f"{name} has a quiet zone of {node.quiet_zone} modules. "
                        f"{symbology} needs at least {minimum}.",
                        element.id,
                    )
                )
        (bl, bt, br, bb), _ = _barcode_ink(node)
        clear = (bl - need[0], bt - need[1], br + need[2], bb + need[3])
        corners = [_place(x, y, chain) for x in (clear[0], clear[2]) for y in (clear[1], clear[3])]
        over = max(max(-x, x - scene.width, -y, y - scene.height) for x, y in corners)
        if over > 0.001:
            problems.append(
                Problem(
                    f"The quiet zone of {name} goes past the label edge by {_mm(over)}. "
                    "Scanners need the white space beside the bars.",
                    element.id,
                )
            )
        span = GS1_NARROW_BARS.get(element.symbology)
        if span is not None and not span[0] - 1e-6 <= m <= span[1] + 1e-6:
            count = round(m * dpi / 25.4) if dpi else 0
            unit = "dot" if count == 1 else "dots"
            dots = f" ({count} {unit} at {dpi:g} dpi)" if dpi else ""
            problems.append(
                Problem(
                    f"The narrow bar of {name} prints as {m:.3f} mm{dots}. GS1 allows "
                    f"{span[0]:.3f} to {span[1]:.3f} mm for {symbology}.",
                    element.id,
                )
            )
    return problems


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


def used_variables(document: LabelDocument, hidden: Collection[str] = ()) -> list[str]:
    """The IDs of the variables that text, barcodes, image names and conditions use, in
    field order, also through computed fields (ADR-0040). Elements in `hidden` do not count."""
    direct: set[str] = set()
    for element in document.walk():
        if element.id in hidden:
            continue
        for text in text_boxes(element):
            direct.update(r.variable for r in text.runs if isinstance(r, VariableRun))
        if isinstance(element, BarcodeElement):
            direct.update(p.variable for p in element.data if isinstance(p, VariablePart))
        elif isinstance(element, ImageElement) and element.source is not None:
            direct.update(element.source.name.refs.values())
        if element.visible_when is not None:
            direct.update(element.visible_when.refs.values())
    if not direct:
        return []
    fields = {v.id: v for v in document.variables}
    reached = field_inputs(direct, fields)
    return [v.id for v in document.variables if v.id in reached]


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
    expressions = Expressions(document)
    used = used_variables(document)
    names = {v.id: v.name for v in document.variables}
    computed = {v.id for v in expressions.computed}
    provisional: dict[str, Value] = {}
    empty: dict[str, list[int]] = {}
    unmatched: dict[str, list[int]] = {}  # lookups without a row (ADR-0037)
    failed: dict[str, tuple[str, list[int]]] = {}  # computed fields (ADR-0040)
    hidden_by_error: dict[str, tuple[str, list[int]]] = {}
    for record in sorted(set(records)):
        values = values_for(record)
        hidden = expressions.hidden(values)
        for element_id, error in hidden.items():
            if error:
                hidden_by_error.setdefault(element_id, (error, []))[1].append(record)
        for variable in used_variables(document, hidden) if hidden else used:
            value = values.get(variable)
            if value is None:
                continue
            if value.failed:
                failed.setdefault(variable, (value.problem or "", []))[1].append(record)
            elif variable in computed:
                continue  # an empty or provisional input is reported for that field
            elif value.provisional:
                provisional.setdefault(variable, value)
            elif value.no_match:
                unmatched.setdefault(variable, []).append(record)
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
        if variable in unmatched:
            where = record_list(unmatched[variable])
            problems.append(
                Problem(f'"{names[variable]}" is empty in {where}: the lookup found no row.')
            )
        if variable in failed:
            error, where = failed[variable][0], record_list(failed[variable][1])
            problems.append(Problem(f'"{names[variable]}" is empty in {where}: {error}'))
    for element_id, (error, where) in hidden_by_error.items():
        element = document.find(element_id)
        name = element_name(element) if element is not None else "An element"
        problems.append(Problem(f"{name} is left out in {record_list(where)}: {error}", element_id))
    return problems


def used_counters(document: LabelDocument) -> list:
    """The counter variables that text and barcodes use, in document order."""
    used = set(used_variables(document))
    return [v for v in document.variables if v.counter is not None and v.id in used]


Used = Callable[[str], Sequence[tuple[int, int, int]]]  # variable: (first, last, step)


def reprinted_problems(
    document: LabelDocument, first: Mapping[str, int], count: int, used: Used
) -> list[Problem]:
    """Numbers of the job that were printed or reserved before (ADR-0026, ADR-0036).
    `count` is the number of distinct numbers in the job; `first` has each counter's
    first number."""
    problems = []
    for variable in used_counters(document):
        counter = variable.counter
        if count < 1 or variable.id not in first:
            continue
        start = first[variable.id]
        numbers = range(start, start + count * counter.step, counter.step)
        again = sorted(
            {n for low, high, step in used(variable.id) for n in _overlap(numbers, low, high, step)}
        )
        if not again:
            continue
        low, high = counter.text(again[0]), counter.text(again[-1])
        name = variable.name
        if len(again) == 1:
            text = f'Number {low} of "{name}" was printed before.'
        elif again == list(range(again[0], again[-1] + 1, counter.step)):
            text = f'Numbers {low} to {high} of "{name}" were printed before.'
        else:
            text = f'{len(again)} numbers from {low} to {high} of "{name}" were printed before.'
        problems.append(Problem(text))
    return problems


def _overlap(numbers: range, low: int, high: int, step: int) -> list[int]:
    """The numbers of a job that a reservation (low to high in steps) used."""
    a, b = max(numbers.start, low), min(numbers[-1], high)
    if a > b:
        return []
    return [n for n in range(a, b + 1) if n in numbers and (n - low) % step == 0]


@dataclass
class TextFit:
    """A text element whose text does not fit its box in a record. Text is not clipped:
    it prints past the box (#239). The text of a table cell is cut off (ADR-0038)."""

    element: TextElement  # for a cell: its text box, with the ID of the table
    wide: bool  # a line is wider than the box
    tall: bool  # the lines are taller than the box
    cell: str = ""  # the name of the cell in a table
    table: TableElement | None = None

    @property
    def unbreakable(self) -> bool:
        """The text wraps, so a line wider than the box is one word that cannot break."""
        return self.wide and self.element.wrap


# (element as JSON, spans): (wide, tall). The JSON makes an edited box a new entry.
TextFitCache = dict[tuple[str, tuple[Span, ...]], tuple[bool, bool]]


def text_fit(
    document: LabelDocument,
    values: Mapping[str, Value],
    fonts: FontLibrary,
    cache: TextFitCache | None = None,
) -> list[TextFit]:
    """The text elements that do not fit their box with these values. Only text is laid
    out. `cache` keeps results by element and text, for a pass over many records or for
    the refreshes of a dialog."""
    found = []
    expressions = Expressions(document)
    values = expressions.resolve(values)
    hidden = expressions.hidden(values)
    for element in document.walk():
        if element.id in hidden:
            continue
        table = element if isinstance(element, TableElement) else None
        for index, text in enumerate(text_boxes(element)):
            spans = tuple(text_spans(text, values))
            key = (text.model_dump_json(), spans)
            fit = cache.get(key) if cache is not None else None
            if fit is None:
                result = text_layout(text, spans, fonts)
                fit = (
                    any(line.width > text.width + 1e-6 for line in result.lines),
                    result.height > text.height + 1e-6,
                )
                if cache is not None:
                    cache[key] = fit
            if any(fit):
                name = cell_name(*table.cells[index].key) if table is not None else ""
                found.append(TextFit(text, *fit, name, table))
    return found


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
    expressions = Expressions(document)
    for record in sorted(set(records)) if barcodes else []:
        values = values_for(record)
        hidden = expressions.hidden(values)
        for element in barcodes:
            if element.id in hidden:
                continue
            try:
                encode(
                    element.symbology,
                    barcode_data(element, values),
                    error_correction=element.error_correction,
                    allow_rectangle=element.allow_rectangle,
                    data_columns=element.data_columns,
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
    dpi: float | None = None,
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
    problems += barcode_problems(document, scene, dpi)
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
