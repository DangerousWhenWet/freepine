"""Which records a print job prints (ADR-0039): one data snapshot, the selection modes,
record ranges, the filter, and checked rows that survive a reload.

A record is a row of the driving source, by position from 0. The UI shows it + 1. A label
without a driving source has one record, 0. Nothing here imports NiceGUI.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from freepine.data.dataset import READING, WAITING_KEY, DrivingRead, Value
from freepine.document.model import Condition, LabelDocument
from freepine.render.chosen import ImageFiles

RecordId = int
Mode = Literal["all", "current", "ranges", "checked"]


@dataclass
class Snapshot:
    """The records of one read of the data. `revision` goes up at each reload, so that a
    view can tell that record numbers may now mean other rows."""

    document: LabelDocument
    count: int  # rows of the driving source; 0 without one
    values_for: Callable[[RecordId], Mapping[str, Value]]
    revision: int = 0
    # Values from the print form (`FormState.values("job")`): they replace the stored
    # stand-ins of prompted fields in every record.
    inputs: Mapping[str, Value] = field(default_factory=dict)
    # Fills the fields of lookup sources again after the inputs (ADR-0037): a prompted
    # field can be the key of a lookup. `DataSet.lookups`.
    lookup: Callable[[Mapping[str, Value]], Mapping[str, Value]] | None = None
    # The driving source read for the form's values, when its query takes prompted
    # fields (#326): `DataSet.read_driving`. The planner blocks until it is current.
    driving: DrivingRead | None = None
    # The images of the label, to find those that data chooses (ADR-0043)
    images: ImageFiles | None = None
    pending: bool = field(default=False, init=False)
    _cache: dict[RecordId, Mapping[str, Value]] = field(default_factory=dict, repr=False)

    @property
    def driven(self) -> bool:
        """The label has a driving source (ADR-0037)."""
        return self.count > 0

    @property
    def size(self) -> int:
        """The number of records: a label without a driving source has one."""
        return max(self.count, 1)

    def values(self, record: RecordId) -> Mapping[str, Value]:
        """Every field's value for a record, checked or not, selected or not."""
        if record not in self._cache:
            values = self.values_for(record)
            if self.inputs:
                values = {**values, **self.inputs}
                values = self.lookup(values) if self.lookup is not None else values
            # Include rows examined by the filter, even if provisional data excluded them.
            if any(v.problem in (WAITING_KEY, READING) for v in values.values()):
                self.pending = True
            self._cache[record] = values
        return self._cache[record]

    def fingerprint(self, record: RecordId) -> str:
        """A hash of the record's values from sources: the same row after a reload has the
        same fingerprint. Only the driving source's fields count: looked-up values,
        counters and clocks do not identify the row (ADR-0037)."""
        values = self.values(record)
        driving = self.document.driving()
        parts = [
            f"{v.id}\x1f{values[v.id].text}"
            for v in self.document.variables
            if driving is not None and v.source == driving.id and v.id in values
        ]
        return hashlib.sha256("\x1e".join(parts).encode()).hexdigest()[:20]


@dataclass(frozen=True)
class Selection:
    """The user's record choice for one job. `filter` starts as the label's default
    filter (`print.filter`) and narrows every mode."""

    mode: Mode = "all"
    current: RecordId = 0
    ranges: str = ""  # record numbers from 1, for example "3-7, 12"
    checked: Mapping[RecordId, str] = field(default_factory=dict)  # record: fingerprint
    filter: tuple[Condition, ...] = ()


class RangeError(ValueError):
    """Record numbers that cannot be read. `start` and `end` mark the bad part of the
    text, for the view to highlight."""

    def __init__(self, message: str, start: int, end: int) -> None:
        super().__init__(message)
        self.start, self.end = start, end


_PART = re.compile(r"\s*(\d+)\s*(?:[-\u2013]\s*(\d+)\s*)?$")  # hyphen or en dash


def parse_ranges(text: str, count: int) -> list[RecordId]:
    """Record numbers like "3-7, 12" (from 1) as records (from 0), sorted, each once.
    Empty text gives no records. Raises RangeError."""
    records: set[RecordId] = set()
    position = 0
    for part in text.split(","):
        start, end = position, position + len(part)
        position = end + 1
        if not part.strip():
            continue
        match = _PART.match(part)
        if match is None:
            raise RangeError(
                f"{part.strip()!r} is not a record number or a range like 3-7.", start, end
            )
        low = int(match.group(1))
        high = int(match.group(2) or low)
        if low > high:
            raise RangeError(f"The range {low}-{high} goes down: write {high}-{low}.", start, end)
        if low < 1 or high > count:
            there = "There is 1 record." if count == 1 else f"There are {count} records."
            wrong = low if low < 1 else high
            raise RangeError(f"Record {wrong} does not exist. {there}", start, end)
        records.update(range(low - 1, high))
    return sorted(records)


def matches(condition: Condition, value: Value | None) -> bool:
    """A condition on a field's value as text, after its format, without letter case and
    without spaces at the ends (ADR-0039)."""
    text = (value.text if value is not None else "").strip().casefold()
    wanted = condition.value.strip().casefold()
    match condition.op:
        case "equals":
            return text == wanted
        case "not_equals":
            return text != wanted
        case "contains":
            return wanted in text
        case "empty":
            return not text
        case "not_empty":
            return bool(text)
    raise AssertionError(condition.op)


def selected(selection: Selection, snapshot: Snapshot) -> list[RecordId]:
    """The selected records in record order, each once, after the filter. Raises
    RangeError for ranges that cannot be read."""
    size = snapshot.size
    if selection.mode == "all":
        records: Sequence[RecordId] = range(size)
    elif selection.mode == "current":
        records = [selection.current] if 0 <= selection.current < size else []
    elif selection.mode == "ranges":
        records = parse_ranges(selection.ranges, size)
    else:
        records = sorted(r for r in selection.checked if 0 <= r < size)
    if not selection.filter:
        return list(records)
    return [
        r
        for r in records
        if all(matches(c, snapshot.values(r).get(c.field)) for c in selection.filter)
    ]


def checked(snapshot: Snapshot, records: Sequence[RecordId]) -> dict[RecordId, str]:
    """Checked rows as the selection keeps them: each with its fingerprint."""
    return {r: snapshot.fingerprint(r) for r in records}


def rechecked(old: Mapping[RecordId, str], snapshot: Snapshot) -> tuple[dict[RecordId, str], int]:
    """Checked rows after a reload, and how many could no longer be matched. A row stays
    checked where it was if its values did not change; otherwise the first unused row
    with the same values takes its place, so that duplicates map one to one."""
    kept: dict[RecordId, str] = {}
    moved: list[str] = []
    for record, print_ in old.items():
        if 0 <= record < snapshot.size and snapshot.fingerprint(record) == print_:
            kept[record] = print_
        else:
            moved.append(print_)
    lost = 0
    if moved:
        free: dict[str, list[RecordId]] = {}
        for record in range(snapshot.size):
            if record not in kept:
                free.setdefault(snapshot.fingerprint(record), []).append(record)
        for print_ in moved:
            rows = free.get(print_)
            if rows:
                kept[rows.pop(0)] = print_
            else:
                lost += 1
    return dict(sorted(kept.items())), lost
