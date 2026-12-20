"""The label state file (ADR-0036, #236): counter reservations and the print history,
next to the label in `part-label.olabel-state`.

UTF-8 JSON Lines. Lines are only appended. The first line is a header with the document
ID. Readers ignore a last line that is not complete and event types they do not know.
A writer holds `….olabel-state.lock` (exclusive create) only while it reads the new lines
and appends one event. Nothing here imports NiceGUI.
"""

from __future__ import annotations

import getpass
import json
import os
import socket
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from open_label.document.model import Counter

FORMAT = "open-label-state"
FORMAT_VERSION = 1  # follows the label format rules (ADR-0015, ADR-0016)
LOCK_WAIT = 10.0  # seconds a writer retries a held lock
LOCK_STALE = 60.0  # seconds after which a lock is removed
SUFFIX = "-state"


def state_path(label: str | os.PathLike) -> Path:
    """`part-label.olabel` keeps its state in `part-label.olabel-state`."""
    label = Path(label)
    return label.with_name(label.name + SUFFIX)


class StateError(Exception):
    """The state file cannot be used. The message is for the user."""


class ForeignState(StateError):
    """The state file belongs to another label (another document ID)."""

    def __init__(self, path: Path, found: str, expected: str) -> None:
        super().__init__(
            f"{path.name} belongs to another label (document ID {found}; this label has "
            f"{expected}). Rename the file, or choose Start new history."
        )
        self.path, self.found, self.expected = path, found, expected


class NewerState(StateError):
    def __init__(self, path: Path, version: int) -> None:
        super().__init__(
            f"{path.name} was written by a newer OpenLabel (state format {version}). "
            f"This version reads format {FORMAT_VERSION}. Update OpenLabel to print numbers."
        )
        self.version = version


class LockBusy(StateError):
    def __init__(self, lock: Path, holder: str) -> None:
        super().__init__(
            f"Another program is writing {lock.name.removesuffix('.lock')}"
            f"{f' ({holder})' if holder else ''}. Try again."
        )


@dataclass(frozen=True)
class Reservation:
    """The numbers of one counter in a job: first to last, in steps."""

    variable: str
    first: int
    last: int
    step: int

    def to_json(self) -> dict[str, Any]:
        return {
            "variable": self.variable,
            "first": self.first,
            "last": self.last,
            "step": self.step,
        }


@dataclass
class JobRecord:
    """One job as the history shows it: its reservation, its result and its details."""

    job_id: str
    reserve: dict[str, Any]
    result: dict[str, Any] | None = None
    details: dict[str, Any] | None = None

    @property
    def outcome(self) -> str:
        """`submitted`, `voided`, or `unknown` when the app stopped before the answer."""
        return self.result["outcome"] if self.result else "unknown"

    @property
    def reservations(self) -> list[Reservation]:
        return [
            Reservation(r["variable"], r["first"], r["last"], r["step"])
            for r in self.reserve.get("counters", [])
        ]


@dataclass
class State:
    """What a state file holds, read up to its last complete line."""

    document_id: str | None = None  # None: there is no state file yet
    events: list[dict[str, Any]] = field(default_factory=list)
    skipped: int = 0  # complete lines that could not be read

    def jobs(self) -> list[JobRecord]:
        """The jobs in the order they were reserved."""
        jobs: dict[str, JobRecord] = {}
        for event in self.events:
            kind, job_id = event.get("type"), event.get("job")
            if kind == "reserve" and isinstance(job_id, str):
                jobs[job_id] = JobRecord(job_id, event)
            elif kind == "result" and job_id in jobs:
                jobs[job_id].result = event
            elif kind == "job" and job_id in jobs:
                jobs[job_id].details = event
        return list(jobs.values())

    def next_values(self, counters: Mapping[str, Counter]) -> dict[str, int]:
        """Each counter's next value: the largest of its start, its last `next` event and
        its last reserved number plus the step. Reserved numbers count also when their
        job has no result (ADR-0036)."""
        chosen: dict[str, int] = {}  # the last `next` event of each counter
        reached: dict[str, int] = {}  # past the highest reserved number
        for event in self.events:
            kind = event.get("type")
            if kind == "next" and event.get("variable") in counters:
                chosen[event["variable"]] = int(event["value"])
            elif kind == "reserve":
                for item in event.get("counters", []):
                    variable = item.get("variable")
                    if variable in counters:
                        after = int(item["last"]) + int(item["step"])
                        reached[variable] = max(reached.get(variable, after), after)
        return {
            variable: max(counter.start, chosen.get(variable, 0), reached.get(variable, 0))
            for variable, counter in counters.items()
        }

    def used(self, variable: str) -> list[tuple[int, int, int]]:
        """(first, last, step) of each reservation of a counter, for "printed before"."""
        return [
            (int(i["first"]), int(i["last"]), int(i["step"]))
            for e in self.events
            if e.get("type") == "reserve"
            for i in e.get("counters", [])
            if i.get("variable") == variable
        ]


