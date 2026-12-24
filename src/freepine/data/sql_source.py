"""Read SQL sources (ADR-0028). Every value becomes text."""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import time
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime
from datetime import time as clock
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from freepine.data import paths, tls
from freepine.data.csv_source import SourceUnavailable, Table, column_names
from freepine.document.model import SqlSource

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
    columns = column_names(list(names), len(names))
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


def bind_fields(source: SqlSource, fields: Mapping[str, str]) -> SqlSource:
    """The source with the values of the fields that its parameters take (ADR-0037). The
    values stay parameters: they are never put into the query text."""
    if not any(p.field for p in source.parameters):
        return source
    bound = [
        p.model_copy(update={"value": fields.get(p.field, ""), "field": None}) if p.field else p
        for p in source.parameters
    ]
    return source.model_copy(update={"parameters": bound})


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


def run(
    source: SqlSource, document_dir: str | os.PathLike | None, password: str | None = None
) -> tuple[Result, Path | None]:
    """Run the query of a source: the result and the SQLite file. Raise
    SourceUnavailable with a message for the user."""
    if source.driver != "sqlite":
        return SERVER_READERS[source.driver](source, password), None
    convert(source.query)  # one statement
    file = paths.resolve(source, document_dir, approved=True)
    if file is None:
        raise SourceUnavailable(f"{Path(source.path or '').name} was not found.")
    return read_sqlite(source, file), file


TOKENS = re.compile(
    r"'(?:[^']|'')*'"  # a string
    r'|"(?:[^"]|"")*"'  # a quoted name
    r"|--[^\n]*|/\*.*?\*/"  # comments
    r"|::"  # a PostgreSQL cast
    r"|(?<![\w:]):([A-Za-z_]\w*)"  # a parameter
    r"|%|;",
    re.DOTALL,
)


def convert(query: str, style: str = "named") -> tuple[str, list[str]]:
    """The query for a driver, and the parameter names in the order they appear.

    `named` keeps `:name` (SQLite), `pyformat` writes `%(name)s` and doubles `%`
    (psycopg, PyMySQL), `qmark` writes `?` (ODBC). Text in strings, quoted names and
    comments does not change, apart from `%` for pyformat. Raise SourceUnavailable
    when the query has more than one statement."""
    out: list[str] = []
    names: list[str] = []
    end = 0
    for match in TOKENS.finditer(query):
        out.append(query[end : match.start()])
        token, name = match.group(0), match.group(1)
        end = match.end()
        if name is not None:
            names.append(name)
            token = {"named": token, "pyformat": f"%({name})s", "qmark": "?"}[style]
        elif token == ";":
            rest = re.sub(r"--[^\n]*|/\*.*?\*/", "", query[end:], flags=re.DOTALL)
            if rest.strip(" \t\r\n;"):
                raise SourceUnavailable("The query has more than one statement.")
        elif style == "pyformat":
            token = token.replace("%", "%%")
        out.append(token)
    out.append(query[end:])
    check_reads(query)
    return "".join(out), names


READING_WORDS = ("SELECT", "WITH", "VALUES", "TABLE", "SHOW")


def check_reads(query: str) -> None:
    """A query must start with a word that reads data. The read-only transaction is the
    main protection; this stops other statements before they reach the server."""
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", query, flags=re.DOTALL)
    match = re.match(r"[\s(]*([A-Za-z]+)", text)
    if match is None or match.group(1).upper() not in READING_WORDS:
        raise SourceUnavailable("A query must read data: start it with SELECT or WITH.")


def query_parameters(query: str) -> list[str]:
    """The `:name` parameters of a query, in order, without `::` casts and quoted text."""
    try:
        _, names = convert(query)
    except SourceUnavailable:
        names = [m.group(1) for m in TOKENS.finditer(query) if m.group(1)]  # an invalid query
    return list(dict.fromkeys(names))


