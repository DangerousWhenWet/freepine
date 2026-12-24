"""Print a label without the Print dialog: `freepine print` (#244).

The order is that of the dialog (ADR-0036): check, reserve the numbers, send the job, and
write the answer of the print system to the state file.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal

from freepine.headless import CommandError, HeadlessLabel
from freepine.printing import jobs, planner
from freepine.printing.check import used_counters
from freepine.printing.compose import ComposeError, imposed
from freepine.printing.cups import NoAnswer, PrintError
from freepine.printing.history import job_details, label_entries
from freepine.printing.planner import LARGE_JOB, Job
from freepine.printing.profiles import ProfileError, ProfileStore
from freepine.printing.state import SOFT_PROBLEMS, StateError
from freepine.validation import Report, check_job

Outcome = Literal["sent", "dry-run", "stopped", "failed", "unknown"]


@dataclass
class Printout:
    """What happened, for the output of the command."""

    report: Report
    printer: str
    outcome: Outcome = "failed"
    labels: int = 0
    pages: int | None = None  # sheets, or rows of a roll; None for tape
    print_job: str | None = None  # the job ID of the print system
    history_job: str | None = None  # the job ID in the print history of the label
    numbers: dict[str, dict[str, str]] = field(default_factory=dict)
    error: str | None = None
    notes: list[str] = field(default_factory=list)  # after the job was sent

    def to_json(self) -> dict[str, Any]:
        checked = self.report.to_json()
        return {
            "file": checked["file"],
            "status": self.outcome,
            "printer": self.printer,
            "labels": self.labels,
            "pages": self.pages,
            "print_job": self.print_job,
            "history_job": self.history_job,
            "numbers": self.numbers,
            "error": self.error,
            "records": checked["records"],
            "printing": checked["printing"],
            "problems": checked["problems"],
        }


def print_label(
    label: HeadlessLabel, job: Job, file: str, queue: str, anyway: bool, dry_run: bool
) -> Printout:
    """Check a job and send it. `anyway`: also when the dialog would ask for Print anyway.
    Raises CommandError when the job could not be checked."""
    backend = jobs.make_backend()
    if backend.unavailable:
        raise CommandError(backend.unavailable)
    printer = next((p for p in backend.printers() if p.queue == queue), None)
    if printer is None:
        known = ", ".join(p.queue for p in backend.printers()) or "none"
        raise CommandError(f"There is no printer {queue!r}. Printers of this computer: {known}.")
    media = label.document.media
    try:
        profile = backend.profile(queue, media, ProfileStore())
    except ProfileError as error:
        raise CommandError(str(error)) from error
    dpi = backend.resolution(queue)
    problem = label.state.problem()
    if problem is not None and problem[0] not in SOFT_PROBLEMS:
        raise CommandError(problem[1])  # the job could not be recorded

    pages: list[list[int]] | None = None
    if imposed(media) and not job.blocked():
        try:
            pages = job.used_slots()
        except ComposeError as error:
            raise CommandError(str(error)) from error
    slots = sorted({n for page in pages for n in page}) if pages else None
    report = check_job(label, job, file, profile, dpi, slots)
    result = Printout(report, queue)
    if job.blocked():
        result.error = "Nothing was printed."
        return result
    result.labels = job.label_count()
    result.pages = len(pages) if pages is not None else None
    if not printer.accepting:
        report.add("error", "printer", f"{queue} does not accept jobs. {printer.message}".strip())
        result.error = "Nothing was printed."
        return result
    if printer.state == "stopped":
        report.add("warning", "printer", f"{queue} is stopped. {printer.message}".strip())
    if (message := backend.media_problem(queue, media)) is not None:
        report.add("warning", "printer", message)
    if result.labels > LARGE_JOB:
        report.add("warning", "large-job", f"The job has {result.labels:,} labels.")
    if report.findings and not anyway:
        result.outcome = "stopped"
        return result
    if dry_run:
        result.numbers = _numbers(job)
        result.outcome = "dry-run"
        return result
    _send(label, job, backend, profile, dpi, result)
    return result


def _numbers(job: Job) -> dict[str, dict[str, str]]:
    """The first and the last number of each counter in the job, as they print."""
    count = len(job.printed_records())
    first, last = job.numbers_at(0), job.numbers_at(count - 1)
    return {
        v.name: {"first": v.counter.text(first[v.id]), "last": v.counter.text(last[v.id])}
        for v in used_counters(job.document)
    }


def _send(
    label: HeadlessLabel, job: Job, backend: Any, profile: Any, dpi: float, result: Printout
) -> None:
    queue, state = result.printer, label.state
    try:
        counts = {k: n for k, n in job.counter_counts().items() if n > 0}
        history_job, made = state.reserve(counts)
    except (StateError, OSError) as error:
        raise CommandError(f"Nothing was printed. {error}") from error
    result.history_job = history_job
    # Another computer can have printed since the check: use the reserved numbers.
    job = job.with_first({r.variable: r.first for r in made})
    result.numbers = _numbers(job)
    try:
        scenes = job.scenes(partial(label.scene, job), dpi)
        sent = planner.submit(backend, queue, scenes, job, label.fonts, label.path.stem, profile)
    except (PrintError, ComposeError, OSError) as error:
        result.error = str(error)
        answered = not isinstance(error, NoAnswer)
        result.outcome = "failed" if answered else "unknown"
        _record(
            result, partial(state.finish, history_job, False if answered else None, result.error)
        )
        return
    result.outcome, result.print_job = "sent", sent.job_id
    details = job_details(label.saved, job, queue, profile, sent.job_id, label_entries(job))
    _record(result, partial(state.finish, history_job, True, details=details))


def _record(result: Printout, write: Callable[[], None]) -> None:
    """The labels are sent, or not: a history that cannot be written does not change that."""
    try:
        write()
    except (StateError, OSError) as error:
        result.notes.append(f"The print history cannot be written: {error}")
