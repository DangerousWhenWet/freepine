"""The print job planner (ADR-0039, #235): from the label, its data and the user's choices
to the labels of a job. It selects the records, works out the copies, gives each label
its counter numbers, resolves the values with one job time (ADR-0027), checks the job and
submits it.

It does not import NiceGUI. The print dialog uses it now; operator mode and the command
line will use it too, so that all print the same labels for the same choices.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from itertools import islice
from threading import Event
from typing import Any

from freepine.data.computed import Expressions
from freepine.data.dataset import KEY_LIMIT, Value, clock_value, counter_value
from freepine.document.model import (
    LabelDocument,
    NumberFormat,
    Variable,
    field_inputs,
    field_parameters,
)
from freepine.printing.check import (
    BarcodeFailure,
    Problem,
    TextFit,
    TextFitCache,
    barcode_failures,
    data_problems,
    element_name,
    preflight,
    record_list,
    reprinted_problems,
    text_fit,
    used_counters,
    used_variables,
)
from freepine.printing.compose import ComposeError, JobSlots, imposed, used_slots
from freepine.printing.jobs import JobResult
from freepine.printing.profiles import Profile
from freepine.printing.selection import RecordId, Snapshot
from freepine.printing.state import LabelState
from freepine.render.chosen import Chosen, chosen_images
from freepine.render.images import ImageError
from freepine.render.scene import Scene
from freepine.text.fonts import FontLibrary

PAST_EDGE = "it prints past the edge."
CUT_OFF = "the rest is cut off."  # in a table cell
MAX_COPIES = 999
MAX_QUANTITY = 10_000  # a quantity field's value: 0 to this (ADR-0039)
LARGE_JOB = 10_000  # more labels than this: ask before the job starts

# scene_for(record, dpi, counter and clock values): the label of one record.
SceneFor = Callable[[int, float | None, Mapping[str, Value]], Scene]
ValuesFor = Callable[[int], Mapping[str, Value]]


def select(all_records: bool, count: int, current: int) -> list[int]:
    """The chosen records, each once: all, or the one that the editor shows."""
    return list(range(count)) if all_records and count > 1 else [current]


def clamp(value: float | None, low: int = 1, high: int = MAX_COPIES) -> int:
    """A whole number from a number field, kept in range. An empty field gives `low`."""
    return max(low, min(high, int(value or low)))


class Check(Enum):
    """What the checks found in a record."""

    OK = "ok"
    WARNING = "warning"  # it prints, after Print anyway: missing data, clipped text
    PROBLEM = "problem"  # it cannot print as it is: it is skipped


class Result(Enum):
    """What happens to a record. Shown apart from the check (ADR-0045)."""

    PRINT = "print"
    ZERO = "zero"  # its quantity is 0: not printed, not a problem
    SKIP = "skip"  # invalid; Print anyway confirms the skip


# Reasons that skip a record. The others are warnings: the record still prints.
SKIPS = frozenset(
    {
        "quantity-blank",
        "quantity-not-whole",
        "quantity-range",
        "quantity-unavailable",
        "required",
        "barcode",
    }
)


@dataclass(frozen=True)
class Reason:
    """Why a record is not OK. `code` is stable, for tests and icons; `message` is a
    sentence for the table."""

    code: str
    message: str
    field: str | None = None  # the field the reason is about
    element: str | None = None  # the element, for "show in preview"

    @property
    def skips(self) -> bool:
        return self.code in SKIPS


@dataclass(frozen=True)
class RecordPlan:
    """One selected record: how many labels it prints, its check and its result."""

    record: RecordId
    quantity: int  # labels that print: 0 for ZERO and SKIP
    raw_quantity: str | None  # the quantity field's text; None without a quantity field
    check: Check
    result: Result
    reasons: tuple[Reason, ...] = ()


@dataclass(frozen=True)
class Totals:
    """The counts of a job, for "12 records, 48 labels" and for the Print button."""

    selected: int  # records in the selection
    printing: int  # records with Result.PRINT
    zero: int
    skipped: int
    labels: int
    pages: int | None  # imposed media: sheets or pages; otherwise None
    needs_approval: bool  # a warning in a record that prints, or a skip: Print anyway
    large: bool  # more than LARGE_JOB labels: ask before the job starts
    blocked: str | None  # why nothing can print


class Cancelled(Exception):
    """A long pass over the records was cancelled."""


_WHOLE = re.compile(r"\+?\d+(?:\.0*)?")


def read_quantity(value: Value | None, variable: Variable) -> tuple[int, Reason | None]:
    """A quantity field's value as a number of copies, or the reason it cannot be one.
    The field's number format is undone first, so "1,000" with a thousands comma is 1000."""
    name = variable.name
    if value is None or value.provisional:
        why = f": {value.problem}" if value is not None and value.problem else "."
        return 0, Reason(
            "quantity-unavailable", f'The quantity "{name}" has no value{why}', variable.id
        )
    text = value.text.strip()
    if not text:
        why = f": {value.problem}" if value.problem else "."
        return 0, Reason("quantity-blank", f'The quantity "{name}" is empty{why}', variable.id)
    if variable.source and variable.format is None and isinstance(value.typed, Decimal):
        text = f"{value.typed:f}"  # an Excel cell: 5 behind "5 pcs" (ADR-0052)
    shown = variable.format
    if isinstance(shown, NumberFormat) and shown.thousands:
        text = text.replace(shown.thousands, "")
        if shown.thousands == ".":
            text = text.replace(",", ".")
    if not _WHOLE.fullmatch(text):
        try:
            number = Decimal(text)
        except InvalidOperation:
            number = None
        if number is None or not number.is_finite() or number != number.to_integral_value():
            message = f'The quantity "{name}" is {value.text.strip()!r}, not a whole number.'
            return 0, Reason("quantity-not-whole", message, variable.id)
        count = int(number)
    else:
        count = int(Decimal(text))
    if not 0 <= count <= MAX_QUANTITY:
        message = f'The quantity "{name}" is {count}: it must be from 0 to {MAX_QUANTITY:,}.'
        return 0, Reason("quantity-range", message, variable.id)
    return count, None


