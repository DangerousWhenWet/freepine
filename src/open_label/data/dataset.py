"""Live data for one document: read sources, resolve variables (ADR-0005).

Nothing here is saved. The document keeps only the source definitions and bindings.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from open_label.data import credentials, csv_source, paths, sql_source
from open_label.data.csv_source import SourceUnavailable, Table
from open_label.data.formats import apply, clock_text
from open_label.document.model import CsvSource, LabelDocument, Source, SqlSource

DUPLICATES_SHOWN = 3  # duplicate keys named in a warning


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
    no_match: bool = False  # a lookup found no row for the record's key (ADR-0037)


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

    # Lookup sources indexed by their key: source ID -> (the table, the settings, the
    # normalized key -> first row, the normalized key -> rows with that key)
    _indexes: dict[str, tuple] = field(default_factory=dict, repr=False)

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

    def records(self) -> int:
        """The rows of the driving source: 0 without one (ADR-0037)."""
        driving = self.document.driving()
        return self.record_count(driving.id) if driving is not None else 0

    # ---------------------------------------------------------------- lookups (ADR-0037)

    def _index(self, source: Source) -> tuple[dict[str, int], dict[str, int]] | None:
        """The first row of each key, and the number of rows of each key that is there
        more than once. None when the source has no table or no key column."""
        state = self.sources.get(source.id)
        lookup = source.lookup
        if state is None or state.table is None or lookup is None or not lookup.complete:
            return None
        table = state.table
        if lookup.key_column not in table.columns:
            return None
        settings = (lookup.key_column, lookup.ignore_case)
        cached = self._indexes.get(source.id)
        if cached is not None and cached[0] is table and cached[1] == settings:
            return cached[2], cached[3]
        first: dict[str, int] = {}
        counts: dict[str, int] = {}
        for row in range(len(table.rows)):
            key = normalize_key(table.value(row, lookup.key_column), lookup.ignore_case)
            first.setdefault(key, row)
            counts[key] = counts.get(key, 0) + 1
        # keyed by the text of the first row, as the user wrote it
        duplicates = {
            table.value(first[k], lookup.key_column).strip(): n
            for k, n in counts.items()
            if n > 1 and k
        }
        self._indexes[source.id] = (table, settings, first, duplicates)
        return first, duplicates

    def duplicate_warnings(self) -> list[str]:
        """Lookup sources with keys that are in more than one row: the first row is used."""
        warnings = []
        for source in self.document.sources:
            index = self._index(source)
            if index is None or not index[1]:
                continue
            keys = list(index[1])
            named = ", ".join(f'"{k}"' for k in keys[:DUPLICATES_SHOWN])
            more = (
                f" and {len(keys) - DUPLICATES_SHOWN} more" if len(keys) > DUPLICATES_SHOWN else ""
            )
            column = source.lookup.key_column
            count = "1 key is" if len(keys) == 1 else f"{len(keys)} keys are"
            warnings.append(
                f"{source.name}: {count} in more than one row of {column!r} "
                f"({named}{more}). The first row is used."
            )
        return warnings

    def lookups(self, values: Mapping[str, Value]) -> dict[str, Value]:
        """The values with the fields of lookup sources filled for the keys in them. Call
        it again when an input changes a key, for example a prompted part number."""
        result = dict(values)
        fields = {v.id: v for v in self.document.variables}
        for source in self.document.lookup_order():
            lookup = source.lookup
            members = [v for v in self.document.variables if v.source == source.id]
            key_value = result.get(lookup.key_field)
            key = key_value.text if key_value is not None else ""
            state = self.sources.get(source.id)
            index = self._index(source)
            row = None
            problem: str | None = None
            if state is None:
                problem = "The source has not been read."
            elif state.table is None:
                problem = state.problem
            elif index is None:
                problem = f"The key column {lookup.key_column!r} does not exist."
            else:
                row = index[0].get(normalize_key(key, lookup.ignore_case))
            for variable in members:
                shown = variable.format
                if row is not None and variable.column in state.table.columns:
                    result[variable.id] = Value(
                        apply(shown, state.table.value(row, variable.column))
                    )
                elif problem is not None or variable.column not in state.table.columns:
                    why = problem or f"The column {variable.column!r} does not exist."
                    result[variable.id] = Value(
                        apply(shown, variable.provisional), provisional=True, problem=why
                    )
                else:
                    name = fields[lookup.key_field].name
                    result[variable.id] = Value(
                        "",
                        problem=f'{source.name} has no row for {name} "{key.strip()}".',
                        no_match=True,
                    )
        return result

    def values(self, record: int = 0, now: datetime | None = None) -> dict[str, Value]:
        """Return the value of every variable for one record: a row of the driving source,
        and the rows that the lookup sources find for it. Print date and time fields use
        `now`, or the current time."""
        result: dict[str, Value] = {}
        roles = {s.id: s.lookup for s in self.document.sources}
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
            lookup = roles.get(variable.source)
            if lookup is not None:
                if not lookup.complete:  # filled by lookups() once the key is chosen
                    why = "The lookup source has no key yet."
                    result[variable.id] = Value(
                        apply(shown, variable.provisional), provisional=True, problem=why
                    )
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
        return self.lookups(result)


def normalize_key(text: str, ignore_case: bool) -> str:
    """Keys are compared as text without spaces at the start and the end (ADR-0037)."""
    text = text.strip()
    return text.casefold() if ignore_case else text


def document_dir(path: str | os.PathLike | None) -> Path | None:
    return Path(os.path.abspath(path)).parent if path is not None else None
