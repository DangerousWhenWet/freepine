"""Issue #135, ADR-0028: PostgreSQL, MySQL and ODBC sources, with keyring passwords.

The drivers are tested with fake connections. Real servers are used only when these
are set: FREEPINE_TEST_POSTGRES and FREEPINE_TEST_MYSQL as user:password@host:port/db.
"""

import os
import sys
from decimal import Decimal
from urllib.parse import urlsplit

import psycopg
import pymysql
import pytest
from keyring.errors import KeyringError
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.data import credentials, sql_source
from freepine.data.csv_source import SourceUnavailable, Table
from freepine.data.dataset import NO_PASSWORD, READING, DataSet
from freepine.data.sql_source import Result, convert, odbc_connection_string
from freepine.data.trust import TrustStore
from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import (
    LabelDocument,
    Media,
    SqlParameter,
    SqlSource,
    Variable,
)


def server(driver="postgresql", **changes) -> SqlSource:
    fields = {
        "id": "stock",
        "name": "Stock",
        "driver": driver,
        "host": "db.lan",
        "port": 5432,
        "database": "stock",
        "user": "labels",
        "query": "SELECT pn, price FROM parts WHERE lot = :lot AND pn LIKE 'PN%'",
        "parameters": [SqlParameter(name="lot", value="A")],
        **changes,
    }
    return SqlSource(**fields)


# ---------------------------------------------------------------- the query


def test_convert_for_each_driver():
    query = "SELECT a::int, '50%' FROM t WHERE lot = :lot AND b = :b AND c = :lot -- :x"
    assert convert(query, "pyformat") == (
        "SELECT a::int, '50%%' FROM t WHERE lot = %(lot)s AND b = %(b)s AND c = %(lot)s -- :x",
        ["lot", "b", "lot"],
    )
    assert convert(query, "qmark")[0] == (
        "SELECT a::int, '50%' FROM t WHERE lot = ? AND b = ? AND c = ? -- :x"
    )
    assert convert("SELECT 1;  -- done\n")[0] == "SELECT 1;  -- done\n"
    assert convert("SELECT ';' AS semicolon")[0] == "SELECT ';' AS semicolon"


@pytest.mark.parametrize(
    "query", ["SELECT 1; DELETE FROM t", "SELECT 1;\nSELECT 2", "SELECT 1; 'x'"]
)
def test_more_than_one_statement_is_refused(query):
    with pytest.raises(SourceUnavailable, match="more than one statement"):
        convert(query)


@pytest.mark.parametrize(
    "query",
    ["DELETE FROM t", "  -- note\n DROP TABLE t", "CALL purge()", "SET x = 1", ""],
)
def test_only_reading_statements_can_run(query):
    with pytest.raises(SourceUnavailable, match="A query must read data"):
        convert(query)


@pytest.mark.parametrize(
    "query",
    ["select 1", "/* c */ (SELECT 1)", "WITH a AS (SELECT 1) SELECT * FROM a", "SHOW TABLES"],
)
def test_reading_statements_pass(query):
    convert(query)


# ---------------------------------------------------------------- fake drivers


class FakeCursor:
    def __init__(self, log, rows, description=(("pn",), ("price",)), fail=None):
        self.log, self.rows, self.description, self.fail = log, rows, description, fail

    def execute(self, query, values=None, prepare=None):
        if prepare is not None:
            self.log.append(("prepare", prepare))
        self.log.append(("execute", query, values))
        if self.fail and self.fail[0] in query:
            raise self.fail[1]

    def fetchmany(self, size):
        self.log.append(("fetchmany", size))
        return self.rows[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, log, rows, fail=None):
        self.log, self.rows, self.fail = log, rows, fail

    def cursor(self):
        return FakeCursor(self.log, self.rows, fail=self.fail)

    def rollback(self):
        self.log.append(("rollback",))

    def close(self):
        self.log.append(("close",))

    def __setattr__(self, name, value):
        if name in ("read_only", "timeout"):
            self.log.append(("set", name, value))
        super().__setattr__(name, value)