@dataclass(frozen=True)
class Choices:
    """What the user chose for a job."""

    records: Sequence[int]  # the chosen records, each once
    copies: int = 1
    numbers: int = 1  # a label with counters and no data source prints this many numbers
    start: int = 1  # the first slot on a sheet
    first: Mapping[str, int] = field(default_factory=dict)  # first number of each counter


@dataclass
class Job:
    """The labels of a job and what is known about them before it prints."""

    document: LabelDocument
    choices: Choices
    counted: bool  # the label has counters and no data source: "numbers" applies
    failures: list[BarcodeFailure]
    snapshot: Snapshot | None = None
    state: LabelState | None = None  # the label's counters and history (ADR-0036)
    fonts: FontLibrary | None = None  # with fonts, text that does not fit is a warning
    fits: TextFitCache = field(default_factory=dict, repr=False)  # can outlive the job
    _plans: list[RecordPlan] | None = field(default=None, repr=False)
    _next: dict[str, int] | None = field(default=None, repr=False)
    moment: datetime | None = field(default=None, repr=False)  # the time the labels print
    # Fields that are asked for before each label and have no value in this plan
    unasked: frozenset[str] = frozenset()

    def quantity_field(self) -> Variable | None:
        settings = self.document.print
        if settings is None or settings.quantity_field is None:
            return None
        return next(v for v in self.document.variables if v.id == settings.quantity_field)

    def record_plans(self, cancel: Event | None = None) -> list[RecordPlan]:
        """One plan per selected record, in selection order. The pass reads every
        selected record: run it off the UI thread for a large source. Raises Cancelled
        when `cancel` is set."""
        if self._plans is not None:
            return self._plans
        quantity = self.quantity_field()
        copies = clamp(self.choices.copies)
        failed: dict[int, list[BarcodeFailure]] = {}
        for failure in self.failures:
            for record in failure.records:
                failed.setdefault(record, []).append(failure)
        used = used_variables(self.document)
        names = {v.id: v.name for v in self.document.variables}
        expressions = Expressions(self.document)
        computed = {v.id for v in expressions.computed}
        required = [v for v in self.document.variables if v.required]
        plans = []
        printing = 0  # records that print so far: the position of the next one
        moment = datetime.now() if self.fonts is not None else None  # one time for the pass
        for record in self.choices.records:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            values = self._values(record)
            count, raw, reasons = copies, None, []
            if quantity is not None and not self.counted:
                raw = values[quantity.id].text if quantity.id in values else None
                count, problem = read_quantity(values.get(quantity.id), quantity)
                if problem is not None:
                    reasons.append(problem)
            if not reasons and count == 0:
                plans.append(RecordPlan(record, 0, raw, Check.OK, Result.ZERO))
                continue
            reasons += _required_reasons(required, values)
            reasons += [
                Reason(
                    "barcode",
                    f"{element_name(f.element)} cannot be encoded: {f.error}",
                    element=f.element.id,
                )
                for f in failed.get(record, [])
            ]
            if not any(r.skips for r in reasons):
                hidden = expressions.hidden(values)
                here = used_variables(self.document, hidden) if hidden else used
                reasons += _data_reasons(values, here, names, computed)
                reasons += _hidden_reasons(self.document, hidden)
                if self.fonts is not None:
                    counters = self.counter_values(0 if self.counted else printing, moment)
                    values = {**values, **counters}
                    found = text_fit(self.document, values, self.fonts, self.fits)
                    reasons += [_text_reason(f) for f in found]
                if expressions.image_elements:
                    reasons += self._image_reasons(expressions, record, printing, moment)
            if any(r.skips for r in reasons):
                plans.append(RecordPlan(record, 0, raw, Check.PROBLEM, Result.SKIP, tuple(reasons)))
            else:
                check = Check.WARNING if reasons else Check.OK
                plans.append(RecordPlan(record, count, raw, check, Result.PRINT, tuple(reasons)))
                printing += 1
        self._plans = plans
        return plans

    def _image_reasons(
        self, expressions: Expressions, record: int, position: int, moment: datetime | None
    ) -> list[Reason]:
        """Images chosen by data that the record does not have (ADR-0043)."""
        found = self.images(record, 0 if self.counted else position, moment, expressions)
        fields = {v.id: v for v in self.document.variables}
        reasons = []
        for element in expressions.image_elements:
            chosen = found.get(element.id)
            if chosen is None or not chosen.problem:
                continue
            if field_inputs(set(element.source.name.refs.values()), fields) & self.unasked:
                continue  # checked when the label has its inputs
            text = f"{element_name(element)} is left out. {chosen.problem}"
            reasons.append(Reason("image", text, element=element.id))
        return reasons

    def images(
        self,
        record: int,
        position: int,
        moment: datetime | None = None,
        expressions: Expressions | None = None,
    ) -> dict[str, Chosen]:
        """The images that data chooses for a label, by element ID."""
        expressions = expressions or Expressions(self.document)
        files = self.snapshot.images if self.snapshot is not None else None
        if files is None or not expressions.image_elements:
            return {}
        values = {**self._values(record), **self.counter_values(position, moment)}
        return chosen_images(expressions, expressions.resolve(values), files)

    def _values(self, record: int) -> Mapping[str, Value]:
        return self.snapshot.values(record) if self.snapshot is not None else {}

    def records(self, start: int = 0, count: int | None = None) -> list[RecordPlan]:
        """A page of the record plans, for a table."""
        plans = self.record_plans()
        return plans[start:] if count is None else plans[start : start + count]

    def totals(self, cancel: Event | None = None) -> Totals:
        plans = self.record_plans(cancel)
        labels = self.label_count()
        pages = None
        if imposed(self.document.media):
            try:
                pages = len(self.used_slots()) if labels else 0
            except ComposeError:
                pages = None
        return Totals(
            selected=len(plans),
            printing=sum(p.result is Result.PRINT for p in plans),
            zero=sum(p.result is Result.ZERO for p in plans),
            skipped=sum(p.result is Result.SKIP for p in plans),
            labels=labels,
            pages=pages,
            needs_approval=any(p.result is Result.SKIP or p.check is Check.WARNING for p in plans),
            large=labels > LARGE_JOB,
            blocked=self.blocked(),
        )

    @property
    def skipped(self) -> list[int]:
        """Records that do not print because they are invalid: a quantity that is not a
        whole number from 0 to 10,000, an empty required field, or a barcode that cannot be
        encoded (ADR-0025)."""
        return [p.record for p in self.record_plans() if p.result is Result.SKIP]

    def printed_records(self) -> list[int]:
        """Each record that prints, once. A label with counters and no data source prints
        its one record as many times as "numbers". The position in this list gives the
        counter numbers (ADR-0026)."""
        records = [p.record for p in self.record_plans() if p.result is Result.PRINT]
        if self.counted and records:
            records = records[:1] * clamp(self.choices.numbers)
        return records

    def runs(self) -> list[tuple[int, int, int]]:
        """Record, counter position and copies for each distinct output in order."""
        quantities = {p.record: p.quantity for p in self.record_plans()}
        if self.counted:
            quantities = dict.fromkeys(quantities, clamp(self.choices.copies))
        return [(r, p, quantities[r]) for p, r in enumerate(self.printed_records())]

    def label_count(self) -> int:
        """Count labels without allocating a pair for every copy."""
        return sum(copies for _, _, copies in self.runs())

    def plan(self, limit: int | None = None) -> list[tuple[int, int]]:
        """Record and counter position of each label, including every copy."""
        labels = ((r, p) for r, p, copies in self.runs() for _ in range(copies))
        return list(islice(labels, limit))

    def label_records(self) -> list[int]:
        """The record of each printed label."""
        return [r for r, _ in self.plan()]

    def slots(self) -> JobSlots:
        if self.document.media.kind != "sheet":
            return JobSlots()
        return JobSlots(start=self.choices.start)

    def used_slots(self) -> list[list[int]]:
        """The slots of each page. One page with no slots for media that is not imposed.
        Raises ComposeError when the labels do not fit, for example a start slot past the
        sheet."""
        media = self.document.media
        if not imposed(media):
            return [[]]
        return used_slots(media, self.label_count(), self.slots())

    def counter_values(self, position: int, moment: datetime | None = None) -> dict[str, Value]:
        """The counter values of the label at this position among the numbers of the job,
        and the print date and time. `moment` is the job time; all labels of a job share
        it (ADR-0027)."""
        moment = moment or datetime.now()
        values = {v.id: clock_value(v, moment) for v in self.document.variables if v.clock}
        for variable in used_counters(self.document):
            counter = variable.counter
            number = self.first_numbers()[variable.id] + position * counter.step
            values[variable.id] = counter_value(counter, number)
        return values

    def first_numbers(self) -> dict[str, int]:
        """The first number of each counter in the job: the user's choice, or the next
        value from the label's state, read once per job."""
        if self._next is None:
            state = self.state if self.state is not None else LabelState(self.document)
            self._next = state.next_values()
        return {
            v.id: self.choices.first.get(v.id, self._next.get(v.id, v.counter.start))
            for v in used_counters(self.document)
        }

    def numbers_at(self, position: int) -> dict[str, int]:
        """The number of each counter at this position among the numbers of the job."""
        first = self.first_numbers()
        return {v.id: first[v.id] + position * v.counter.step for v in used_counters(self.document)}

    def counter_counts(self) -> dict[str, int]:
        """How many numbers of each counter the job uses: one per printed record."""
        count = len(self.printed_records())
        return {v.id: count for v in used_counters(self.document)}

    def with_first(self, first: Mapping[str, int]) -> Job:
        """The same job with these first numbers, for example those of its reservation."""
        choices = replace(self.choices, first={**self.choices.first, **first})
        return replace(self, choices=choices)

    def scenes(self, scene_for: SceneFor, dpi: float) -> list[Scene]:
        """One scene per printed label, in order, all with the same print time."""
        self.moment = moment = self.moment or datetime.now()
        scenes = []
        for record, position, copies in self.runs():
            scene = scene_for(record, dpi, self.counter_values(position, moment))
            # The print backends read the scene. Only its placement varies by copy.
            scenes.extend([scene] * copies)
        return scenes

    def problems(
        self,
        values_for: ValuesFor,
        scene: Scene,
        profile: Profile | None,
        dpi: float | None,
        checked: Sequence[int] | None = None,
    ) -> list[Problem]:
        """The problems of the job: the printer check of `scene` (when a profile is known)
        in the `checked` slots, missing data, barcodes that cannot be encoded and numbers
        that were printed before."""
        problems = []
        if profile is not None:
            problems += preflight(self.document, scene, profile, checked, dpi)
        printing = sorted(set(self.printed_records()))
        problems += data_problems(self.document, values_for, printing)
        problems += [f.problem for f in self.failures]
        problems += self._quantity_problems()
        problems += self._required_problems()
        problems += self._text_problems()
        problems += self._image_problems()
        used = (self.state if self.state is not None else LabelState(self.document)).used
        problems += reprinted_problems(
            self.document, self.first_numbers(), len(self.printed_records()), used
        )
        return problems

    def _quantity_problems(self) -> list[Problem]:
        """The records that a quantity skips, one problem for each kind of reason."""
        found: dict[str, list[int]] = {}
        for plan in self.record_plans():
            for reason in plan.reasons:
                if reason.code.startswith("quantity-"):
                    found.setdefault(reason.code, []).append(plan.record)
        quantity = self.quantity_field()
        if quantity is None:
            return []
        what = {
            "quantity-unavailable": "has no value",
            "quantity-blank": "is empty",
            "quantity-not-whole": "is not a whole number",
            "quantity-range": f"is not from 0 to {MAX_QUANTITY:,}",
        }
        problems = []
        for code, records in found.items():
            them = "it is" if len(records) == 1 else "they are"
            problems.append(
                Problem(
                    f'The quantity "{quantity.name}" {what[code]} in {record_list(records)}, '
                    f"so {them} skipped."
                )
            )
        return problems

    def _required_problems(self) -> list[Problem]:
        """The records that an empty required field skips, one problem for each field."""
        found: dict[str, list[int]] = {}
        for plan in self.record_plans():
            for reason in plan.reasons:
                if reason.code == "required" and reason.field:
                    found.setdefault(reason.field, []).append(plan.record)
        names = {v.id: v.name for v in self.document.variables}
        driven = self.snapshot is not None and self.snapshot.driven
        problems = []
        for field_id, records in found.items():
            where = f" in {record_list(records)}" if driven else ""
            them = "it is" if len(records) == 1 else "they are"
            text = f'The required field "{names[field_id]}" is empty{where}, so {them} skipped.'
            problems.append(Problem(text))
        return problems

    def _text_problems(self) -> list[Problem]:
        """The text elements that do not fit their box, with the records (#239)."""
        found: dict[tuple[str, str, str], tuple[Reason, list[int]]] = {}
        for plan in self.record_plans():
            for reason in plan.reasons:
                if reason.code in ("text-overflow", "word-too-wide") and reason.element:
                    key = (reason.element, reason.code, reason.message)
                    found.setdefault(key, (reason, []))[1].append(plan.record)
        driven = self.snapshot is not None and self.snapshot.driven
        problems = []
        for (element_id, _code, _message), (reason, records) in found.items():
            where = f" in {record_list(records)}" if driven else ""
            text, _, end = reason.message.rpartition(": ")
            problems.append(Problem(f"{text}{where}. {end[:1].upper()}{end[1:]}", element_id))
        return problems

    def _image_problems(self) -> list[Problem]:
        """The images that records do not have, one problem for each element."""
        found: dict[str, tuple[str, list[int]]] = {}
        for plan in self.record_plans():
            for reason in plan.reasons:
                if reason.code == "image" and reason.element:
                    found.setdefault(reason.element, (reason.message, []))[1].append(plan.record)
        driven = self.snapshot is not None and self.snapshot.driven
        problems = []
        for element_id, (message, records) in found.items():
            if driven:
                example = "For example, " if len(records) > 1 else ""
                where = f" is left out in {record_list(records)}. {example}"
                message = message.replace(" is left out. ", where, 1)
            problems.append(Problem(message, element_id))
        return problems

    def blocked(self) -> str | None:
        """Why the job cannot print at all, or None."""
        broken = expression_problems(self.document)
        if broken:  # ADR-0040
            return broken[0]
        incomplete = self.document.incomplete_lookups()
        if incomplete:  # the records would miss their looked-up values (ADR-0037)
            return incomplete[0]
        unread = self._driving_unread()
        if unread:
            return unread
        too_many = self._too_many_keys()
        if too_many:
            return too_many
        if not self.choices.records:
            return "No records are selected."
        if not self.label_count():
            plans = self.record_plans()
            if plans and all(p.result is Result.ZERO for p in plans):
                return "No label prints: the quantity is 0 in every selected record."
            return "No label can print: every record is skipped."
        return None

    def _driving_unread(self) -> str | None:
        """When the driving source's query takes prompted fields, the records exist only
        after `DataSet.read_driving` ran with the form's current values (#326)."""
        wanted = self.document.driving_inputs()
        if not wanted:
            return None
        names = {v.id: v.name for v in self.document.variables}
        source = self.document.driving()
        read = self.snapshot.driving if self.snapshot is not None else None
        inputs = self.snapshot.inputs if self.snapshot is not None else {}
        missing = [f for f in wanted if not (f in inputs and inputs[f].text.strip())]
        if missing:
            listed = " and ".join(f'"{names[f]}"' for f in missing)
            return f"Enter {listed}: the records come from {'it' if len(missing) == 1 else 'them'}."
        if read is None or not read.matches(inputs):
            return "The records are not read yet for the values in the form."
        if read.status == "failed":
            return f"The records cannot be read: {read.problem}"
        if read.status == "empty":
            given = ", ".join(f'{names[f]} "{v}"' for f, v in read.inputs)
            return f'No records: "{source.name}" has no rows for {given}.'
        return None

    def _too_many_keys(self) -> str | None:
        """A lookup whose query takes field values runs once for each set of values in
        the job: at most KEY_LIMIT times (ADR-0037)."""
        if self.snapshot is None:
            return None
        for source in self.document.sources:
            parameters = field_parameters(source)
            if source.lookup is None or not parameters:
                continue
            keys = set()
            for record in self.choices.records:
                values = self.snapshot.values(record)
                keys.add(
                    tuple(values[p.field].text if p.field in values else "" for p in parameters)
                )
            if len(keys) > KEY_LIMIT:
                return (
                    f'The lookup source "{source.name}" would run its query for {len(keys):,} '
                    f"different values. The limit is {KEY_LIMIT:,}: use a key column instead "
                    "of a parameter, or print fewer records."
                )
        return None


