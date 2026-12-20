"""The print history of a label and reprints (ADR-0036, #236).

The state file keeps, for each accepted job, the values and serial numbers of its labels.
The History view lists the jobs; Reprint sends a job again with those values and no new
numbers. Nothing here imports NiceGUI.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from typing import Any

from freepine.data.dataset import Value
from freepine.document.model import LabelDocument
from freepine.document.serialize import to_json
from freepine.printing import planner
from freepine.printing.check import used_counters
from freepine.printing.planner import Choices, Job
from freepine.printing.profiles import Profile
from freepine.printing.state import JobRecord, Reservation, SeriesStep
from freepine.render.scene import Scene

SceneFor = Callable[[int, float | None, Mapping[str, Value]], Scene]
CHANGED = "The label changed since this job."


def document_hash(document: LabelDocument) -> str:
    """SHA-256 of the canonical `document.json`: tells whether the design changed."""
    return hashlib.sha256(to_json(document).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- what a job keeps


def label_entries(
    job: Job,
    inputs: Mapping[str, Value] | None = None,
    plan: Sequence[tuple[int, int]] | None = None,
) -> list[dict[str, Any]]:
    """The labels of a job for its `job` event: for each run of copies, the record, the
    number of copies, the resolved values and the serial numbers. `plan` is a part of the
    job, for example one label step; `inputs` are that step's own entries."""
    counters = {v.id for v in used_counters(job.document)}
    entries: list[dict[str, Any]] = []
    runs = (
        job.runs()
        if plan is None
        else [(r, p, len(list(copies))) for (r, p), copies in groupby(plan)]
    )
    for record, position, copies in runs:
        values = {**job.snapshot.values(record), **(inputs or {})}
        if inputs and job.snapshot.lookup is not None:  # a step's entry can be a key
            values = dict(job.snapshot.lookup(values))
        values.update(job.counter_values(position, job.moment))
        entries.append(
            {
                "record": record + 1,
                "copies": copies,
                "values": {k: v.text for k, v in values.items() if k not in counters},
                "serials": {k: v.text for k, v in values.items() if k in counters},
            }
        )
    return entries


def job_details(
    document: LabelDocument,
    job: Job,
    queue: str,
    profile: Profile,
    print_job: str,
    labels: list[dict[str, Any]],
) -> dict[str, Any]:
    """What the state file keeps of an accepted job (ADR-0036). `document` is the label
    as it is open: its hash tells a reprint whether the design changed."""
    return {
        "time": datetime.now().isoformat(timespec="seconds"),
        "printer": queue,
        "profile": {"model": profile.printer.model, "driver": profile.printer.driver},
        "print_job": print_job,
        "media": profile.media,
        "document_hash": document_hash(document),
        "records": sorted({entry["record"] for entry in labels}),
        "copies": job.choices.copies,
        "start": job.choices.start,
        "label_count": sum(entry["copies"] for entry in labels),
        "labels": labels,
    }


# ---------------------------------------------------------------- the History view


@dataclass(frozen=True)
class HistoryEntry:
    """One job as the History view lists it."""

    job_id: str
    time: str
    computer: str
    user: str
    printer: str
    records: list[int]  # record numbers, from 1
    numbers: list[Reservation]
    outcome: str  # submitted, voided or unknown
    error: str
    label_count: int
    reprint_of: str | None
    can_reprint: bool  # an accepted job whose labels are stored

    series: SeriesStep | None = None

    @property
    def outcome_text(self) -> str:
        return {"submitted": "Printed", "voided": "Failed"}.get(self.outcome, "Unknown")


def history(jobs: Sequence[JobRecord]) -> list[HistoryEntry]:
    """The jobs for the History view, newest first."""
    entries = []
    for job in reversed(jobs):
        details = job.details or {}
        step = SeriesStep.read(job.reserve)
        entries.append(
            HistoryEntry(
                job_id=job.job_id,
                time=str(details.get("time") or job.reserve.get("time", "")),
                computer=str(job.reserve.get("computer", "")),
                user=str(job.reserve.get("user", "")),
                printer=str(details.get("printer", step.printer if step else "")),
                series=step,
                records=list(details.get("records", [step.record] if step else [])),
                numbers=job.reservations,
                outcome=job.outcome,
                error=str((job.result or {}).get("error", "")),
                label_count=int(details.get("label_count", 0)),
                reprint_of=job.reprint_of,
                can_reprint=job.outcome == "submitted" and bool(details.get("labels")),
            )
        )
    return entries


def history_groups(jobs: Sequence[JobRecord]) -> list[list[HistoryEntry]]:
    """Newest activity first. Only an explicit series ID joins jobs."""
    groups: dict[tuple[str, str], list[HistoryEntry]] = {}
    for entry in history(jobs):
        key = ("series", entry.series.id) if entry.series else ("job", entry.job_id)
        groups.setdefault(key, []).append(entry)
    for group in groups.values():
        if group[0].series:
            group.reverse()
    return list(groups.values())


def series_title(group: Sequence[HistoryEntry]) -> str:
    latest = group[-1]
    total = latest.series.total
    printed = len({e.series.number for e in group if e.outcome == "submitted"})
    failed = sum(e.outcome == "voided" for e in group)
    unknown = sum(e.outcome == "unknown" for e in group)
    parts = ["Series", f"{printed} of {total} printed"]
    if failed:
        parts.append(f"{failed} failed")
    if unknown:
        parts.append(f"{unknown} unknown")
    parts += [latest.printer, latest.time.replace("T", " ")]
    return " · ".join(filter(None, parts))


# ---------------------------------------------------------------- reprint


@dataclass(frozen=True)
class Reprint:
    """A job to send again: each label's record and values, in order."""

    source: JobRecord
    labels: list[tuple[int, dict[str, Value]]]  # (record index, values) per printed label
    changed: bool  # the design differs from the one the job printed

    @property
    def warning(self) -> str | None:
        return CHANGED if self.changed else None

    def scenes(self, scene_for: SceneFor, dpi: float | None) -> list[Scene]:
        """The labels with the stored values. The current design draws them."""
        scenes = []
        for (record, values), copies in groupby(self.labels):
            scene = scene_for(record, dpi, values)
            scenes.extend(scene for _ in copies)
        return scenes

    def job(self, document: LabelDocument) -> Job:
        """A job for the print system: the media and the start slot of the first job."""
        start = int((self.source.details or {}).get("start", 1))
        return planner.plan(document, lambda _r: {}, 0, Choices(records=[0], start=start))


class ReprintError(Exception):
    """The job cannot be printed again. The message is for the user."""


def reprint(document: LabelDocument, job: JobRecord) -> Reprint:
    """The labels of an earlier job, with their stored values and serial numbers. Raises
    ReprintError for a job that did not print or that has no stored labels."""
    details = job.details or {}
    if job.outcome != "submitted":
        raise ReprintError("Only a job that printed can be printed again.")
    if not details.get("labels"):
        raise ReprintError("This job has no stored labels to print again.")
    labels = []
    for entry in details["labels"]:
        values = {
            k: Value(str(text))
            for part in ("values", "serials")
            for k, text in entry.get(part, {}).items()
        }
        labels += [(int(entry["record"]) - 1, values)] * int(entry.get("copies", 1))
    changed = details.get("document_hash") != document_hash(document)
    return Reprint(job, labels, changed)