# ---------------------------------------------------------------- servers


def _bound(source: SqlSource, style: str) -> tuple[str, dict[str, str] | list[str]]:
    text, names = convert(source.query, style)
    values = parameters(source)
    missing = [n for n in dict.fromkeys(names) if n not in values]
    if missing:
        raise SourceUnavailable(f"The parameter :{missing[0]} has no value.")
    if style == "qmark":
        return text, [values[n] for n in names]
    return text, values


def _fetch(cursor, row_limit: int) -> Result:
    if cursor.description is None:
        raise SourceUnavailable("The query returns no columns.")
    names = [d[0] for d in cursor.description]
    return table(names, cursor.fetchmany(row_limit + 1), row_limit)


@contextlib.contextmanager
def _certificates(source: SqlSource) -> Iterator[str | None]:
    """The file of trusted certificates, when the connection checks the server (ADR-0053)."""
    if source.encryption != "verified":
        yield None
        return
    try:
        files = contextlib.ExitStack()
        file = files.enter_context(tls.trusted_certificates())
    except OSError as error:
        raise SourceUnavailable(f"The certificate cannot be checked: {error}.") from error
    with files:
        yield file


def _postgresql_tls(source: SqlSource, certificates: str | None) -> dict[str, str]:
    """libpq's settings. Kerberos encryption (GSS) is off when TLS is required, because
    libpq would use it instead and not check the certificate."""
    if source.encryption is None:
        return {}  # libpq uses TLS when the server offers it
    if source.encryption == "off":
        return {"sslmode": "disable", "gssencmode": "disable"}
    if source.encryption == "required":
        return {"sslmode": "require", "gssencmode": "disable"}
    return {"sslmode": "verify-full", "gssencmode": "disable", "sslrootcert": certificates or ""}


def _mysql_tls(source: SqlSource, certificates: str | None) -> dict[str, object]:
    if source.encryption is None:
        return {}  # PyMySQL 1.2 uses TLS when the server offers it
    if source.encryption == "off":
        return {"ssl_disabled": True}
    return {"ssl": tls.context(source.encryption == "verified", certificates)}


def read_postgresql(source: SqlSource, password: str | None, connect=None) -> Result:
    """Run the query on PostgreSQL in a read-only transaction with a time limit."""
    import psycopg

    connect = connect or psycopg.connect
    text, values = _bound(source, "pyformat")
    limit_ms = int(TIME_LIMIT * 1000)
    try:
        with _certificates(source) as certificates:
            connection = connect(
                host=source.host,
                port=source.port,
                dbname=source.database,
                user=source.user,
                password=password,
                connect_timeout=10,
                options=f"-c statement_timeout={limit_ms} -c default_transaction_read_only=on",
                **_postgresql_tls(source, certificates),
            )
    except psycopg.Error as error:
        raise SourceUnavailable(f"The connection failed: {_first_line(error)}") from error
    try:
        connection.read_only = True
        with connection.cursor() as cursor:
            # A prepared statement: the server itself refuses more than one statement, which
            # could otherwise end the read-only transaction (#416).
            cursor.execute(text, values, prepare=True)
            return _fetch(cursor, source.row_limit)
    except psycopg.Error as error:
        raise SourceUnavailable(f"The query failed: {_first_line(error)}") from error
    finally:
        _close(connection)


# INTO OUTFILE and INTO DUMPFILE write a file on the server, also in a read-only transaction.
# The words are refused everywhere, also in strings and comments: MySQL runs some comments,
# and how it reads a string depends on the settings of the server.
_MYSQL_FILE = re.compile(
    r"(?<![A-Za-z_$])INTO(?![\w$]).*?(?<![A-Za-z_$])(OUTFILE|DUMPFILE)(?![\w$])",
    re.IGNORECASE | re.DOTALL | re.ASCII,
)


