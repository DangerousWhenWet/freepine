"""The label state file (ADR-0036, #236): counter reservations and the print history,
next to the label in `part-label.fpine-state`.

UTF-8 JSON Lines. Lines are only appended. The first line is a header with the document
ID. Readers ignore a last line that is not complete and event types they do not know.
A writer holds `….fpine-state.lock` (exclusive create) only while it reads the new lines
and appends one event. Nothing here imports NiceGUI.
"""

from __future__ import annotations

import contextlib
import getpass
import json
import os
import socket
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from freepine.document.model import Counter, LabelDocument

FORMAT = "freepine-state"
FORMAT_VERSION = 1  # follows the label format rules (ADR-0015, ADR-0016)
LOCK_WAIT = 10.0  # seconds a writer retries a held lock
LOCK_STALE = 60.0  # seconds after which a lock is removed
LOCK_WATCH = 2.0  # seconds that a lock must stay the same before it is removed
LOCK_TRIES = 3  # times that a writer starts again after it lost its lock
# Problems of `LabelState.problem` that need Print anyway. The others stop printing.
SOFT_PROBLEMS = ("missing", "damaged")
SUFFIX = "-state"
# Windows refuses to create or delete a file for a moment while another process still has
# it open, for example a lock that was just released (#394).
RETRY_REFUSED = os.name == "nt"
DURABLE = True  # flush each write to the disk; tests turn it off: they need no durability


def state_path(label: str | os.PathLike) -> Path:
    """`part-label.fpine` keeps its state in `part-label.fpine-state`."""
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
            f"{path.name} was written by a newer Freepine (state format {version}). "
            f"This version reads format {FORMAT_VERSION}. Update Freepine to print numbers."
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


@dataclass(frozen=True)
class SeriesStep:
    """One attempted label, saved before submission so failures stay in the series."""

    id: str
    number: int
    total: int
    record: int
    copy: int
    printer: str

    @classmethod
    def read(cls, reserve: Mapping[str, Any]) -> SeriesStep | None:
        raw = reserve.get("series")
        if not isinstance(raw, dict):
            return None
        try:
            step = cls(**raw)
        except TypeError:
            return None
        if not isinstance(step.id, str) or not step.id or not isinstance(step.printer, str):
            return None
        if any(
            type(n) is not int or n < 1 for n in (step.number, step.total, step.record, step.copy)
        ):
            return None
        return step if step.number <= step.total else None


@dataclass
class JobRecord:
    """One job as the history shows it: its reservation, its result and its details."""

    job_id: str
    reserve: dict[str, Any]
    result: dict[str, Any] | None = None
    details: dict[str, Any] | None = None

    @property
    def outcome(self) -> str:
        """`submitted`, `voided`, or `unknown` when there was no answer, or when the app
        stopped before the answer."""
        return self.result["outcome"] if self.result else "unknown"

    @property
    def reservations(self) -> list[Reservation]:
        return [
            Reservation(r["variable"], r["first"], r["last"], r["step"])
            for r in self.reserve.get("counters", [])
        ]

    @property
    def reprint_of(self) -> str | None:
        """The job ID of the job that this one printed again, or None."""
        return self.reserve.get("reprint_of")


@dataclass
class State:
    """What a state file holds, read up to its last complete line."""

    document_id: str | None = None  # None: there is no state file yet
    events: list[dict[str, Any]] = field(default_factory=list)
    skipped: int = 0  # complete lines that could not be read
    noted: int = 0  # of these, the lines that a later note explains

    @property
    def damaged(self) -> int:
        """Lines that cannot be read and that the user has not been warned about."""
        return max(0, self.skipped - self.noted)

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


def _whole(value: Any) -> bool:
    return type(value) is int


def _readable(event: Any) -> bool:
    """Whether an event has the fields that Freepine reads. Unknown types are fine."""
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        return False
    match event["type"]:
        case "reserve":
            items = event.get("counters", [])
            return (
                isinstance(event.get("job"), str)
                and isinstance(items, list)
                and all(
                    isinstance(i, dict)
                    and isinstance(i.get("variable"), str)
                    and all(_whole(i.get(k)) for k in ("first", "last", "step"))
                    for i in items
                )
            )
        case "next":
            return isinstance(event.get("variable"), str) and _whole(event.get("value"))
        case "result":
            return isinstance(event.get("job"), str) and isinstance(event.get("outcome"), str)
        case "job":
            return isinstance(event.get("job"), str)
    return True