def _text_reason(fit: TextFit) -> Reason:
    name = element_name(fit.table or fit.element)
    name = f"Cell {fit.cell} of {name}" if fit.table is not None else name
    end = CUT_OFF if fit.table is not None else PAST_EDGE
    smallest = fit.element.shrink_min
    even = f" even at {smallest:g} pt" if smallest is not None else ""  # ADR-0047
    if fit.unbreakable:
        message = f"A word in {name} is wider than its box{even}: {end}"
        return Reason("word-too-wide", message, element=fit.element.id)
    return Reason(
        "text-overflow",
        f"{name} does not fit its box{even}: {end}",
        element=fit.element.id,
    )


def expression_problems(document: LabelDocument) -> list[str]:
    """Messages for computed fields and conditions that cannot be used: the label does not
    print until they are fixed (ADR-0040)."""
    messages = []
    for problem in Expressions(document).problems():
        if problem.field is not None:
            where = f'The expression of "{problem.field.name}"'
        else:
            element = document.find(problem.element_id or "")
            name = element_name(element) if element else "an element"
            where = f"The {problem.place} of {name}"
        messages.append(f"{where} has an error: {problem.error}")
    return messages


def _hidden_reasons(document: LabelDocument, hidden: Mapping[str, str]) -> list[Reason]:
    """Elements left out because their condition failed for the record (ADR-0040)."""
    reasons = []
    for element_id, error in hidden.items():
        element = document.find(element_id)
        if error and element is not None:
            message = f"{element_name(element)} is left out: {error}"
            reasons.append(Reason("condition-failed", message, element=element_id))
    return reasons


