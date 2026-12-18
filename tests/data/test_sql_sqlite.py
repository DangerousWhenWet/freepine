"""Issue #132, ADR-0028: SQL sources, read from SQLite."""

import sqlite3
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from pydantic import ValidationError

from open_label.data import sql_source
from open_label.data.csv_source import SourceUnavailable
from open_label.data.dataset import DataSet
from open_label.document import from_json, to_json
from open_label.document.model import (
    LabelDocument,
    Media,
    SqlParameter,
    SqlSource,
    Variable,
)


@pytest.fixture
def parts_db(tmp_path):
    path = tmp_path / "parts.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE parts (pn TEXT, qty INTEGER, price REAL, lot TEXT, img BLOB)")
        db.executemany(
            "INSERT INTO parts VALUES (?, ?, ?, ?, ?)",
            [
                ("007", 3, 1.5, "A", None),
                ("008", None, 2.0, "B", b"\x89PNG"),
                ("009", 12, 0.25, "A", None),
            ],
        )
    db.close()
    return path


def source(query: str, **changes) -> SqlSource:
    return SqlSource(name="Parts", driver="sqlite", path="parts.db", query=query, **changes)


def test_values_become_text():
    assert sql_source.text(None) == ""
    assert sql_source.text(True) == "true"
    assert sql_source.text(12) == "12"
    assert sql_source.text(2.0) == "2"
    assert sql_source.text(0.1) == "0.1"
    assert sql_source.text(Decimal("12.50")) == "12.50"
    assert sql_source.text(Decimal("1E+2")) == "100"
    assert sql_source.text(date(2026, 12, 18)) == "2026-12-18"
    assert sql_source.text(datetime(2026, 12, 18, 9, 5)) == "2026-12-18 09:05:00"
    assert sql_source.text(time(9, 5)) == "09:05:00"
    assert sql_source.text("007") == "007"


def test_read_a_query_with_a_parameter(parts_db):
    query = "SELECT pn, qty, price FROM parts WHERE lot = :lot ORDER BY pn"
    result = sql_source.read_sqlite(
        source(query, parameters=[SqlParameter(name="lot", value="A")]), parts_db
    )
    assert result.table.columns == ("pn", "qty", "price")
    assert result.table.rows == (("007", "3", "1.5"), ("009", "12", "0.25"))
    assert result.warnings == []


def test_null_is_empty_and_binary_columns_are_a_warning(parts_db):
    result = sql_source.read_sqlite(source("SELECT pn, qty, img FROM parts ORDER BY pn"), parts_db)
    assert result.table.rows[1] == ("008", "", "")
    assert result.warnings == ["Binary data cannot be used: column 'img'."]


def test_the_row_limit_cuts_the_result(parts_db):
    result = sql_source.read_sqlite(source("SELECT pn FROM parts", row_limit=100), parts_db)
    assert len(result.table.rows) == 3
    many = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n LIMIT 150) SELECT i FROM n"
    )
    result = sql_source.read_sqlite(source(many, row_limit=100), parts_db)
    assert len(result.table.rows) == 100
    assert result.warnings == ["The query returns more than 100 rows. Using the first 100."]


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("DELETE FROM parts", "The query failed: attempt to write a readonly database"),
        ("SELECT 1; SELECT 2", "The query failed: You can only execute one statement at a time."),
        ("SELECT nope FROM parts", "The query failed: no such column: nope"),
        (
            "SELECT pn FROM parts WHERE lot = :lot",
            "The query failed: You did not supply a value for binding parameter :lot.",
        ),
    ],
)
def test_errors_and_writes_are_refused(parts_db, query, message):
    with pytest.raises(SourceUnavailable) as caught:
        sql_source.read_sqlite(source(query), parts_db)
    assert str(caught.value) == message
    with sqlite3.connect(parts_db) as db:
        assert db.execute("SELECT count(*) FROM parts").fetchone() == (3,)
    db.close()


def test_the_time_limit_stops_a_long_query(parts_db):
    endless = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n"
    )
    with pytest.raises(SourceUnavailable, match=r"took longer than 0.2 seconds"):
        sql_source.read_sqlite(source(endless), parts_db, time_limit=0.2)


def test_a_sql_source_feeds_fields_and_round_trips(parts_db):
    sql = source("SELECT pn, lot FROM parts ORDER BY pn")
    document = LabelDocument(
        media=Media(kind="tape", width=50, height=12),
        sources=[sql],
        variables=[Variable(id="pn", name="PN", source=sql.id, column="pn")],
    )
    assert from_json(to_json(document)) == document
    data = DataSet(document, parts_db.parent, trust=lambda source: True)
    data.refresh()
    assert data.record_count(sql.id) == 3
    assert data.values(2)["pn"].text == "009"
    parts_db.unlink()
    data.refresh_source(sql.id)
    assert data.sources[sql.id].problem == "parts.db was not found."
    assert data.values(0)["pn"].provisional


def test_model_rules():
    with pytest.raises(ValidationError, match="SQLite source has a path"):
        SqlSource(name="X", driver="sqlite", query="SELECT 1")
    with pytest.raises(ValidationError, match="SQLite source has a path"):
        SqlSource(name="X", driver="postgresql", path="a.db", query="SELECT 1")
    with pytest.raises(ValidationError, match="unique"):
        source("SELECT 1", parameters=[SqlParameter(name="a"), SqlParameter(name="a")])
    with pytest.raises(ValidationError):
        SqlParameter(name="1st")
    with pytest.raises(ValidationError):
        source("SELECT 1", row_limit=500)


def test_place_names_the_server():
    assert sql_source.place(source("SELECT 1")) == "SQLite: parts.db"
    server = SqlSource(
        name="P",
        driver="postgresql",
        host="db.lan",
        port=5432,
        database="stock",
        user="labels",
        query="SELECT 1",
    )
    assert sql_source.place(server) == "PostgreSQL: labels@db.lan:5432/stock"


def test_other_drivers_say_they_are_not_supported_yet():
    server = SqlSource(name="P", driver="mysql", host="db.lan", query="SELECT 1")
    document = LabelDocument(media=Media(kind="tape", width=50, height=12), sources=[server])
    data = DataSet(document, None, trust=lambda source: True)
    data.refresh()
    assert data.sources[server.id].problem == "MySQL or MariaDB is not supported yet."