def fake_connect(log, rows, fail=None):
    def connect(*args, **kwargs):
        log.append(("connect", args, kwargs))
        return FakeConnection(log, rows, fail)

    return connect


ROWS = [("PN-1", Decimal("1.50")), ("PN-2", None)]


def test_postgresql_runs_read_only_with_a_time_limit():
    log = []
    result = sql_source.read_postgresql(server(), "secret", fake_connect(log, ROWS))
    assert result.table.rows == (("PN-1", "1.50"), ("PN-2", ""))
    _, _, kwargs = log[0]
    assert (kwargs["host"], kwargs["dbname"], kwargs["user"], kwargs["password"]) == (
        "db.lan",
        "stock",
        "labels",
        "secret",
    )
    assert "-c statement_timeout=30000" in kwargs["options"]
    assert "-c default_transaction_read_only=on" in kwargs["options"]
    assert ("set", "read_only", True) in log
    assert ("prepare", True) in log  # the server refuses more than one statement
    assert (
        "execute",
        "SELECT pn, price FROM parts WHERE lot = %(lot)s AND pn LIKE 'PN%%'",
        {"lot": "A"},
    ) in log
    assert ("fetchmany", 10001) in log
    assert log[-2:] == [("rollback",), ("close",)]


def test_postgresql_errors_are_problems():
    def refuse(**kwargs):
        raise psycopg.OperationalError("connection refused\nIs the server running?")

    with pytest.raises(SourceUnavailable, match=r"^The connection failed: connection refused$"):
        sql_source.read_postgresql(server(), "x", refuse)
    log = []
    fail = ("FROM parts", psycopg.errors.UndefinedTable('relation "parts" does not exist'))
    with pytest.raises(SourceUnavailable, match='The query failed: relation "parts"'):
        sql_source.read_postgresql(server(), "x", fake_connect(log, ROWS, fail))
    assert log[-2:] == [("rollback",), ("close",)]


def test_mysql_runs_in_a_read_only_transaction():
    log = []
    fail = ("max_execution_time", pymysql.err.OperationalError(1193, "Unknown variable"))
    source = server("mysql", port=None)
    result = sql_source.read_mysql(source, None, fake_connect(log, ROWS, fail))
    assert result.table.columns == ("pn", "price")
    _, _, kwargs = log[0]
    assert (kwargs["port"], kwargs["password"], kwargs["read_timeout"]) == (3306, "", 35)
    statements = [entry[1] for entry in log if entry[0] == "execute"]
    assert statements == [
        "SET SESSION max_execution_time = 30000",
        "SET SESSION max_statement_time = 30",
        "SET SESSION TRANSACTION READ ONLY",
        "START TRANSACTION READ ONLY",
        "SELECT pn, price FROM parts WHERE lot = %(lot)s AND pn LIKE 'PN%%'",
    ]
    assert log[-2:] == [("rollback",), ("close",)]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 'x' INTO OUTFILE '/tmp/fp.txt'",
        "SELECT 'x' into\n dumpfile '/tmp/fp.txt'",
        "SELECT 'x' INTO/* c */OUTFILE '/tmp/fp.txt'",
        "SELECT 'x' INTO # c\n OUTFILE '/tmp/fp.txt'",
        "SELECT 'x' /*!50000INTO OUTFILE '/tmp/fp.txt' */",
        "SELECT 'x' /*M! INTO */ /*! OUTFILE '/tmp/fp.txt' */",
        r"SELECT '\'' INTO OUTFILE '/tmp/fp.txt' -- '",
    ],
)
def test_mysql_queries_that_write_a_file_never_reach_the_server(query):
    log = []
    with pytest.raises(SourceUnavailable, match="writes a file on the server"):
        sql_source.read_mysql(with_query(server("mysql"), query), "x", fake_connect(log, ROWS))
    assert log == []


@pytest.mark.parametrize(
    "query", ["SELECT outfile, into_stock FROM t", "SELECT pn FROM t WHERE note = 'put into box'"]
)
def test_mysql_queries_with_similar_words_run(query):
    source = with_query(server("mysql"), query)
    assert sql_source.read_mysql(source, "x", fake_connect([], ROWS)).table.rows