def check_mysql(query: str) -> None:
    """Raise SourceUnavailable for a query that can write a file on the server (#420)."""
    if match := _MYSQL_FILE.search(query):
        raise SourceUnavailable(
            f"The query cannot use INTO {match.group(1).upper()}: it writes a file on the server."
        )


def read_mysql(source: SqlSource, password: str | None, connect=None) -> Result:
    """Run the query on MySQL or MariaDB in a read-only transaction with a time limit."""
    import pymysql

    connect = connect or pymysql.connect
    check_mysql(source.query)
    text, values = _bound(source, "pyformat")
    try:
        with _certificates(source) as certificates:
            connection = connect(
                host=source.host,
                port=source.port or 3306,
                user=source.user,
                password=password or "",
                database=source.database,
                connect_timeout=10,
                read_timeout=int(TIME_LIMIT) + 5,  # the server's limit comes first
                charset="utf8mb4",
                **_mysql_tls(source, certificates),
            )
    except pymysql.Error as error:
        raise SourceUnavailable(f"The connection failed: {_first_line(error)}") from error
    try:
        with connection.cursor() as cursor:
            for limit in (  # MySQL, then MariaDB: one of them knows the setting
                f"SET SESSION max_execution_time = {int(TIME_LIMIT * 1000)}",
                f"SET SESSION max_statement_time = {TIME_LIMIT:g}",
            ):
                with contextlib.suppress(pymysql.Error):
                    cursor.execute(limit)
            # DDL ends a transaction and runs outside it, so the session is read-only too:
            # then CREATE and DROP are refused as well.
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            cursor.execute("START TRANSACTION READ ONLY")
            cursor.execute(text, values)  # always with a dict, so `%%` means `%`
            return _fetch(cursor, source.row_limit)
    except pymysql.Error as error:
        raise SourceUnavailable(f"The query failed: {_first_line(error)}") from error
    finally:
        _close(connection)


# The ODBC options that a label can set (#418). Others could send the password to another
# server, load a library or write files. The server, the user and the driver have their own
# fields, which the user sees before the query runs.
ODBC_OPTIONS = {
    name.lower()
    for name in (
        "Encrypt", "TrustServerCertificate", "HostNameInCertificate", "SSLMode",
        "Trusted_Connection", "Authentication", "ApplicationIntent", "MultiSubnetFailover",
        "APP", "Port", "Charset", "ClientCharset", "TDS_Version", "Language", "ReadOnly",
    )
}  # fmt: skip
_ODBC_OPTION = re.compile(r"\s*([\w ]+?)\s*=\s*(\{(?:[^}]|\}\})*\}|[^;{}]*)(?:;|$)")


def odbc_options(text: str) -> list[tuple[str, str]]:
    """The `key=value;` pairs of a connection. Raises SourceUnavailable for an option that
    Freepine does not allow."""
    found: list[tuple[str, str]] = []
    text = text.strip().rstrip("; ")
    position = 0
    while position < len(text):
        match = _ODBC_OPTION.match(text, position)
        if match is None:
            raise SourceUnavailable(f"The ODBC options cannot be read: {text[position:][:60]!r}.")
        name, value = match.group(1), match.group(2).strip()
        if name.lower() not in ODBC_OPTIONS:
            raise SourceUnavailable(
                f"The ODBC option {name!r} is not allowed. Set it in a data source (DSN) of "
                "this computer, and use that."
            )
        if name.lower() in (n.lower() for n, _ in found):
            raise SourceUnavailable(f"The ODBC option {name!r} is there more than once.")
        found.append((name, value))
        position = match.end()
    return found


def check_odbc(source: SqlSource) -> None:
    """Raise SourceUnavailable for ODBC settings that Freepine does not allow. unixODBC
    loads a library when the driver is a file name: refuse that too (#418)."""
    odbc_options(source.options or "")
    name = source.odbc_driver or ""
    if re.search(r"[/\\]|\.(so|dll|dylib)\b", name, re.IGNORECASE):
        raise SourceUnavailable(
            f"The ODBC driver {name!r} is a file. Use the name of an installed driver."
        )


