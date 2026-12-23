"""Live data for one document: read sources, resolve variables (ADR-0005).

Nothing here is saved. The document keeps only the source definitions and bindings.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from freepine.data import (
    credentials,
    csv_source,
    excel_source,
    network,
    number_formats,
    paths,
    sql_source,
)
from freepine.data.computed import Expressions
from freepine.data.csv_source import SourceUnavailable, Table
from freepine.data.formats import apply, clock_text
from freepine.data.value import Value
from freepine.document.model import (
    Counter,
    CsvSource,
    DateFormat,
    LabelDocument,
    Lookup,
    NumberFormat,
    Source,
    SqlSource,
    ValueFormat,
    Variable,
    XlsxSource,
    field_parameters,
)

DUPLICATES_SHOWN = 3  # duplicate keys named in a warning
KEY_LIMIT = 1000  # queries of one lookup source with field parameters (ADR-0037)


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
    automatic_dates: tuple[str, ...] = ()  # Excel columns without a fixed date format
    needs_password: bool = False  # the keyring has no password for the connection
    network: Path | None = None  # a network path that the user did not allow yet (#419)

    @property
    def asks(self) -> bool:
        """The source waits for an answer of the user."""
        return self.untrusted or self.needs_password or self.network is not None


UNTRUSTED = "The query has not run yet. Choose Refresh to check it."
READING = "Reading the data."
NO_PASSWORD = "The password is not saved on this computer. Choose Refresh to enter it."
NETWORK = "The file is in the network folder {}. Choose Refresh to allow it."
WAITING_KEY = "The query for this record has not run yet."
TOO_MANY_KEYS = (
    "The query would run for more than 1,000 different values. Use a key column instead "
    "of a parameter."
)


@dataclass(frozen=True)
class DrivingRead:
    """The driving source read for the values of a print form (ADR-0037, #326).

    `status`:
    - "needs-input": a prompted field that the query takes has no value (`missing`).
    - "ready": the query ran; `count` rows are the records.
    - "empty": the query ran and found no rows.
    - "failed": the query did not run or failed; `problem` says why.
    While `DataSet.read_driving` runs, the caller shows that the records are loading."""

    status: Literal["needs-input", "ready", "empty", "failed"]
    inputs: tuple[tuple[str, str], ...] = ()  # (field ID, stripped value) of the form
    missing: tuple[str, ...] = ()  # prompted field IDs without a value
    problem: str | None = None
    state: SourceState | None = None  # the result, for `DataSet.with_driving`

    @property
    def count(self) -> int:
        return len(self.state.table.rows) if self.state and self.state.table else 0

    def matches(self, inputs: Mapping[str, Value | str]) -> bool:
        """The read used these form values: it is not stale."""
        return all(_plain(inputs.get(f)).strip() == v for f, v in self.inputs)


@dataclass
class DataSet:
    document: LabelDocument
    document_dir: Path | None = None
    sources: dict[str, SourceState] = field(default_factory=dict)
    # whether a SQL query may run (ADR-0028); nothing runs unless the caller says so
    trust: Callable[[SqlSource], bool] = lambda source: False
    password: Callable[[SqlSource], str | None] = lambda source: None
    # True: Excel files and server queries are only marked `pending`; the
    # caller runs `read_pending` off the UI thread
    background: bool = False
    # Each counter's next number, from the label's state file (ADR-0036); the start value
    # when it is missing
    counter_next: dict[str, int] = field(default_factory=dict)
    # Called when a lookup query starts to wait for `read_key`, maybe off the UI thread
    waiting: Callable[[], None] = lambda: None

    # Lookup sources indexed by their key: source ID -> (the table, the settings, the
    # normalized key -> first row, the normalized key -> rows with that key)
    _indexes: dict[str, tuple] = field(default_factory=dict, repr=False)
    # Lookup sources whose query takes field values run once for each set of values:
    # source ID -> parameter values -> the result, until the source is read again
    _keyed: dict[str, dict[tuple[str, ...], SourceState]] = field(default_factory=dict, repr=False)
    # The server queries of `_keyed` that wait for `read_key`: source ID -> values
    _waiting: dict[str, set[tuple[str, ...]]] = field(default_factory=dict, repr=False)

    def refresh(self) -> None:
        """Read every source again. A source that fails gets a problem, not an exception."""
        self._keyed.clear()
        self._waiting.clear()
        self.sources = {s.id: self._read(s) for s in self.document.sources}

    def sync(self) -> None:
        """Read sources that are new or changed in the document; forget removed ones."""
        states = {}
        for source in self.document.sources:
            state = self.sources.get(source.id)
            if state is not None and _same_table(state.definition, source):
                state = replace(state, definition=source.model_copy(deep=True))
            elif state is None or state.definition != source:
                state = self._read(source)
                self._forget_keys(source.id)
            states[source.id] = state
        self.sources = states

    def refresh_source(self, source_id: str) -> None:
        self._forget_keys(source_id)
        self.sources[source_id] = self._read(self._source(source_id))

    def _forget_keys(self, source_id: str) -> None:
        self._keyed.pop(source_id, None)
        self._waiting.pop(source_id, None)

    def _source(self, source_id: str) -> Source:
        return next(s for s in self.document.sources if s.id == source_id)

    def _read(self, source: Source) -> SourceState:
        if isinstance(source, SqlSource):
            state = self._read_sql(source)
        elif waits := paths.waiting(source, self.document_dir):
            state = SourceState(problem=NETWORK.format(network.share(waits)), network=waits)
        elif isinstance(source, XlsxSource):  # a large file takes seconds
            pending = SourceState(problem=READING, pending=True)
            state = pending if self.background else self._read_xlsx(source)
        else:
            state = self._read_csv(source)
        return replace(state, definition=source.model_copy(deep=True))

    def _read_csv(self, source: CsvSource) -> SourceState:
        file = paths.resolve(source, self.document_dir)
        if file is None:
            return SourceState(problem=f"{Path(source.path).name} was not found.")
        try:
            return SourceState(table=csv_source.read(source, file), file=file)
        except SourceUnavailable as error:
            return SourceState(file=file, problem=str(error))

    def _read_xlsx(self, source: XlsxSource) -> SourceState:
        file = paths.resolve(source, self.document_dir)
        if file is None:
            return SourceState(problem=f"{Path(source.path).name} was not found.")
        try:
            result = excel_source.read(file, source.sheet, source.has_header)
        except SourceUnavailable as error:
            return SourceState(file=file, problem=str(error))
        return SourceState(
            table=result.table,
            file=file,
            warnings=result.warnings,
            automatic_dates=result.automatic_dates,
        )

    def _read_sql(self, source: SqlSource) -> SourceState:
        if not self.trust(source):
            return SourceState(problem=UNTRUSTED, untrusted=True)
        if source.driver != "sqlite" and self.background:
            return SourceState(problem=READING, pending=True)
        return self._query(source, self._provisional(source))

    def _provisional(self, source: SqlSource) -> SqlSource:
        """In the editor, a parameter that takes a field's value uses the field's
        provisional value (ADR-0037)."""
        stand_ins = {v.id: v.provisional for v in self.document.variables}
        return sql_source.bind_fields(source, stand_ins)

    def _query(self, source: SqlSource, bound: SqlSource) -> SourceState:
        """Run the query of `bound`: `source` with values for its field parameters."""
        if source.driver == "sqlite":
            try:
                result, file = sql_source.run(bound, self.document_dir)
            except SourceUnavailable as error:
                return SourceState(problem=str(error))
            return SourceState(table=result.table, file=file, warnings=tuple(result.warnings))
        password = self.password(source)
        if password is None and credentials.needs_password(source):
            return SourceState(problem=NO_PASSWORD, needs_password=True)
        try:
            result, _ = sql_source.run(bound, self.document_dir, password)
        except SourceUnavailable as error:
            return SourceState(problem=str(error))
        return SourceState(table=result.table, warnings=tuple(result.warnings))

    def read_pending(self, source: Source) -> SourceState:
        """Read an Excel file, or run a server query, now. A query can take up to the time
        limit. Call it off the UI thread."""
        if isinstance(source, XlsxSource):
            state = self._read_xlsx(source)
        else:
            state = self._query(source, self._provisional(source))
        return replace(state, definition=source.model_copy(deep=True))

    def pending(self) -> list[Source]:
        """Excel files and server queries that wait for `read_pending`."""
        return [
            s for s in self.document.sources if s.id in self.sources and self.sources[s.id].pending
        ]

    def store(self, source: Source, state: SourceState) -> bool:
        """Keep the result of a background read, unless the source changed meanwhile."""
        current = next((s for s in self.document.sources if s.id == source.id), None)
        if current != source:
            return False
        self.sources[source.id] = state
        self._forget_keys(source.id)
        return True

    # ------------------------------------- the driving source from a form (#326)

    def read_driving(
        self, inputs: Mapping[str, Value | str], now: datetime | None = None
    ) -> DrivingRead:
        """Run the driving source's query with the print form's values of the prompted
        fields that it takes (`document.driving_inputs()`). Other field parameters take
        the fields' values, as in a record. This changes nothing in the data set: call
        it off the UI thread, then use `with_driving`. It can take up to the time limit."""
        source = self.document.driving()
        wanted = self.document.driving_inputs()
        if source is None or not wanted:
            raise ValueError("The driving source does not take values from the form.")
        assert isinstance(source, SqlSource)
        # without spaces at the start and the end, as lookup keys (ADR-0037)
        given = tuple((f, _plain(inputs.get(f)).strip()) for f in wanted)
        missing = tuple(f for f, v in given if not v)
        if missing:
            return DrivingRead("needs-input", given, missing)
        if not self.trust(source):
            problem = UNTRUSTED
            return DrivingRead("failed", given, problem=problem)
        moment = now or datetime.now()
        values = {}  # the model allows only fields without a source and without a counter
        for variable in self.document.variables:
            if variable.clock is not None:
                values[variable.id] = clock_text(variable.clock, variable.format, moment)
            elif variable.source is None and variable.counter is None:
                values[variable.id] = apply(variable.format, variable.provisional)
        values |= dict(given)
        state = self._query(source, sql_source.bind_fields(source, values))
        state = replace(state, definition=source.model_copy(deep=True))
        if state.table is None:
            return DrivingRead("failed", given, problem=state.problem, state=state)
        status = "ready" if state.table.rows else "empty"
        return DrivingRead(status, given, state=state)

    def with_driving(self, read: DrivingRead) -> DataSet:
        """A data set for a print form: the driving source has the rows of `read`. The
        editor's data set does not change. Lookup results are shared."""
        source = self.document.driving()
        assert source is not None
        state = read.state or SourceState(problem=read.problem or "The records are not read.")
        return replace(self, sources={**self.sources, source.id: state})

    # ------------------------------------------- queries for each record (ADR-0037)

    def _key_state(self, source: SqlSource, values: tuple[str, ...]) -> SourceState:
        """The result of a lookup query for one set of parameter values: run now, from
        the cache, or waiting for a background read."""
        cache = self._keyed.setdefault(source.id, {})
        if values in cache:
            return cache[values]
        base = self.sources.get(source.id)
        if base is None or base.untrusted or base.needs_password:
            return base or SourceState(problem="The source has not been read.")
        if len(cache) >= KEY_LIMIT:
            return SourceState(problem=TOO_MANY_KEYS)
        if source.driver != "sqlite" and self.background:
            queued = self._waiting.setdefault(source.id, set())
            if values not in queued:
                queued.add(values)
                self.waiting()
            return SourceState(problem=WAITING_KEY, pending=True)
        cache[values] = state = self.read_key(source, values)
        return state

    def read_key(self, source: SqlSource, values: tuple[str, ...]) -> SourceState:
        """Run a lookup query for one set of values of its field parameters."""
        fields = [p.field for p in field_parameters(source)]
        bound = sql_source.bind_fields(source, dict(zip(fields, values, strict=True)))
        return self._query(source, bound)

    def pending_keys(self) -> list[tuple[SqlSource, tuple[str, ...]]]:
        """Lookup queries that wait for `read_key`, off the UI thread."""
        found = []
        for source in self.document.sources:
            for values in sorted(self._waiting.get(source.id, ())):
                assert isinstance(source, SqlSource)
                found.append((source, values))
        return found

    def store_key(self, source: SqlSource, values: tuple[str, ...], state: SourceState) -> bool:
        """Keep the result of a background lookup query, unless the source changed."""
        current = next((s for s in self.document.sources if s.id == source.id), None)
        self._waiting.get(source.id, set()).discard(values)
        if current != source:
            return False
        self._keyed.setdefault(source.id, {})[values] = state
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
        if field_parameters(source):  # each record has its own result
            return None
        table = state.table
        if lookup.key_column not in table.columns:
            return None
        settings = (lookup.key_column, lookup.ignore_case)
        cached = self._indexes.get(source.id)
        if cached is not None and cached[0] is table and cached[1] == settings:
            return cached[2], cached[3]
        first, duplicates = build_index(table, lookup)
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
        expressions = Expressions(self.document)
        result = dict(values)
        fields = {v.id: v for v in self.document.variables}
        for source in self.document.lookup_order():
            lookup = source.lookup
            members = [v for v in self.document.variables if v.source == source.id]
            parameters = field_parameters(source)
            keys = [p.field for p in parameters] + [lookup.key_field] * lookup.complete
            result = expressions.resolve(result, needed=keys)  # a computed key (ADR-0040)
            missing = ""  # what the record's row was looked up by, for "no row"
            row = None
            problem: str | None = None
            if parameters:  # the query runs for the record's values (ADR-0037)
                assert isinstance(source, SqlSource)
                given = tuple(_text(result.get(p.field)).strip() for p in parameters)
                state = self._key_state(source, given)
                missing = ", ".join(
                    f':{p.name} "{v}"' for p, v in zip(parameters, given, strict=True)
                )
            else:
                state = self.sources.get(source.id)
            table = state.table if state is not None else None
            if state is None:
                problem = "The source has not been read."
            elif table is None:
                problem = state.problem
            elif lookup.complete:
                key = _text(result.get(lookup.key_field))
                if lookup.key_column not in table.columns:
                    problem = f"The key column {lookup.key_column!r} does not exist."
                else:
                    index = self._index(source) if not parameters else None
                    first = index[0] if index else build_index(table, lookup)[0]
                    row = first.get(normalize_key(key, lookup.ignore_case))
                    keyname = fields[lookup.key_field].name
                    missing = f'{keyname} "{key.strip()}"' + (f" ({missing})" if parameters else "")
            elif table.rows:  # a query for each record without a key: its first row
                row = 0
            for variable in members:
                shown = variable.format
                if row is not None and variable.column in table.columns:
                    result[variable.id] = cell_value(shown, table, row, variable.column)
                elif problem is not None or variable.column not in table.columns:
                    why = problem or f"The column {variable.column!r} does not exist."
                    result[variable.id] = Value(
                        apply(shown, variable.provisional), provisional=True, problem=why
                    )
                else:
                    result[variable.id] = Value(
                        "", problem=f"{source.name} has no row for {missing}.", no_match=True
                    )
        return expressions.resolve(result)

    def values(self, record: int = 0, now: datetime | None = None) -> dict[str, Value]:
        """Return the value of every variable for one record: a row of the driving source,
        and the rows that the lookup sources find for it. Print date and time fields use
        `now`, or the current time."""
        result: dict[str, Value] = {}
        roles = {s.id: s.lookup for s in self.document.sources}
        for variable in self.document.variables:
            if variable.clock is not None:
                result[variable.id] = clock_value(variable, now or datetime.now())
                continue
            if variable.counter is not None:  # the number record `record` would get
                counter = variable.counter
                first = self.counter_next.get(variable.id, max(counter.start, counter.next or 0))
                result[variable.id] = counter_value(counter, first + record * counter.step)
                continue
            if variable.expression is not None:  # calculated by lookups()
                continue
            if variable.prompt is not None and variable.prompt.has_default:
                continue  # its default, calculated by lookups() (#346)
            shown = variable.format  # applied to live, fixed and stand-in values
            if variable.source is None:
                result[variable.id] = formatted(shown, variable.provisional)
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
                result[variable.id] = cell_value(shown, state.table, record, variable.column)
                continue
            result[variable.id] = Value(
                apply(shown, variable.provisional), provisional=True, problem=problem
            )
        return self.lookups(result)


def formatted(value_format: ValueFormat | None, text: str) -> Value:
    """A value in its format. Expressions use it as it was (ADR-0040)."""
    shown = apply(value_format, text)
    return Value(shown, typed=text if shown != text else None)


def cell_value(value_format: ValueFormat | None, table: Table, row: int, column: str) -> Value:
    """The value of a cell in the format of its field. An Excel cell can have a value behind
    its text: the format applies to that value, and expressions use it (ADR-0052)."""
    at = (row, table.columns.index(column))
    if at in table.errors:
        return Value("", problem=f"the cell has the error {table.errors[at]}.")
    text = table.rows[row][at[1]]
    typed = table.typed.get(at)
    if typed is None:
        return formatted(value_format, text)
    if isinstance(value_format, (NumberFormat, DateFormat)):
        text = apply(value_format, number_formats.plain(typed))
    else:
        text = apply(value_format, text)
    return Value(text, typed=typed)


def _same_table(old: Source | None, new: Source) -> bool:
    """An Excel source with another name or lookup key: the file is not read again."""
    if not isinstance(old, XlsxSource) or not isinstance(new, XlsxSource):
        return False
    same = {"name": new.name, "lookup": new.lookup}
    return old.model_copy(update=same) == new


def counter_value(counter: Counter, number: int) -> Value:
    """A counter's value: padded text, and its number in expressions."""
    return Value(counter.text(number), typed=Decimal(number))


def clock_value(variable: Variable, moment: datetime) -> Value:
    """A print date or time: its text, and the date in expressions. A print date has the
    time 00:00 (ADR-0040)."""
    moment = moment.replace(microsecond=0, tzinfo=None)
    if variable.clock == "date":
        moment = moment.replace(hour=0, minute=0, second=0)
    return Value(clock_text(variable.clock, variable.format, moment), typed=moment)


def build_index(table: Table, lookup: Lookup) -> tuple[dict[str, int], dict[str, int]]:
    """The first row of each normalized key, and the keys in more than one row (as the
    first row writes them) with their row counts."""
    first: dict[str, int] = {}
    counts: dict[str, int] = {}
    for row in range(len(table.rows)):
        key = normalize_key(table.value(row, lookup.key_column), lookup.ignore_case)
        first.setdefault(key, row)
        counts[key] = counts.get(key, 0) + 1
    duplicates = {
        table.value(first[k], lookup.key_column).strip(): n
        for k, n in counts.items()
        if n > 1 and k
    }
    return first, duplicates


def _text(value: Value | None) -> str:
    return value.text if value is not None else ""


def _plain(value: Value | str | None) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else value.text


def normalize_key(text: str, ignore_case: bool) -> str:
    """Keys are compared as text without spaces at the start and the end (ADR-0037)."""
    text = text.strip()
    return text.casefold() if ignore_case else text


def document_dir(path: str | os.PathLike | None) -> Path | None:
    return Path(os.path.abspath(path)).parent if path is not None else None