@pytest.mark.parametrize("driver", ["postgresql", "mysql", "odbc"])
def test_the_question_does_not_promise_that_a_server_is_safe(driver):
    text = sql_source.access(server(driver))
    assert 'the database user "labels" is allowed to do' in text
    assert "Use a database user that can only read data." in text


def test_odbc_uses_a_read_only_connection_and_positional_parameters():
    log = []
    source = server(
        "odbc", odbc_driver="ODBC Driver 18 for SQL Server", port=1433, options="Encrypt=yes;"
    )
    sql_source.read_odbc(source, "p}w", fake_connect(log, ROWS))
    args, kwargs = log[0][1], log[0][2]
    assert args == (
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER={db.lan,1433};DATABASE={stock};"
        "UID={labels};PWD={p}}w};Encrypt=yes",
    )
    assert (kwargs["readonly"], kwargs["timeout"]) == (True, 10)
    assert ("set", "timeout", 30) in log
    assert ("execute", "SELECT pn, price FROM parts WHERE lot = ? AND pn LIKE 'PN%'", ["A"]) in log


def test_odbc_with_a_dsn():
    source = server("odbc", host=None, port=None, database="Warehouse", user=None)
    assert odbc_connection_string(source, None) == "DSN={Warehouse}"


def test_odbc_says_when_it_is_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyodbc", None)
    with pytest.raises(SourceUnavailable, match="ODBC is not available"):
        sql_source.read_odbc(server("odbc"), None)


def test_a_missing_parameter_value_is_a_problem():
    with pytest.raises(SourceUnavailable, match=r"The parameter :lot has no value\."):
        sql_source.read_postgresql(server(parameters=[]), None, fake_connect([], ROWS))


# ---------------------------------------------------------------- passwords


def test_the_keyring_entry_names_the_connection_not_the_query(memory_keyring):
    source = server()
    assert credentials.account(source) == "postgresql://labels@db.lan:5432/stock"
    assert credentials.get(source) is None
    credentials.store(source, "secret")
    assert memory_keyring.passwords == {("Freepine", credentials.account(source)): "secret"}
    assert credentials.get(server(query="SELECT 1")) == "secret"  # same connection
    assert credentials.needs_password(source)
    assert not credentials.needs_password(server(user=None))


def test_keyring_errors(memory_keyring, monkeypatch):
    def broken(*args):
        raise KeyringError("no backend")

    monkeypatch.setattr(memory_keyring, "get_password", broken)
    monkeypatch.setattr(memory_keyring, "set_password", broken)
    assert credentials.get(server()) is None
    with pytest.raises(credentials.CredentialsError, match="cannot be saved"):
        credentials.store(server(), "x")


def test_a_password_is_never_in_the_file(tmp_path, memory_keyring):
    credentials.store(server(), "secret")
    document = LabelDocument(media=Media(kind="tape", width=50, height=12), sources=[server()])
    container.save(DocumentPackage(document), tmp_path / "a.fpine")
    import zipfile

    with zipfile.ZipFile(tmp_path / "a.fpine") as package:
        assert b"secret" not in package.read("document.json")


# ---------------------------------------------------------------- reading


@pytest.fixture
def fake_postgresql(monkeypatch):
    calls = []

    def read(source, password):
        calls.append(password)
        return Result(Table(("pn",), (("PN-1",), ("PN-2",))))

    monkeypatch.setitem(sql_source.SERVER_READERS, "postgresql", read)
    return calls


def label(source: SqlSource) -> LabelDocument:
    return LabelDocument(
        media=Media(kind="tape", width=50, height=12),
        sources=[source],
        variables=[Variable(id="pn", name="PN", source=source.id, column="pn")],
    )


def test_a_server_needs_its_password(fake_postgresql, memory_keyring):
    document = label(server())
    data = DataSet(document, None, trust=lambda s: True, password=credentials.get)
    data.refresh()
    state = data.sources["stock"]
    assert (state.needs_password, state.problem) == (True, NO_PASSWORD)
    assert fake_postgresql == []
    credentials.store(server(), "secret")
    data.refresh()
    assert data.record_count("stock") == 2
    assert fake_postgresql == ["secret"]


