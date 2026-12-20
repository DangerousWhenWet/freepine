"""Live data for one document: read sources, resolve variables (ADR-0005).

Nothing here is saved. The document keeps only the source definitions and bindings.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from open_label.data import credentials, csv_source, paths, sql_source
from open_label.data.csv_source import SourceUnavailable, Table
from open_label.data.formats import apply, clock_text
from open_label.document.model import CsvSource, LabelDocument, Source, SqlSource

# Until lookup sources exist (ADR-0037), a label uses only its first source. Rows of
# several sources were combined by row number, which mixed unrelated records (#249).
EXTRA_SOURCE = (
    "Only the first data source is used. Lookup sources are not available yet: "
    "remove this source, or join the data before you link it."
)
ONE_SOURCE = "A label can have only one data source for now. Remove the current source first."


@dataclass(frozen=True)
class SourceState:
    """The result of the last read of a source: a table, or the reason there is none."""

    table: Table | None = None
    file: Path | None = None
    problem: str | None = None
    warnings: tuple[str, ...] = ()  # the table can be used, but the user should know
    untrusted: bool = False  # a SQL query that has not run: the user did not agree yet
    definition: Source | None = None  # the source as it was read
    pending: bool = False  # a server query that runs in the background
    needs_password: bool = False  # the keyring has no password for the connection


UNTRUSTED = "The query has not run yet. Choose Refresh to check it."
READING = "Reading the data."
NO_PASSWORD = "The password is not saved on this computer. Choose Refresh to enter it."


@dataclass(frozen=True)
class Value:
    """The value of a variable for one record.

    `provisional` is True when the value is the stored stand-in, not live data.
    `problem` says why, when there is a reason the user should know.
    """

    text: str
    provisional: bool = False
    problem: str | None = None


@dataclass
class DataSet:
    document: LabelDocument
    document_dir: Path | None = None
    sources: dict[str, SourceState] = field(default_factory=dict)
    # whether a SQL query may run (ADR-0028); nothing runs unless the caller says so
    trust: Callable[[SqlSource], bool] = lambda source: False
    password: Callable[[SqlSource], str | None] = lambda source: None
    # True: server queries are only marked `pending`; the caller runs `read_server` off
    # the UI thread
    background: bool = False
    # Each counter's next number, from the label's state file (ADR-0036); the start value
    # when it is missing
    counter_next: dict[str, int] = field(default_factory=dict)

    def refresh(self) -> None:
        """Read every source again. A source that fails gets a problem, not an exception."""
        self.sources = {s.id: self._read(s) for s in self.document.sources}

    def _extra(self, source: Source) -> bool:
        """A source after the first: it is not read (#249)."""
        return bool(self.document.sources) and self.document.sources[0].id != source.id

    def sync(self) -> None:
        """Read sources that are new or changed in the document; forget removed ones."""
        states = {}
        for source in self.document.sources:
            state = self.sources.get(source.id)
            if state is None or state.definition != source:
                state = self._read(source)
            states[source.id] = state
        self.sources = states

    def refresh_source(self, source_id: str) -> None:
        self.sources[source_id] = self._read(self._source(source_id))

    def _source(self, source_id: str) -> Source:
        return next(s for s in self.document.sources if s.id == source_id)

    def _read(self, source: Source) -> SourceState:
        if self._extra(source):
            return SourceState(problem=EXTRA_SOURCE, definition=source.model_copy(deep=True))
        state = self._read_sql(source) if isinstance(source, SqlSource) else self._read_csv(source)
        return replace(state, definition=source.model_copy(deep=True))

    def _read_csv(self, source: CsvSource) -> SourceState:
        file = paths.resolve(source, self.document_dir)
        if file is None:
            return SourceState(problem=f"{Path(source.path).name} was not found.")
        try:
            return SourceState(table=csv_source.read(source, file), file=file)
        except SourceUnavailable as error:
            return SourceState(file=file, problem=str(error))

    def _read_sql(self, source: SqlSource) -> SourceState:
        if not self.trust(source):
            return SourceState(problem=UNTRUSTED, untrusted=True)
        if source.driver != "sqlite":
            if self.background:
                return SourceState(problem=READING, pending=True)
            return self.read_server(source)
        try:
            result, file = sql_source.run(source, self.document_dir)
        except SourceUnavailable as error:
            return SourceState(problem=str(error))
        return SourceState(table=result.table, file=file, warnings=tuple(result.warnings))

    def read_server(self, source: SqlSource) -> SourceState:
        """Run a server query now. It can take up to the time limit."""
        password = self.password(source)
        if password is None and credentials.needs_password(source):
            state = SourceState(problem=NO_PASSWORD, needs_password=True)
        else:
            try:
                result, _ = sql_source.run(source, self.document_dir, password)
                state = SourceState(table=result.table, warnings=tuple(result.warnings))
            except SourceUnavailable as error:
                state = SourceState(problem=str(error))
        return replace(state, definition=source.model_copy(deep=True))

    def pending(self) -> list[SqlSource]:
        """Server sources that wait for `read_server`."""
        return [
            s
            for s in self.document.sources
            if isinstance(s, SqlSource) and s.id in self.sources and self.sources[s.id].pending
        ]

    def store(self, source: SqlSource, state: SourceState) -> bool:
        """Keep the result of a background read, unless the source changed meanwhile."""
        current = next((s for s in self.document.sources if s.id == source.id), None)
        if current != source:
            return False
        self.sources[source.id] = state
        return True

    def columns(self, source_id: str) -> tuple[str, ...]:
        state = self.sources.get(source_id)
        return state.table.columns if state and state.table else ()

    def record_count(self, source_id: str) -> int:
        state = self.sources.get(source_id)
        return len(state.table.rows) if state and state.table else 0

    def values(self, record: int = 0, now: datetime | None = None) -> dict[str, Value]:
        """Return the value of every variable for one record (row index) of its source.
        Print date and time fields use `now`, or the current time."""
        result: dict[str, Value] = {}
        for variable in self.document.variables:
            if variable.clock is not None:
                moment = now or datetime.now()
                result[variable.id] = Value(clock_text(variable.clock, variable.format, moment))
                continue
            if variable.counter is not None:  # the number record `record` would get
                counter = variable.counter
                first = self.counter_next.get(variable.id, max(counter.start, counter.next or 0))
                result[variable.id] = Value(counter.text(first + record * counter.step))
                continue
            shown = variable.format  # applied to live, fixed and stand-in values
            if variable.source is None:
                result[variable.id] = Value(apply(shown, variable.provisional))
                continue
            state = self.sources.get(variable.source)
            problem: str | None
            if state is None:
                problem = "The source has not been read."
            elif state.table is None:
                problem = state.problem
            elif variable.column not in state.table.columns:
                problem = f"The column {variable.column!r} does not exist."
            elif not 0 <= record < len(state.table.rows):
                problem = "There is no such record."
            else:
                result[variable.id] = Value(
                    apply(shown, state.table.value(record, variable.column))
                )
                continue
            result[variable.id] = Value(
                apply(shown, variable.provisional), provisional=True, problem=problem
            )
        return result


def document_dir(path: str | os.PathLike | None) -> Path | None:
    return Path(os.path.abspath(path)).parent if path is not None else None