def _required_reasons(required: Sequence[Variable], values: Mapping[str, Value]) -> list[Reason]:
    """Required fields without a value: the record is skipped (#113). A provisional value is
    not a value of the record."""
    reasons = []
    for variable in required:
        value = values.get(variable.id)
        if value is not None and value.text.strip() and not value.provisional:
            continue
        why = f": {value.problem}" if value is not None and value.problem else "."
        message = f'The required field "{variable.name}" is empty{why}'
        reasons.append(Reason("required", message, variable.id))
    return reasons


def _data_reasons(
    values: Mapping[str, Value],
    used: Sequence[str],
    names: Mapping[str, str],
    computed: Collection[str] = (),
) -> list[Reason]:
    """Provisional and empty values of the fields that the label uses (ADR-0025), and
    computed fields that failed (ADR-0040)."""
    reasons = []
    for variable in used:
        value = values.get(variable)
        if value is None:
            continue
        if value.failed:
            message = f'"{names[variable]}" is empty: {value.problem}'
            reasons.append(Reason("expression-failed", message, variable))
        elif variable in computed:
            continue  # an intended empty value; its inputs are checked on their own
        elif value.provisional:
            why = f": {value.problem}" if value.problem else "."
            message = f'"{names[variable]}" uses its provisional value "{value.text}"{why}'
            reasons.append(Reason("missing-value", message, variable))
        elif value.no_match:  # a lookup found no row: missing data (ADR-0037)
            message = f'"{names[variable]}" is empty: {value.problem}'
            reasons.append(Reason("no-match", message, variable))
        elif not value.text.strip():
            why = f": {value.problem}" if value.problem else "."
            reasons.append(Reason("missing-value", f'"{names[variable]}" is empty{why}', variable))
    return reasons