def test_background_reads_are_pending_and_stale_results_are_dropped(fake_postgresql):
    document = label(server(user=None))
    data = DataSet(document, None, trust=lambda s: True, background=True)
    data.refresh()
    assert (data.sources["stock"].pending, data.sources["stock"].problem) == (True, READING)
    (source,) = data.pending()
    state = data.read_pending(source)
    document.sources[0] = server(user=None, query="SELECT pn FROM other")
    assert not data.store(source, state)  # the source changed meanwhile
    assert data.store(document.sources[0], data.read_pending(document.sources[0]))
    assert data.record_count("stock") == 2


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_opening_asks_for_the_password_then_reads_in_the_background(
    fake_postgresql, memory_keyring, tmp_path
):
    path = tmp_path / "stock.fpine"
    container.save(DocumentPackage(label(server())), path)
    TrustStore().add(server(), tmp_path)  # trusted, but this computer has no password
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see(marker="password-dialog")
            await user.should_see("PostgreSQL: labels@db.lan:5432/stock")
            widget(user, "password-field").value = "secret"
            user.find(marker="password-ok").click()
            await user.should_not_see(marker="password-dialog")
            await user.should_see("1 / 2")
            assert fake_postgresql == ["secret"]
            assert credentials.get(server()) == "secret"
    finally:
        app.set_document(None)


async def test_the_editor_tests_with_the_password_and_saves_it(fake_postgresql, memory_keyring):
    app.set_document(None)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            user.find(marker="add-sql").click()
            await user.should_see(marker="sql-dialog")
            widget(user, "sql-driver").value = "postgresql"
            await user.should_see(marker="sql-password")
            widget(user, "sql-host").value = "db.lan"
            widget(user, "sql-database").value = "stock"
            widget(user, "sql-user").value = "labels"
            widget(user, "sql-password").value = "secret"
            widget(user, "sql-encryption").value = "verified"
            widget(user, "sql-query").value = "SELECT pn FROM parts"
            user.find(marker="sql-test").click()
            await user.should_see("2 rows returned")
            user.find(marker="sql-toggle").click()
            assert widget(user, "sql-preview").columns[0]["label"] == "pn"
            assert fake_postgresql == ["secret"]
            user.find(marker="sql-save").click()
            await user.should_not_see(marker="sql-dialog")
            (source,) = app._current_session().document.sources
            assert source.encryption == "verified"
            assert credentials.get(source) == "secret"
            assert "secret" not in source.model_dump_json()
            await user.should_see("2 records")
    finally:
        app.set_document(None)


# ---------------------------------------------------------------- real servers


def from_url(variable: str, driver: str) -> tuple[SqlSource, str]:
    url = urlsplit("//" + os.environ[variable])
    source = SqlSource(
        name="Real",
        driver=driver,
        host=url.hostname,
        port=url.port,
        database=url.path.lstrip("/") or None,
        user=url.username,
        query="SELECT 1 AS one, :word AS word",
        parameters=[SqlParameter(name="word", value="hello")],
    )
    return source, url.password or ""


@pytest.fixture
def server_only(monkeypatch):
    """Switch off the reading-word check, to test the server's read-only transaction."""
    monkeypatch.setattr(sql_source, "check_reads", lambda query: None)


needs_postgres = pytest.mark.skipif(
    "FREEPINE_TEST_POSTGRES" not in os.environ,
    reason="no PostgreSQL server: see tests/servers/compose.yaml",
)


@pytest.fixture
def postgres() -> tuple[SqlSource, str]:
    return from_url("FREEPINE_TEST_POSTGRES", "postgresql")


def with_query(source: SqlSource, query: str, **values: str) -> SqlSource:
    parameters = [SqlParameter(name=n, value=v) for n, v in values.items()]
    return source.model_copy(update={"query": query, "parameters": parameters})


