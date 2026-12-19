"""Read SQL sources (ADR-0028). Every value becomes text."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from collections.abc import Sequence
from datetime import date, datetime
from datetime import time as clock
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from open_label.data import paths
from open_label.data.csv_source import SourceUnavailable, Table, _column_names
from open_label.document.model import SqlSource

TIME_LIMIT = 30.0  # seconds
DRIVER_NAMES = {
    "sqlite": "SQLite",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL or MariaDB",
    "odbc": "ODBC",
}


class Result:
    """A query result: a table, and warnings that do not stop the data from being used."""

    def __init__(self, table: Table, warnings: Sequence[str] = ()) -> None:
        self.table = table
        self.warnings = list(warnings)


def text(value: object) -> str:
    """The text of a database value. NULL is empty."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date | clock):
        return value.isoformat()
    return str(value)


def is_binary(value: object) -> bool:
    return isinstance(value, bytes | bytearray | memoryview)


def table(names: Sequence[str], rows: Sequence[Sequence[object]], row_limit: int) -> Result:
    """Turn raw rows into a text table. `rows` may hold one row more than the limit, to
    show that the result was cut."""
    columns = _column_names(list(names), len(names))
    warnings = []
    if len(rows) > row_limit:
        rows = rows[:row_limit]
        warnings.append(
            f"The query returns more than {row_limit:,} rows. Using the first {row_limit:,}."
        )
    binary = [c for i, c in enumerate(columns) if any(is_binary(r[i]) for r in rows)]
    if binary:
        listed = ", ".join(repr(c) for c in binary)
        warnings.append(f"Binary data cannot be used: column {listed}.")
    cells = tuple(tuple("" if is_binary(v) else text(v) for v in row) for row in rows)
    return Result(Table(columns, cells), warnings)


def parameters(source: SqlSource) -> dict[str, str]:
    return {p.name: p.value for p in source.parameters}


def read_sqlite(
    source: SqlSource, file: str | os.PathLike, time_limit: float = TIME_LIMIT
) -> Result:
    """Run the query on a SQLite file, read-only, one statement, with a time limit."""
    uri = f"file:{quote(os.path.abspath(file))}?mode=ro"
    deadline = time.monotonic() + time_limit
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=min(time_limit, 5.0))
    except sqlite3.Error as error:
        raise SourceUnavailable(f"{Path(file).name} cannot be opened: {error}") from error
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        try:
            cursor = connection.execute(source.query, parameters(source))
            if cursor.description is None:
                raise SourceUnavailable("The query returns no columns.")
            names = [d[0] for d in cursor.description]
            rows = cursor.fetchmany(source.row_limit + 1)
        except sqlite3.OperationalError as error:
            if str(error) == "interrupted":
                raise SourceUnavailable(
                    f"The query took longer than {time_limit:g} seconds."
                ) from error
            raise SourceUnavailable(f"The query failed: {error}") from error
        except (sqlite3.Error, sqlite3.Warning) as error:
            raise SourceUnavailable(f"The query failed: {error}") from error
    finally:
        connection.close()
    return table(names, rows, source.row_limit)


def run(source: SqlSource, document_dir: str | os.PathLike | None) -> tuple[Result, Path | None]:
    """Run the query of a source: the result and the SQLite file. Raise
    SourceUnavailable with a message for the user."""
    if source.driver != "sqlite":
        raise SourceUnavailable(f"{DRIVER_NAMES[source.driver]} is not supported yet.")
    file = paths.resolve(source, document_dir)
    if file is None:
        raise SourceUnavailable(f"{Path(source.path or '').name} was not found.")
    return read_sqlite(source, file), file


def query_parameters(query: str) -> list[str]:
    """The `:name` parameters of a query, in order, without `::` casts and quoted text."""
    unquoted = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "", query)
    unquoted = re.sub(r"--[^\n]*|/\*.*?\*/", "", unquoted, flags=re.DOTALL)
    names = re.findall(r"(?<![:\w]):([A-Za-z_]\w*)", unquoted)
    return list(dict.fromkeys(names))


def place(source: SqlSource) -> str:
    """Where the data comes from, for the user."""
    name = DRIVER_NAMES[source.driver]
    if source.driver == "sqlite":
        return f"{name}: {source.path}"
    server = source.host or ""
    if source.port:
        server += f":{source.port}"
    user = f"{source.user}@" if source.user else ""
    database = f"/{source.database}" if source.database else ""
    return f"{name}: {user}{server}{database}"
