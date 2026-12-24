"""The checks of `freepine validate` (#243): preflight for every record of a label, as data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from freepine.headless import CommandError, HeadlessLabel
from freepine.printing.check import (
    barcode_problems,
    missing_font_problems,
    preflight,
    record_list,
    reprinted_problems,
)
from freepine.printing.planner import Job, Result
from freepine.printing.profiles import Profile

Severity = Literal["error", "warning"]


@dataclass
class Finding:
    """One problem, with all the records that have it."""

    severity: Severity
    code: str  # stable, for scripts
    message: str
    records: list[int] = field(default_factory=list)  # from 0; empty: not about a record
    element: str | None = None
    field: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "records": [r + 1 for r in self.records],
            "element": self.element,
            "field": self.field,
        }

    def text(self) -> str:
        where = f" ({record_list(self.records)})" if self.records else ""
        return f"{self.severity}: {self.message}{where}"


@dataclass
class Report:
    file: str
    records: int = 0  # records that were checked
    printing: int = 0  # records that can print
    findings: list[Finding] = field(default_factory=list)
    _index: dict[tuple, Finding] = field(default_factory=dict, repr=False)

    @property
    def status(self) -> Literal["clean", "warnings", "errors"]:
        if any(f.severity == "error" for f in self.findings):
            return "errors"
        return "warnings" if self.findings else "clean"

    def add(
        self,
        severity: Severity,
        code: str,
        message: str,
        record: int | None = None,
        element: str | None = None,
        field: str | None = None,
    ) -> None:
        """Add a problem, or add the record to the same problem of another record. The
        records come in order."""
        key = (severity, code, message, element, field)
        found = self._index.get(key)
        if found is None:
            found = self._index[key] = Finding(severity, code, message, [], element, field)
            self.findings.append(found)
        if record is not None and found.records[-1:] != [record]:
            found.records.append(record)

    def to_json(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "status": self.status,
            "records": self.records,
            "printing": self.printing,
            "problems": [f.to_json() for f in self.findings],
        }


def failed(file: str, message: str) -> Report:
    """The report of a label that could not be checked."""
    report = Report(file)
    report.add("error", "not-checked", message)
    return report


def check(
    label: HeadlessLabel, file: str, records: str | None, profile: Profile | None, dpi: float
) -> Report:
    """Check each record as the Print dialog does. A record that does not print is an error.
    What needs "Print anyway" is a warning. Raises CommandError when nothing can be checked."""
    return check_job(label, label.job(records, one_value=True), file, profile, dpi)


def check_job(
    label: HeadlessLabel,
    job: Job,
    file: str,
    profile: Profile | None,
    dpi: float,
    slots: list[int] | None = None,
) -> Report:
    """The checks of `check` for a job that is ready. The printable area is checked in these
    slots of a sheet, or in all."""
    report = Report(file)
    driven = job.snapshot is not None and job.snapshot.driven
    blocked = job.blocked()
    plans = job.record_plans()
    report.records = len(plans)
    report.printing = sum(p.result is Result.PRINT for p in plans)
    for plan in plans:
        for reason in plan.reasons:
            severity: Severity = "error" if reason.skips else "warning"
            record = plan.record if driven else None
            report.add(severity, reason.code, reason.message, record, reason.element, reason.field)
    if blocked and not any(f.severity == "error" for f in report.findings):
        report.add("error", "blocked", blocked)
    for message in label.general_warnings():
        report.add("warning", "source", message)
    if blocked:
        return report
    try:
        scenes = label.scenes(job, dpi)
    except CommandError as error:
        report.add("error", "print-history", str(error))
        return report
    for problem in reprinted_problems(
        label.document, job.first_numbers(), len(job.printed_records()), label.state.used
    ):
        report.add("warning", "numbers-used", problem.message)
    for record, scene in scenes:
        # The printer check includes the fonts and the barcodes.
        problems = (
            preflight(label.document, scene, profile, slots, dpi)
            if profile is not None
            else missing_font_problems(label.document, scene)
            + barcode_problems(label.document, scene, dpi)
        )
        for problem in problems:
            number = record if driven else None
            report.add("warning", "preflight", problem.message, number, problem.element_id)
    return report