@needs_postgres
def test_real_postgresql(postgres):
    source, password = postgres
    assert sql_source.read_postgresql(source, password).table.rows == (("1", "hello"),)


@needs_postgres
@pytest.mark.parametrize(
    "query",
    [
        "CREATE TABLE freepine_test (a int)",
        "INSERT INTO parts (pn, description) VALUES ('X', 'x')",
        "UPDATE parts SET bin = 'Z'",
        "SELECT pn FROM parts FOR UPDATE",
        "WITH gone AS (DELETE FROM parts RETURNING pn) SELECT * FROM gone",
    ],
)
def test_real_postgresql_is_read_only(postgres, query, server_only):
    source, password = postgres
    with pytest.raises(SourceUnavailable, match="read-only transaction"):
        sql_source.read_postgresql(with_query(source, query), password)


@needs_postgres
@pytest.mark.parametrize(
    "query",
    [
        "SELECT $$'$$ AS a; COMMIT; BEGIN READ WRITE; "
        "INSERT INTO parts (pn, description) VALUES ('X', 'x'); COMMIT; SELECT $$'$$",
        "SELECT $$'$$ AS a; COMMIT; BEGIN READ WRITE; "
        "COPY parts (pn, description) FROM PROGRAM 'printf \"X\\tx\"'; COMMIT; SELECT $$'$$",
    ],
)
def test_real_postgresql_refuses_more_statements(postgres, query):
    source, password = postgres
    with pytest.raises(SourceUnavailable, match="multiple commands"):
        sql_source.read_postgresql(with_query(source, query), password)
    count = with_query(source, "SELECT count(*) FROM parts")
    assert sql_source.read_postgresql(count, password).table.rows == (("4",),)


@needs_postgres
def test_real_postgresql_reads_with_show_and_values(postgres):
    source, password = postgres
    for query in ("SHOW transaction_read_only", "VALUES ('on')", "SELECT 'on';"):
        table = sql_source.read_postgresql(with_query(source, query), password).table
        assert table.rows == (("on",),)


@needs_postgres
def test_real_postgresql_values_become_text(postgres):
    source, password = postgres
    query = "SELECT pn, price, made, bin, photo FROM parts WHERE lot = :lot ORDER BY pn"
    result = sql_source.read_postgresql(with_query(source, query, lot="2027-01"), password)
    assert result.table.columns == ("pn", "price", "made", "bin", "photo")
    assert result.table.rows == (
        ("007", "1.50", "2027-01-15", "", ""),  # leading zeros, NULL
        ("PN-0003", "0.05", "", "A-03", ""),
    )
    assert result.warnings == ["Binary data cannot be used: column 'photo'."]


@needs_postgres
def test_real_postgresql_casts_percent_and_the_row_limit(postgres):
    source, password = postgres
    query = "SELECT pn, price::text AS p FROM parts WHERE description LIKE '%M6%' ORDER BY pn"
    rows = sql_source.read_postgresql(with_query(source, query), password).table.rows
    assert [r[0] for r in rows] == ["PN-0001", "PN-0002", "PN-0003"]
    many = with_query(source, "SELECT generate_series(1, 150) AS n").model_copy(
        update={"row_limit": 100}
    )
    result = sql_source.read_postgresql(many, password)
    assert len(result.table.rows) == 100
    assert result.warnings == ["The query returns more than 100 rows. Using the first 100."]


@needs_postgres
def test_real_postgresql_time_limit(postgres, monkeypatch):
    monkeypatch.setattr(sql_source, "TIME_LIMIT", 0.5)
    source, password = postgres
    with pytest.raises(SourceUnavailable, match="statement timeout"):
        sql_source.read_postgresql(with_query(source, "SELECT pg_sleep(3)"), password)


@needs_postgres
def test_real_postgresql_errors(postgres):
    source, password = postgres
    with pytest.raises(SourceUnavailable, match=r"^The connection failed: .*password"):
        sql_source.read_postgresql(source, "wrong")
    with pytest.raises(SourceUnavailable, match='relation "nope" does not exist'):
        sql_source.read_postgresql(with_query(source, "SELECT * FROM nope"), password)


