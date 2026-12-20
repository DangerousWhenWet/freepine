"""#326, ADR-0037: a driving source whose query takes a prompted field."""

import sqlite3

import pytest

from freepine.data import sql_source
from freepine.data.csv_source import Table
from freepine.data.dataset import NO_PASSWORD, UNTRUSTED, DataSet, Value
from freepine.data.sql_source import Result
from freepine.document.model import (
    LabelDocument,
    Media,
    Prompt,
    SqlParameter,
    SqlSource,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.printing import planner
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot

QUERY = "SELECT pn, qty FROM items WHERE wo = :wo AND site = :site ORDER BY pn"


@pytest.fixture
def folder(tmp_path):
    with sqlite3.connect(tmp_path / "items.db") as connection:
        connection.execute("CREATE TABLE items (wo TEXT, site TEXT, pn TEXT, qty TEXT)")
        rows = [("W1", "A", "PN-1", "2"), ("W1", "A", "PN-2", "1"), ("W2", "A", "PN-3", "5")]
        connection.executemany("INSERT INTO items VALUES (?, ?, ?, ?)", rows)
    connection.close()
    return tmp_path


def label(**source) -> LabelDocument:
    items = SqlSource(
        id="items", name="items", driver="sqlite", path="items.db", query=QUERY,
        parameters=[SqlParameter(name="wo", field="wo"), SqlParameter(name="site", field="site")],
    ) if not source else SqlSource(**source)  # fmt: skip
    fields = [
        Variable(id="wo", name="Work order", provisional="W2", prompt=Prompt(input="text")),
        Variable(id="site", name="Site", provisional="A"),  # a fixed value
        Variable(id="pn", name="PN", source="items", column="pn", provisional="PN-?"),
        Variable(id="qty", name="Qty", source="items", column="qty", provisional="0"),
    ]
    text = TextElement(x=1, y=1, width=40, height=8, runs=[VariableRun(variable="pn")])
    return LabelDocument(
        media=Media(width=50, height=12), sources=[items], variables=fields, elements=[text]
    )


def data_for(folder, document, trusted=True) -> DataSet:
    data = DataSet(document, folder, trust=lambda s: trusted)
    data.refresh()
    return data


def test_the_form_values_give_the_records(folder):
    document = label()
    assert document.driving_inputs() == ["wo"]  # "site" is fixed: not a form input
    data = data_for(folder, document)
    assert data.records() == 1  # the editor reads with the provisional "W2"
    read = data.read_driving({"wo": Value(" W1 ")})
    assert (read.status, read.count, read.inputs) == ("ready", 2, (("wo", "W1"),))
    form = data.with_driving(read)
    assert form.records() == 2
    assert [form.values(r)["pn"].text for r in (0, 1)] == ["PN-1", "PN-2"]
    assert data.records() == 1 and data.values(0)["pn"].text == "PN-3"  # editor unchanged
    assert read.matches({"wo": " W1 "}) and not read.matches({"wo": "W2"})


def test_waiting_for_input_no_rows_and_failure(folder):
    data = data_for(folder, label())
    for inputs in ({}, {"wo": Value("  ")}):
        read = data.read_driving(inputs)
        assert (read.status, read.missing, read.count) == ("needs-input", ("wo",), 0)
    empty = data.read_driving({"wo": "W9"})
    assert (empty.status, empty.count, empty.problem) == ("empty", 0, None)
    assert data.with_driving(empty).records() == 0
    untrusted = data_for(folder, label(), trusted=False).read_driving({"wo": "W1"})
    assert (untrusted.status, untrusted.problem) == ("failed", UNTRUSTED)
    broken = label()
    broken.sources[0].query = "SELECT pn FROM nowhere WHERE :wo = :site"
    failed = data_for(folder, broken).read_driving({"wo": "W1"})
    assert failed.status == "failed" and "no such table" in failed.problem


def test_reading_changes_nothing_in_the_data_set(folder):
    data = data_for(folder, label())
    before = dict(data.sources)
    data.read_driving({"wo": "W1"})
    assert data.sources == before


def job(document, data, inputs, read):
    snapshot = Snapshot(
        document, data.records(), data.values, inputs=inputs, driving=read
    )  # fmt: skip
    return planner.plan_snapshot(document, snapshot, Choices(records=[0]))


def test_the_planner_waits_for_a_current_read(folder):
    document = label()
    data = data_for(folder, document)
    assert job(document, data, {}, None).blocked() == (
        'Enter "Work order": the records come from it.'
    )
    inputs = {"wo": Value("W1")}
    assert job(document, data, inputs, None).blocked() == (
        "The records are not read yet for the values in the form."
    )
    stale = data.read_driving({"wo": "W2"})
    assert job(document, data, inputs, stale).blocked() == (
        "The records are not read yet for the values in the form."
    )
    read = data.read_driving(inputs)
    form = data.with_driving(read)
    assert job(document, form, inputs, read).blocked() is None
    empty = data.read_driving({"wo": "W9"})
    assert job(document, data, {"wo": Value("W9")}, empty).blocked() == (
        'No records: "items" has no rows for Work order "W9".'
    )
    document.sources[0].query = "SELECT pn FROM nowhere WHERE :wo = :site"
    failed = data_for(folder, document).read_driving(inputs)
    assert (
        job(document, data, inputs, failed)
        .blocked()
        .startswith("The records cannot be read: The query failed: no such table")
    )


def test_a_label_without_form_inputs_is_not_affected(folder):
    document = label()
    document.sources[0].parameters[0].field = None
    document.sources[0].parameters[0].value = "W1"
    assert document.driving_inputs() == []
    data = data_for(folder, document)
    assert data.records() == 2
    assert job(document, data, {}, None).blocked() is None
    with pytest.raises(ValueError, match="does not take values from the form"):
        data.read_driving({})


def test_a_server_query_needs_its_password(folder, monkeypatch):
    def read(source, password):
        value = {p.name: p.value for p in source.parameters}["wo"]
        return Result(Table(("pn", "qty"), (("PN-1", "2"),) if value == "W1" else ()))

    monkeypatch.setitem(sql_source.SERVER_READERS, "postgresql", read)
    server = dict(
        id="items", name="items", driver="postgresql", host="db.example", database="stock",
        query=QUERY,
        parameters=[SqlParameter(name="wo", field="wo"), SqlParameter(name="site", field="site")],
    )  # fmt: skip
    data = DataSet(label(**server), folder, trust=lambda s: True)
    assert data.read_driving({"wo": "W1"}).count == 1  # no user: no password needed
    with_user = DataSet(label(**server, user="labels"), folder, trust=lambda s: True)
    read_ = with_user.read_driving({"wo": "W1"})
    assert (read_.status, read_.problem) == ("failed", NO_PASSWORD)