def _seeds(
    state: State, counters: Mapping[str, Counter], seed: Mapping[str, int] | None
) -> list[dict[str, Any]]:
    """`next` events for values from before the state file, when it is being made."""
    if state.document_id is not None or not seed:
        return []
    return [
        {"type": "next", "variable": variable, "value": value, "note": "from before the state file"}
        for variable, value in seed.items()
        if variable in counters and value > counters[variable].start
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
        self._token = ""  # of the lock that this writer made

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
        except OSError as error:
            raise StateError(f"Cannot read {self.path.name}: {error.strerror or error}.") from error
        identity = (stat.st_ino, stat.st_dev)
        if identity != self._identity or stat.st_size < self._offset:  # replaced: from the start
            self._state, self._offset, self._identity = State(), 0, identity
        try:
            with self.path.open("rb") as file:
                file.seek(self._offset)
                data = file.read()
        except OSError as error:
            raise StateError(f"Cannot read {self.path.name}: {error.strerror or error}.") from error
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
        if state.document_id is None:
            if (
                not isinstance(event, dict)
                or event.get("type") != "header"
                or event.get("format") != FORMAT
            ):
                raise StateError(f"{self.path.name} is not a Freepine state file.")
            version = event.get("format_version")
            if not isinstance(version, int) or version < 1:
                raise StateError(f"{self.path.name} has no valid format version.")
            if version > FORMAT_VERSION:
                raise NewerState(self.path, version)
            if event.get("document_id") != self.document_id:
                raise ForeignState(self.path, str(event.get("document_id")), self.document_id)
            state.document_id = event["document_id"]
            return
        if not _readable(event):
            state.skipped += 1 if line.strip() else 0
            return
        if event["type"] == "note" and _whole(event.get("skipped")):
            state.noted += event["skipped"]
        state.events.append(event)

    # ------------------------------------------------------------ writing

    def _take_lock(self) -> None:
        deadline = time.monotonic() + LOCK_WAIT
        seen: tuple[int, ...] | None = None  # the lock that this writer waits for
        since = 0.0
        while True:
            try:
                handle = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except PermissionError:
                if not RETRY_REFUSED or time.monotonic() >= deadline:
                    raise
                self.sleep(0.1)
                continue
            except FileExistsError:
                try:
                    stat = self.lock.stat()
                except FileNotFoundError:
                    continue  # released meanwhile
                except PermissionError:
                    if not RETRY_REFUSED or time.monotonic() >= deadline:
                        raise
                    self.sleep(0.1)
                    continue
                found = (stat.st_mtime_ns, stat.st_ino, stat.st_size)
                if found != seen:
                    seen, since = found, time.monotonic()
                elif time.monotonic() - since >= LOCK_WATCH and self._is_stale(stat):
                    if self._remove_stale():
                        continue
                    seen = None  # another writer was faster
                if time.monotonic() >= deadline:
                    raise LockBusy(self.lock, self._holder()) from None
                self.sleep(0.1)
                continue
            self._token = uuid.uuid4().hex
            holder = {
                **_who(),
                "pid": os.getpid(),
                "time": self.clock().isoformat(),
                "token": self._token,
            }
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as file:
                    json.dump(holder, file)
            except BaseException:  # for example a full disk: do not leave the lock
                with contextlib.suppress(OSError):
                    self.lock.unlink(missing_ok=True)
                raise
            return

    def _is_stale(self, lock: os.stat_result) -> bool:
        """Whether a lock is so old that its writer has stopped. The age is the difference to
        a new file in the same folder: a file server sets both times, so the clock of this
        computer does not matter (#405)."""
        probe = self.lock.with_name(f"{self.lock.name}.{uuid.uuid4().hex}")
        try:
            probe.write_bytes(b"0")
            now = probe.stat().st_mtime
        except OSError:
            return False  # keep waiting
        finally:
            self._delete(probe)
        return abs(now - lock.st_mtime) > LOCK_STALE

    def _remove_stale(self) -> bool:
        """Remove the lock of a writer that stopped. Only one of the writers that wait can
        rename it, so nobody deletes a lock that is new by then without noticing: its owner
        checks its token before it writes."""
        aside = self.lock.with_name(f"{self.lock.name}.{uuid.uuid4().hex}")
        holder = self._holder()
        try:
            before = self.lock.read_bytes()
            os.rename(self.lock, aside)
        except OSError:
            return False
        try:
            stale = aside.read_bytes() == before
        except OSError:
            stale = False
        self._delete(aside)
        if stale:
            self._stale_note = holder
        return stale

    def _delete(self, file: Path) -> None:
        """Delete a file that only this writer uses. On Windows, another program, such as a
        virus scanner, can have it open for a moment."""
        for _ in range(20):
            try:
                file.unlink(missing_ok=True)
                return
            except OSError:
                self.sleep(0.05)

    def _owns_lock(self) -> bool:
        """Whether the lock is still the one that this writer made."""
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                return json.loads(self.lock.read_text(encoding="utf-8"))["token"] == self._token
            except PermissionError:
                if not RETRY_REFUSED or time.monotonic() >= deadline:
                    return False
                self.sleep(0.1)
            except (OSError, ValueError, KeyError, TypeError):
                return False

    def _release_lock(self) -> None:
        deadline = time.monotonic() + LOCK_WAIT
        while self._owns_lock():
            try:
                self.lock.unlink(missing_ok=True)
                return
            except PermissionError:
                if not RETRY_REFUSED or time.monotonic() >= deadline:
                    raise
                self.sleep(0.1)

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
            for _ in range(LOCK_TRIES):
                self._take_lock()
                try:
                    state = self.read()
                    lines = self._preface(state)
                    lines += events_for(state)
                    if self._owns_lock():  # not after this computer slept (#405)
                        self._write(lines)
                        return self.read()
                finally:
                    self._release_lock()
            raise LockBusy(self.lock, self._holder())
        except OSError as error:
            raise StateError(
                f"Cannot write {self.path.name}: {error.strerror or error}."
            ) from error

    def _preface(self, state: State) -> list[Mapping[str, Any]]:
        """The header of a new file, and a note about a lock that was removed."""
        lines: list[Mapping[str, Any]] = []
        if state.document_id is None:
            lines.append(
                {
                    "type": "header",
                    "format": FORMAT,
                    "format_version": FORMAT_VERSION,
                    "document_id": self.document_id,
                }
            )
        if self._stale_note is not None:
            of = f" of {self._stale_note}" if self._stale_note else ""
            lines.append(self._note(f"Removed a stale lock{of}."))
        return lines

    def _note(self, text: str, **more: Any) -> dict[str, Any]:
        return {"type": "note", "time": self.clock().isoformat(), "text": text, **more}

    def _write(self, events: Sequence[Mapping[str, Any]]) -> None:
        def lines(events: Sequence[Mapping[str, Any]]) -> str:
            return "".join(
                json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in events
            )

        text = lines(events)
        with self.path.open("ab") as file:
            if file.tell() > 0:
                with self.path.open("rb") as check:
                    check.seek(-1, os.SEEK_END)
                    if check.read(1) != b"\n":
                        # An earlier write stopped, so its job was not sent. End its line: it
                        # is harmless, and the note says so (#406).
                        note = self._note("Ended a line that was not complete.", skipped=1)
                        text = "\n" + lines([note]) + text
            file.write(text.encode("utf-8"))
            file.flush()
            if DURABLE:
                os.fsync(file.fileno())

    # ------------------------------------------------------------ events

    def reserve(
        self,
        counters: Mapping[str, Counter],
        counts: Mapping[str, int],
        first: Mapping[str, int] | None = None,
        job_id: str | None = None,
        seed: Mapping[str, int] | None = None,
        reprint_of: str | None = None,
        series: SeriesStep | None = None,
    ) -> tuple[str, list[Reservation]]:
        """Reserve `counts[variable]` numbers of each counter, before the job is sent. The
        first number is the next value read under the lock, unless the user set one in
        `first`. `seed` holds next values from before the file existed (an old label's
        stored next value, or the counters of an unsaved label): when this write makes the
        file, they become `next` events first. Returns the job ID and the reservations.

        The reservation is read back: when another writer reserved the same numbers just
        before it, in spite of the lock, this one reserves again (#405)."""
        job_id = job_id or str(uuid.uuid4())
        made: list[Reservation] = []
        known = 0  # events that the numbers were computed from

        def events(state: State) -> list[dict[str, Any]]:
            nonlocal known
            known = len(state.events)
            made.clear()
            damaged = state.damaged
            seeds = _seeds(state, counters, seed)
            if seeds:
                state = State(state.document_id, [*state.events, *seeds])
            next_values = state.next_values(counters)
            for variable, count in counts.items():
                if count < 1:
                    continue
                step = counters[variable].step
                start = (first or {}).get(variable, next_values[variable])
                made.append(Reservation(variable, start, start + (count - 1) * step, step))
            warned = f"Printed after a warning about damaged lines: {damaged}."
            return [
                *seeds,
                *([self._note(warned, skipped=damaged)] if made and damaged else []),
                {
                    "type": "reserve",
                    "job": job_id,
                    "time": self.clock().isoformat(),
                    **_who(),
                    "counters": [r.to_json() for r in made],
                    **({"reprint_of": reprint_of} if reprint_of else {}),
                    **({"series": asdict(series)} if series else {}),
                },
            ]

        for _ in range(LOCK_TRIES):
            added = self.transact(events).events[known:]
            ours = next(
                (n for n, e in enumerate(added) if e["type"] == "reserve" and e["job"] == job_id),
                None,
            )
            if ours is None:
                raise StateError(f"The numbers could not be saved in {self.path.name}. Try again.")
            others = [e for e in added[:ours] if e["type"] == "reserve"]
            taken = any(
                i["variable"] == r.variable and i["first"] <= r.last and r.first <= i["last"]
                for e in others
                for i in e.get("counters", [])
                for r in made
            )
            if not taken:
                return job_id, list(made)
            if first:  # chosen by the user: do not print other numbers without a question
                break
        raise StateError("Another program just used the same numbers. Check the first number.")

    def result(self, job_id: str, submitted: bool | None, error: str = "") -> None:
        self.append(self.result_event(job_id, submitted, error))

    def result_event(self, job_id: str, submitted: bool | None, error: str = "") -> dict[str, Any]:
        """`submitted`: None when the print system gave no answer, so the job may print."""
        event: dict[str, Any] = {
            "type": "result",
            "job": job_id,
            "time": self.clock().isoformat(),
            "outcome": {True: "submitted", False: "voided", None: "unknown"}[submitted],
        }
        if not submitted:
            event["error"] = error
        return event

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
        """Keep the old file as `….fpine-state.old` and start again: for a state file of
        another label. Returns the old file's new path."""
        old = self.path.with_name(self.path.name + ".old")
        os.replace(self.path, old)
        self._state, self._offset, self._identity = State(), 0, None
        return old


# ---------------------------------------------------------------- one open label


def _counters(document: LabelDocument) -> dict[str, Counter]:
    return {v.id: v.counter for v in document.variables if v.counter is not None}


class LabelState:
    """The counters and history of one open label: from its state file when the label is
    saved, in memory when it is not (ADR-0026, ADR-0036). The print dialog, operator mode
    and the command line use it."""

    def __init__(
        self,
        document: LabelDocument,
        label: str | os.PathLike | None = None,
        id_saved: bool = True,
        **options: Any,
    ) -> None:
        self.document = document
        self.memory: dict[str, int] = {}  # next values of an unsaved label
        self._options = options
        self.file: StateFile | None = None
        self.id_saved = id_saved
        self.moved(label, id_saved)

    def moved(self, label: str | os.PathLike | None, id_saved: bool = True) -> None:
        """The label was saved, perhaps under a new name or with a new ID (Save As). The
        values in memory stay as seeds until the state file is made."""
        self.id_saved = id_saved
        same = (
            self.file is not None
            and label is not None
            and state_path(label) == self.file.path
            and self.file.document_id == self.document.document_id
        )
        if not same:
            self.file = (
                StateFile(label, self.document.document_id, **self._options)
                if label is not None
                else None
            )

    def _seed(self) -> dict[str, int]:
        """Next values from before the state file: an old label's stored value, or the
        counters printed while the label was not saved."""
        seed = {}
        for variable, counter in _counters(self.document).items():
            value = max(counter.next or 0, self.memory.get(variable, 0))
            if value > counter.start:
                seed[variable] = value
        return seed

    def read(self) -> State:
        """The state file's contents. Raises StateError."""
        assert self.file is not None
        return self.file.read()

    def problem(self) -> tuple[str, str] | None:
        """(kind, message) when printing needs attention, or None:

        - `save`: the file on disk has no document ID yet: save first.
        - `missing`: no state file, and the label has counters: Print anyway.
        - `damaged`: lines cannot be read, and the label has counters: Print anyway.
        - `foreign`, `newer`, `error`: the state file cannot be used; no numbers print.
        """
        if self.file is None:
            return None
        if not self.id_saved:
            return (
                "save",
                "Save the label before you print it: it gets an ID for its print history.",
            )
        try:
            state = self.read()
        except ForeignState as error:
            return ("foreign", str(error))
        except NewerState as error:
            return ("newer", str(error))
        except StateError as error:
            return ("error", str(error))
        counters = _counters(self.document)
        if state.document_id is None and counters:
            first = self.next_values()
            numbers = ", ".join(str(n) for n in first.values())
            return (
                "missing",
                f"No print history found for this label ({self.file.path.name}). "
                f"Numbers start at {numbers}.",
            )
        if state.damaged and counters:
            lines = "a damaged line" if state.damaged == 1 else f"{state.damaged} damaged lines"
            numbers = ", ".join(str(n) for n in state.next_values(counters).values())
            return (
                "damaged",
                f"The print history ({self.file.path.name}) has {lines}, so some used numbers "
                f"can be missing. The next number is {numbers}: check that it is not used.",
            )
        return None

    def next_values(self) -> dict[str, int]:
        """The next number of each counter."""
        counters = _counters(self.document)
        if self.file is None:
            return {
                v: max(c.start, self.memory.get(v, 0), c.next or 0) for v, c in counters.items()
            }
        try:
            state = self.read()
        except StateError:
            return {v: c.start for v, c in counters.items()}
        if state.document_id is None:
            seed = self._seed()
            return {v: max(c.start, seed.get(v, 0)) for v, c in counters.items()}
        return state.next_values(counters)

    def used(self, variable: str) -> list[tuple[int, int, int]]:
        """(first, last, step) of the numbers of a counter that were printed or reserved."""
        if self.file is None:
            counter = _counters(self.document).get(variable)
            reached = self.next_values().get(variable)
            if counter is None or reached is None or reached <= counter.start:
                return []
            return [(counter.start, reached - 1, 1)]  # all numbers below the next one
        try:
            return self.read().used(variable)
        except StateError:
            return []

    def set_next(self, variable: str, value: int) -> None:
        """The user set a counter's next value. Raises StateError."""
        if self.file is None:
            self.memory[variable] = value
            return
        self.file.set_next(variable, value)

    def reserve(
        self,
        counts: Mapping[str, int],
        first: Mapping[str, int] | None = None,
        series: SeriesStep | None = None,
    ) -> tuple[str | None, list[Reservation]]:
        """Reserve the numbers of a job before it is sent. An unsaved label reserves in
        memory and has no job ID. Raises StateError: then the job must not be sent."""
        counters = _counters(self.document)
        if self.file is None:
            next_values = self.next_values()
            made = []
            for variable, count in counts.items():
                if count < 1 or variable not in counters:
                    continue
                step = counters[variable].step
                start = (first or {}).get(variable, next_values[variable])
                made.append(Reservation(variable, start, start + (count - 1) * step, step))
                self.memory[variable] = max(next_values[variable], start + count * step)
            return None, made
        self.read()  # refuses a foreign or newer file before anything is written
        return self.file.reserve(counters, counts, first, seed=self._seed(), series=series)

    def reserve_reprint(self, job_id: str) -> str:
        """Reserve a reprint of an earlier job: no new numbers (ADR-0036). Returns the new
        job ID. Raises StateError."""
        if self.file is None:
            raise StateError("Save the label to print from its history.")
        self.read()
        new_id, _ = self.file.reserve(_counters(self.document), {}, reprint_of=job_id)
        return new_id

    def jobs(self) -> list[JobRecord]:
        """The jobs of the label's history, oldest first. Empty for an unsaved label or a
        state file that cannot be read."""
        if self.file is None:
            return []
        try:
            return self.read().jobs()
        except StateError:
            return []

    def finish(
        self,
        job_id: str | None,
        submitted: bool | None,
        error: str = "",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        """The print system answered, or not (`submitted` is None). Raises StateError: the
        numbers stay used anyway."""
        if self.file is None or job_id is None:
            return
        events = [self.file.result_event(job_id, submitted, error)]
        if submitted and details is not None:
            events.append({"type": "job", "job": job_id, **details})
        self.file.transact(lambda state: events)  # one lock and one write

    def test(self, printer: str) -> None:
        """A test print is noted only in a state file that exists and can be used: it
        must not make the file, because the next values from before it are written by
        the first reservation."""
        if self.file is None or not self.id_saved:
            return
        try:
            if self.read().document_id is None:
                return
        except StateError:
            return
        self.file.test(printer)

    def start_new_history(self) -> Path:
        assert self.file is not None
        return self.file.start_new_history()

    def forget_legacy(self) -> None:
        """Before a save: once the state file exists, the label no longer keeps next
        values (ADR-0036)."""
        if self.file is None or not self.file.exists():
            return
        try:
            if self.read().document_id is None:
                return
        except StateError:
            return
        for counter in _counters(self.document).values():
            counter.next = None