@needs_postgres
def test_real_postgresql_through_the_data_layer(postgres, memory_keyring):
    source, password = postgres
    sql = with_query(source, "SELECT pn, description FROM parts ORDER BY pn")
    credentials.store(sql, password)
    document = label(sql)
    data = DataSet(document, None, trust=lambda s: True, password=credentials.get, background=True)
    data.refresh()
    (pending,) = data.pending()
    assert data.store(pending, data.read_pending(pending))
    assert data.record_count(sql.id) == 4
    assert data.values(0)["pn"].text == "007"


needs_mysql = pytest.mark.skipif(
    "FREEPINE_TEST_MYSQL" not in os.environ,
    reason="no MySQL or MariaDB server: see tests/servers/compose.yaml",
)


@pytest.fixture
def mysql() -> tuple[SqlSource, str]:
    return from_url("FREEPINE_TEST_MYSQL", "mysql")


def mysql_count(source: SqlSource, password: str) -> str:
    query = "SELECT count(*) FROM information_schema.tables WHERE table_schema = DATABASE()"
    return sql_source.read_mysql(with_query(source, query), password).table.rows[0][0]


@needs_mysql
def test_real_mysql(mysql):
    source, password = mysql
    assert sql_source.read_mysql(source, password).table.rows == (("1", "hello"),)


@needs_mysql
@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO parts (pn, description) VALUES ('X', 'x')",
        "UPDATE parts SET bin = 'Z'",
        "DELETE FROM parts",
        "CREATE TABLE freepine_test (a int)",  # DDL commits the transaction first
        "DROP TABLE parts",
    ],
)
def test_real_mysql_is_read_only(mysql, query, server_only):
    source, password = mysql
    tables = mysql_count(source, password)
    with pytest.raises(SourceUnavailable, match="READ ONLY"):
        sql_source.read_mysql(with_query(source, query), password)
    assert mysql_count(source, password) == tables
    rows = sql_source.read_mysql(with_query(source, "SELECT count(*) FROM parts"), password)
    assert rows.table.rows == (("4",),)


@needs_mysql
def test_real_mysql_values_become_text(mysql):
    source, password = mysql
    query = "SELECT pn, price, made, bin, photo FROM parts WHERE lot = :lot ORDER BY pn"
    result = sql_source.read_mysql(with_query(source, query, lot="2027-01"), password)
    assert result.table.rows == (
        ("007", "1.50", "2027-01-15", "", ""),
        ("PN-0003", "0.05", "", "A-03", ""),
    )
    assert result.warnings == ["Binary data cannot be used: column 'photo'."]


@needs_mysql
def test_real_mysql_percent_and_the_row_limit(mysql):
    source, password = mysql
    query = "SELECT pn FROM parts WHERE description LIKE '%M6%' ORDER BY pn"
    rows = sql_source.read_mysql(with_query(source, query), password).table.rows
    assert [r[0] for r in rows] == ["PN-0001", "PN-0002", "PN-0003"]
    many = with_query(source, "SELECT seq FROM seq_1_to_150").model_copy(update={"row_limit": 100})
    result = sql_source.read_mysql(many, password)
    assert len(result.table.rows) == 100
    assert result.warnings == ["The query returns more than 100 rows. Using the first 100."]


@needs_mysql
def test_real_mysql_time_limit(mysql, monkeypatch):
    monkeypatch.setattr(sql_source, "TIME_LIMIT", 1)
    source, password = mysql
    with pytest.raises(SourceUnavailable, match="max_statement_time exceeded"):
        sql_source.read_mysql(with_query(source, "SELECT SLEEP(5) FROM parts"), password)


@needs_mysql
def test_real_mysql_errors(mysql):
    source, password = mysql
    with pytest.raises(SourceUnavailable, match=r"^The connection failed: .*Access denied"):
        sql_source.read_mysql(source, "wrong")
    with pytest.raises(SourceUnavailable, match="doesn't exist"):
        sql_source.read_mysql(with_query(source, "SELECT * FROM nope"), password)
