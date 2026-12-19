"""Live data for one document: read sources, resolve variables (ADR-0005).

Nothing here is saved. The document keeps only the source definitions and bindings.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from open_label.data import csv_source, paths, sql_source
from open_label.data.csv_source import SourceUnavailable, Table
from open_label.data.formats import apply, clock_text
from open_label.document.model import CsvSource, LabelDocument, Source, SqlSource


@dataclass(frozen=True)
class SourceState:
    """The result of the last read of a source: a table, or the reason there is none."""

    table: Table | None = None
    file: Path | None = None
    problem: str | None = None
    warnings: tuple[str, ...] = ()  # the table can be used, but the user should know
    untrusted: bool = False  # a SQL query that has not run: the user did not agree yet
    definition: Source | None = None  # the source as it was read


UNTRUSTED = "The query has not run yet. Choose Refresh to check it."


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

    def refresh(self) -> None:
        """Read every source again. A source that fails gets a problem, not an exception."""
        self.sources = {s.id: self._read(s) for s in self.document.sources}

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
        try:
            result, file = sql_source.run(source, self.document_dir)
        except SourceUnavailable as error:
            return SourceState(problem=str(error))
        return SourceState(table=result.table, file=file, warnings=tuple(result.warnings))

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
                result[variable.id] = Value(counter.text(counter.next + record * counter.step))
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