def plan(
    document: LabelDocument,
    values_for: ValuesFor,
    record_count: int,
    choices: Choices,
    fonts: FontLibrary | None = None,
    fits: TextFitCache | None = None,
    state: LabelState | None = None,
) -> Job:
    """Make a job. A label with counters and no data source prints `choices.numbers`.
    `fits` keeps text measurements between jobs, for example the refreshes of a dialog."""
    snapshot = Snapshot(document, record_count, values_for)
    return plan_snapshot(document, snapshot, choices, fonts, fits, state)


def plan_snapshot(
    document: LabelDocument,
    snapshot: Snapshot,
    choices: Choices,
    fonts: FontLibrary | None = None,
    fits: TextFitCache | None = None,
    state: LabelState | None = None,
) -> Job:
    """Make a job from one data snapshot. `choices.records` are the selected records, for
    example from `selection.selected`. With `fonts`, text that does not fit its box is a
    warning of the records that print (#239)."""
    counted = bool(used_counters(document)) and not snapshot.driven
    failures = barcode_failures(document, snapshot.values, choices.records)
    job = Job(document, choices, counted, failures, snapshot, state, fonts)
    if fits is not None:
        job.fits = fits
    return job


def submit(
    backend: Any,
    queue: str,
    scenes: list[Scene],
    job: Job,
    fonts: FontLibrary,
    title: str,
    profile: Profile,
) -> JobResult:
    """Send the labels to the printer. Blocking: run it off the UI thread. Raises
    PrintError or ComposeError when the job cannot be sent."""
    media = job.document.media
    try:
        return backend.print(queue, scenes, media, fonts, title, profile, slots=job.slots())
    except ImageError as error:  # an image file changed after the check
        raise ComposeError(str(error)) from error
