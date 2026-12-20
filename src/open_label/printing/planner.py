"""The print job planner (ADR-0039, #235): from the label, its data and the user's choices
to the labels of a job. It selects the records, works out the copies, gives each label
its counter numbers, resolves the values with one job time (ADR-0027), checks the job and
submits it.

It does not import NiceGUI. The print dialog uses it now; operator mode and the command
line will use it too, so that all print the same labels for the same choices.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from open_label.data.dataset import Value
from open_label.data.formats import clock_text
from open_label.document.model import LabelDocument
from open_label.printing.check import (
    BarcodeFailure,
    Problem,
    barcode_failures,
    data_problems,
    preflight,
    reprinted_problems,
    used_counters,
)
from open_label.printing.compose import JobSlots, imposed, used_slots
from open_label.printing.jobs import JobResult
from open_label.printing.profiles import Profile
from open_label.render.scene import Scene
from open_label.text.fonts import FontLibrary

MAX_COPIES = 999

# scene_for(record, dpi, counter and clock values): the label of one record.
SceneFor = Callable[[int, float | None, Mapping[str, Value]], Scene]
ValuesFor = Callable[[int], Mapping[str, Value]]


def select(all_records: bool, count: int, current: int) -> list[int]:
    """The chosen records, each once: all, or the one that the editor shows."""
    return list(range(count)) if all_records and count > 1 else [current]


def clamp(value: float | None, low: int = 1, high: int = MAX_COPIES) -> int:
    """A whole number from a number field, kept in range. An empty field gives `low`."""
    return max(low, min(high, int(value or low)))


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

    @property
    def skipped(self) -> list[int]:
        """Records with a barcode that cannot be encoded: they do not print (ADR-0025)."""
        return sorted({r for f in self.failures for r in f.records})

    def printed_records(self) -> list[int]:
        """Each record that prints, once. A label with counters and no data source prints
        its one record as many times as "numbers". The position in this list gives the
        counter numbers (ADR-0026)."""
        skipped = set(self.skipped)
        records = [r for r in self.choices.records if r not in skipped]
        if self.counted and records:
            records = records[:1] * clamp(self.choices.numbers)
        return records

    def plan(self) -> list[tuple[int, int]]:
        """(record, position) of each printed label: copies repeat each in turn, with the
        same counter numbers."""
        copies = clamp(self.choices.copies)
        return [(r, p) for p, r in enumerate(self.printed_records()) for _ in range(copies)]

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
        return used_slots(media, len(self.plan()), self.slots())

    def counter_values(self, position: int, moment: datetime | None = None) -> dict[str, Value]:
        """The counter values of the label at this position among the numbers of the job,
        and the print date and time. `moment` is the job time; all labels of a job share
        it (ADR-0027)."""
        moment = moment or datetime.now()
        values = {
            v.id: Value(clock_text(v.clock, v.format, moment))
            for v in self.document.variables
            if v.clock is not None
        }
        for variable in used_counters(self.document):
            counter = variable.counter
            number = self.choices.first.get(variable.id, counter.next) + position * counter.step
            values[variable.id] = Value(counter.text(number))
        return values

    def counter_advances(self) -> dict[str, int]:
        """Each counter's next value after the job: past its numbers, never lower than
        before (ADR-0026)."""
        count = len(self.printed_records())
        advanced = {}
        for variable in used_counters(self.document):
            counter = variable.counter
            last_next = self.choices.first.get(variable.id, counter.next) + count * counter.step
            advanced[variable.id] = max(counter.next, last_next)
        return advanced

    def scenes(self, scene_for: SceneFor, dpi: float) -> list[Scene]:
        """One scene per printed label, in order, all with the same print time."""
        moment = datetime.now()
        return [scene_for(r, dpi, self.counter_values(p, moment)) for r, p in self.plan()]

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
        problems += data_problems(self.document, values_for, self.choices.records)
        problems += [f.problem for f in self.failures]
        problems += reprinted_problems(
            self.document, self.choices.first, len(self.printed_records())
        )
        return problems

    def blocked(self) -> str | None:
        """Why the job cannot print at all, or None."""
        if not self.plan():
            return "No label can print: every record is skipped."
        return None


def plan(
    document: LabelDocument, values_for: ValuesFor, record_count: int, choices: Choices
) -> Job:
    """Make a job. A label with counters and no data source prints `choices.numbers`."""
    counted = bool(used_counters(document)) and record_count == 0
    failures = barcode_failures(document, values_for, choices.records)
    return Job(document, choices, counted, failures)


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
    return backend.print(queue, scenes, media, fonts, title, profile, slots=job.slots())