def odbc_connection_string(source: SqlSource, password: str | None) -> str:
    def quoted(value: str) -> str:
        return "{" + value.replace("}", "}}") + "}"

    check_odbc(source)
    parts = []
    if source.host:
        if source.odbc_driver:
            parts.append(f"DRIVER={quoted(source.odbc_driver)}")
        server = source.host + (f",{source.port}" if source.port else "")
        parts.append(f"SERVER={quoted(server)}")
        if source.database:
            parts.append(f"DATABASE={quoted(source.database)}")
    elif source.database:
        parts.append(f"DSN={quoted(source.database)}")
    if source.user:
        parts.append(f"UID={quoted(source.user)}")
    if password:
        parts.append(f"PWD={quoted(password)}")
    parts += [f"{name}={value}" for name, value in odbc_options(source.options or "")]
    return ";".join(parts)


def read_odbc(source: SqlSource, password: str | None, connect=None) -> Result:
    """Run the query through ODBC: a read-only connection with a query time limit."""
    connection_string = odbc_connection_string(source, password)
    if connect is None:
        try:
            import pyodbc
        except ImportError as error:
            raise SourceUnavailable(
                "ODBC is not available. On Linux, install unixODBC and the pyodbc package."
            ) from error
        connect = pyodbc.connect
        errors: tuple[type[BaseException], ...] = (pyodbc.Error,)
    else:
        errors = (Exception,)
    text, values = _bound(source, "qmark")
    try:
        connection = connect(connection_string, timeout=10, readonly=True, autocommit=False)
    except errors as error:
        raise SourceUnavailable(f"The connection failed: {_first_line(error)}") from error
    try:
        connection.timeout = int(TIME_LIMIT)
        cursor = connection.cursor()
        cursor.execute(text, values)
        return _fetch(cursor, source.row_limit)
    except errors as error:
        raise SourceUnavailable(f"The query failed: {_first_line(error)}") from error
    finally:
        _close(connection)


def _close(connection) -> None:
    """End the transaction and close. A connection that is already broken is fine."""
    with contextlib.suppress(Exception):
        connection.rollback()
    with contextlib.suppress(Exception):
        connection.close()


def _first_line(error: BaseException) -> str:
    return (str(error).strip().splitlines() or [type(error).__name__])[0]


SERVER_READERS = {"postgresql": read_postgresql, "mysql": read_mysql, "odbc": read_odbc}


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


def access(source: SqlSource) -> str:
    """What the query can do, for the question before it runs (#417). Promise only what
    Freepine can keep: a function or a procedure on a server can write."""
    if source.driver == "sqlite":
        return "Freepine opens the file read-only."
    protection = (
        "ODBC has no reliable protection against queries that change data."
        if source.driver == "odbc"
        else "Freepine uses a read-only transaction, but this does not stop every change."
    )
    user = f'the database user "{source.user}"' if source.user else "the database user"
    return (
        f"The query can do what {user} is allowed to do. {protection} "
        "Use a database user that can only read data."
    )


def details(source: SqlSource, document_dir: str | os.PathLike | None) -> list[str]:
    """What `place` leaves out and the user must see before a query runs or a password is
    sent (#418, #423): the full path of a SQLite file, and the ODBC settings."""
    if source.driver == "sqlite":
        first, *others = [str(p) for p in paths.candidates(source, document_dir)] or [source.path]
        return [f"File: {first}", *(f"If it is not there: {other}" for other in others)]
    found = []
    if source.driver == "odbc":
        if source.odbc_driver:
            found.append(f"ODBC driver: {source.odbc_driver}")
        if source.options:
            found.append(f"ODBC options: {source.options}")
    else:
        found.append(f"Encryption: {tls.NAMES[source.encryption]}")
    return found