def _who() -> dict[str, Any]:
    try:
        user = getpass.getuser()
    except (OSError, KeyError):
        user = ""
    return {"computer": socket.gethostname(), "user": user}


class StateFile:
    """The state file of one label. Reads are incremental: each read parses only the
    lines added since the last one."""

    def __init__(
        self,
        label: str | os.PathLike,
        document_id: str,
        *,
        clock: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = state_path(label)
        self.lock = self.path.with_name(self.path.name + ".lock")
        self.document_id = document_id
        self.clock = clock
        self.sleep = sleep
        self._state = State()
        self._offset = 0
        self._identity: tuple[int, int] | None = None
        self._stale_note: str | None = None  # the holder of a stale lock that was removed

    def exists(self) -> bool:
        return self.path.exists()

    def read(self) -> State:
        """The state, with the lines added since the last read. Raises ForeignState or
        NewerState; a missing file gives an empty state."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self._state, self._offset, self._identity = State(), 0, None
            return self._state
        identity = (stat.st_ino, stat.st_dev)
        if identity != self._identity or stat.st_size < self._offset:  # replaced: from the start
            self._state, self._offset, self._identity = State(), 0, identity
        with self.path.open("rb") as file:
            file.seek(self._offset)
            data = file.read()
        complete = data.rfind(b"\n") + 1  # a last line without "\n" is not complete yet
        for line in data[:complete].splitlines():
            self._take(line)
        self._offset += complete
        if self._state.document_id is None and self._offset > 0:
            raise StateError(f"{self.path.name} has no valid header line.")
        return self._state

    def _take(self, line: bytes) -> None:
        state = self._state
        try:
            event = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            event = None
        if not isinstance(event, dict):
            if line.strip():
                state.skipped += 1
            return
        if state.document_id is None:
            if event.get("type") != "header" or event.get("format") != FORMAT:
                raise StateError(f"{self.path.name} is not an OpenLabel state file.")
            version = event.get("format_version")
            if not isinstance(version, int) or version < 1:
                raise StateError(f"{self.path.name} has no valid format version.")
            if version > FORMAT_VERSION:
                raise NewerState(self.path, version)
            if event.get("document_id") != self.document_id:
                raise ForeignState(self.path, str(event.get("document_id")), self.document_id)
            state.document_id = event["document_id"]
            return
        state.events.append(event)

    # ------------------------------------------------------------ writing

    def _take_lock(self) -> None:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                handle = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                try:
                    age = time.time() - self.lock.stat().st_mtime
                except FileNotFoundError:
                    continue  # released meanwhile
                if age > LOCK_STALE:
                    holder = self._holder()
                    self.lock.unlink(missing_ok=True)
                    self._stale_note = holder
                    continue
                if time.monotonic() >= deadline:
                    raise LockBusy(self.lock, self._holder()) from None
                self.sleep(0.1)
                continue
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump({**_who(), "pid": os.getpid(), "time": self.clock().isoformat()}, file)
            return

    def _holder(self) -> str:
        try:
            data = json.loads(self.lock.read_text(encoding="utf-8"))
            return f"{data.get('user', '')} on {data.get('computer', '')}".strip()
        except (OSError, ValueError, AttributeError):
            return ""

    def append(self, event: Mapping[str, Any]) -> State:
        """Take the lock, read the new lines, append one event and flush it to disk, and
        release the lock. Makes the file with its header first. Returns the state with the
        event. Raises StateError."""
        return self.transact(lambda state: [event])

    def transact(self, events_for: Callable[[State], Sequence[Mapping[str, Any]]]) -> State:
        """Like `append`, but the events are made from the state read under the lock: a
        reservation computes its numbers from what other writers have reserved."""
        self._stale_note = None
        try:
            self._take_lock()
        except OSError as error:
            raise StateError(
                f"Cannot write {self.path.name}: {error.strerror or error}."
            ) from error
        try:
            state = self.read()
            lines = []
            if state.document_id is None:
                header = {
                    "type": "header",
                    "format": FORMAT,
                    "format_version": FORMAT_VERSION,
                    "document_id": self.document_id,
                }
                lines.append(header)
            if self._stale_note is not None:
                lines.append(
                    {
                        "type": "note",
                        "time": self.clock().isoformat(),
                        "text": "Removed a stale lock"
                        + (f" of {self._stale_note}" if self._stale_note else "")
                        + ".",
                    }
                )
            lines += events_for(state)
            self._write(lines)
            return self.read()
        except OSError as error:
            raise StateError(
                f"Cannot write {self.path.name}: {error.strerror or error}."
            ) from error
        finally:
            self.lock.unlink(missing_ok=True)

    def _write(self, events: Sequence[Mapping[str, Any]]) -> None:
        text = "".join(
            json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in events
        )
        with self.path.open("ab") as file:
            if file.tell() > 0:
                with self.path.open("rb") as check:
                    check.seek(-1, os.SEEK_END)
                    if check.read(1) != b"\n":  # an earlier write stopped: end its line
                        text = "\n" + text
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())

    # ------------------------------------------------------------ events

    def reserve(
        self,
        counters: Mapping[str, Counter],
        counts: Mapping[str, int],
        first: Mapping[str, int] | None = None,
        job_id: str | None = None,
    ) -> tuple[str, list[Reservation]]:
        """Reserve `counts[variable]` numbers of each counter, before the job is sent. The
        first number is the next value read under the lock, unless the user set one in
        `first`. Returns the job ID and the reservations."""
        job_id = job_id or str(uuid.uuid4())
        made: list[Reservation] = []

        def events(state: State) -> list[dict[str, Any]]:
            made.clear()
            next_values = state.next_values(counters)
            for variable, count in counts.items():
                if count < 1:
                    continue
                step = counters[variable].step
                start = (first or {}).get(variable, next_values[variable])
                made.append(Reservation(variable, start, start + (count - 1) * step, step))
            return [
                {
                    "type": "reserve",
                    "job": job_id,
                    "time": self.clock().isoformat(),
                    **_who(),
                    "counters": [r.to_json() for r in made],
                }
            ]

        self.transact(events)
        return job_id, list(made)

    def result(self, job_id: str, submitted: bool, error: str = "") -> None:
        event: dict[str, Any] = {
            "type": "result",
            "job": job_id,
            "time": self.clock().isoformat(),
            "outcome": "submitted" if submitted else "voided",
        }
        if not submitted:
            event["error"] = error
        self.append(event)

    def job(self, job_id: str, details: Mapping[str, Any]) -> None:
        """The details of an accepted job: printer, profile, media, document hash, records,
        copies, and each label's values and serial numbers."""
        self.append({"type": "job", "job": job_id, **details})

    def test(self, printer: str) -> None:
        self.append({"type": "test", "time": self.clock().isoformat(), "printer": printer})

    def set_next(self, variable: str, value: int) -> None:
        """The user set a counter's next value in the Data panel."""
        self.append(
            {"type": "next", "time": self.clock().isoformat(), "variable": variable, "value": value}
        )

    def start_new_history(self) -> Path:
        """Keep the old file as `….olabel-state.old` and start again: for a state file of
        another label. Returns the old file's new path."""
        old = self.path.with_name(self.path.name + ".old")
        os.replace(self.path, old)
        self._state, self._offset, self._identity = State(), 0, None
        return old
