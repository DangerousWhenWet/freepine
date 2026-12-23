"""ADR-0037, #252: SQL parameters that take a field's value."""

import asyncio
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest
from nicegui.testing import user_simulation
from pydantic import ValidationError

from freepine import app, files
from freepine.data import dataset, sql_source
from freepine.data.csv_source import Table
from freepine.data.dataset import TOO_MANY_KEYS, WAITING_KEY, DataSet
from freepine.data.sql_source import Result
from freepine.data.trust import TrustStore
from freepine.document import container, load
from freepine.document.model import (
    CsvSource,
    LabelDocument,
    Lookup,
    Media,
    Prompt,
    SqlParameter,
    SqlSource,
    Variable,
    VariableRun,
)
from freepine.printing import planner
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot

EXAMPLES = Path(__file__).parent.parent.parent / "examples"
QUERY = "SELECT weight FROM weights WHERE pn = :pn"


@pytest.fixture
def folder(tmp_path):
    for name in ("part-label.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    with sqlite3.connect(tmp_path / "weights.db") as connection:
        connection.execute("CREATE TABLE weights (pn TEXT, weight TEXT)")
        rows = [("PN-0001", "5 g"), ("PN-0002", "7 g"), ("PN-0002", "9 g"), ("X", "1 g")]
        connection.executemany("INSERT INTO weights VALUES (?, ?)", rows)
    connection.close()
    return tmp_path


def with_query(folder: Path, source: SqlSource) -> tuple[LabelDocument, Variable]:
    """The example label with `source` as a lookup and its "Weight" field on the label."""
    document = load(folder / "part-label.fpine").document
    document.sources.append(source)
    weight = Variable(name="Weight", source=source.id, column="weight", provisional="? g")
    document.variables.append(weight)
    document.elements[0].runs.append(VariableRun(variable=weight.id))
    document.check()
    return document, weight


def sqlite_lookup(**changes) -> SqlSource:
    fields = {
        "id": "w",
        "name": "weights",
        "driver": "sqlite",
        "path": "weights.db",
        "query": QUERY,
        "parameters": [SqlParameter(name="pn", field="part-number")],
        "lookup": Lookup(),
    }
    return SqlSource(**(fields | changes))


def test_a_lookup_query_runs_once_for_each_value(folder, monkeypatch):
    document, weight = with_query(folder, sqlite_lookup())
    assert document.incomplete_lookups() == []  # no key column needed
    runs = []
    original = sql_source.run
    monkeypatch.setattr(
        sql_source, "run", lambda s, *a: runs.append(s.parameters[0].value) or original(s, *a)
    )
    data = DataSet(document, folder, trust=lambda s: True)
    data.refresh()
    provisional = next(v for v in document.variables if v.id == "part-number").provisional
    assert runs == [provisional]  # the editor reads with the provisional value
    values = [data.values(r)[weight.id] for r in (0, 1, 1, 3)]
    assert [v.text for v in values] == ["5 g", "7 g", "7 g", ""]  # the first row
    assert values[3].no_match
    assert values[3].problem == 'weights has no row for :pn "PN-0042".'
    assert runs[1:] == ["PN-0001", "PN-0002", "PN-0042"]  # PN-0002 ran once
    data.refresh_source("w")
    data.values(1)
    assert runs[-1] == "PN-0002"  # read again: the results are forgotten


def test_a_lookup_query_can_also_match_a_key_column(folder):
    source = sqlite_lookup(
        query="SELECT pn, weight FROM weights WHERE pn >= :pn",
        lookup=Lookup(key_column="pn", key_field="part-number"),
    )
    document, weight = with_query(folder, source)
    data = DataSet(document, folder, trust=lambda s: True)
    data.refresh()
    assert data.values(1)[weight.id].text == "7 g"
    assert data.values(3)[weight.id].problem == (
        'weights has no row for PartNumber "PN-0042" (:pn "PN-0042").'
    )
    assert data.duplicate_warnings() == []  # each record has its own result


def test_more_than_the_key_limit_stops_and_blocks_the_job(folder, monkeypatch):
    monkeypatch.setattr(dataset, "KEY_LIMIT", 2)
    monkeypatch.setattr(planner, "KEY_LIMIT", 2)
    document, weight = with_query(folder, sqlite_lookup())
    data = DataSet(document, folder, trust=lambda s: True)
    data.refresh()
    assert data.values(2)[weight.id].text == ""  # PN-0003 has no row: a query ran
    assert data.values(1)[weight.id].text == "7 g"
    third = data.values(0)[weight.id]
    assert (third.provisional, third.problem) == (True, TOO_MANY_KEYS)
    job = planner.plan(document, data.values, 4, Choices(records=[0, 1, 2]))
    assert job.blocked() == (
        'The lookup source "weights" would run its query for 3 different values. The limit '
        "is 2: use a key column instead of a parameter, or print fewer records."
    )
    assert planner.plan(document, data.values, 4, Choices(records=[1, 2])).blocked() is None


def test_a_prompted_field_can_be_a_parameter(folder):
    document, weight = with_query(folder, sqlite_lookup())
    scan = Variable(id="scan", name="Scan", provisional="X", prompt=Prompt(input="text"))
    document.variables.append(scan)
    document.sources[1].parameters[0].field = "scan"
    data = DataSet(document, folder, trust=lambda s: True)
    data.refresh()
    assert data.values(0)[weight.id].text == "1 g"  # the provisional "X"
    snapshot = Snapshot(
        document, 4, data.values, inputs={"scan": dataset.Value("PN-0001")}, lookup=data.lookups
    )
    assert snapshot.values(0)[weight.id].text == "5 g"


def test_the_model_checks_the_fields_of_parameters():
    media = Media(width=50, height=20)
    driving = CsvSource(id="d", name="d", path="d.csv")
    own = Variable(id="own", name="Own", source="d", column="A")
    query = SqlSource(
        id="q", name="q", driver="sqlite", path="q.db", query="SELECT 1 WHERE :p",
        parameters=[SqlParameter(name="p", field="own")],
    )  # fmt: skip
    with pytest.raises(ValidationError, match="changes with the records"):
        LabelDocument(
            media=media, sources=[query], variables=[own.model_copy(update={"source": "q"})]
        )
    with pytest.raises(ValidationError, match="unknown field 'nope'"):
        query.parameters[0].field = "nope"
        LabelDocument(media=media, sources=[driving, query.model_copy(update={"lookup": Lookup()})])
    query.parameters[0].field = "mine"
    mine = Variable(id="mine", name="Mine", source="q", column="A")
    with pytest.raises(ValidationError, match="a field of its own source"):
        LabelDocument(
            media=media,
            sources=[driving, query.model_copy(update={"lookup": Lookup()})],
            variables=[own, mine],
        )
    query.parameters[0].field = "own"  # a lookup can take a field of the driving source
    LabelDocument(
        media=media,
        sources=[driving, query.model_copy(update={"lookup": Lookup()})],
        variables=[own],
    )


def test_the_fingerprint_follows_the_driving_row_only(folder):
    document, weight = with_query(folder, sqlite_lookup())
    data = DataSet(document, folder, trust=lambda s: True)
    data.refresh()
    before = Snapshot(document, 4, data.values).fingerprint(0)
    changed = {**data.values(0), weight.id: dataset.Value("other")}
    assert Snapshot(document, 4, lambda r: changed).fingerprint(0) == before


@pytest.fixture
def fake_postgresql(monkeypatch):
    calls = []

    def read(source, password):
        value = source.parameters[0].value
        calls.append(value)
        rows = {"PN-0001": (("5 g",),), "PN-0002": (("7 g",),)}.get(value, ())
        return Result(Table(("weight",), rows))

    monkeypatch.setitem(sql_source.SERVER_READERS, "postgresql", read)
    return calls


def server_lookup() -> SqlSource:
    return SqlSource(
        id="w", name="weights", driver="postgresql", host="db.example", database="stock",
        query=QUERY, parameters=[SqlParameter(name="pn", field="part-number")], lookup=Lookup(),
    )  # fmt: skip


def test_server_lookups_wait_for_a_background_read(folder, fake_postgresql):
    document, weight = with_query(folder, server_lookup())
    waiting = []
    data = DataSet(document, folder, trust=lambda s: True, background=True)
    data.waiting = lambda: waiting.append(True)
    data.refresh()
    (source,) = data.pending()  # the editor's read, with the provisional value
    assert data.store(source, data.read_pending(source))
    first = data.values(1)[weight.id]
    assert (first.provisional, first.problem) == (True, WAITING_KEY)
    data.values(1)
    assert len(waiting) == 1  # one call for each new value
    ((source, values),) = data.pending_keys()
    assert values == ("PN-0002",)
    assert data.store_key(source, values, data.read_key(source, values))
    assert data.values(1)[weight.id].text == "7 g" and data.pending_keys() == []


async def test_the_editor_reads_waiting_lookups_in_the_background(
    folder, fake_postgresql, monkeypatch
):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    document, weight = with_query(folder, server_lookup())
    package = load(folder / "part-label.fpine")
    package.document = document
    container.save(package, folder / "part-label.fpine")
    TrustStore().add(server_lookup(), folder)
    app.set_document(folder / "part-label.fpine")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            session = app._current_session()
            for _ in range(100):
                if session.data.values(0)[weight.id].text == "5 g":
                    break
                await asyncio.sleep(0.05)
            assert session.data.values(0)[weight.id].text == "5 g"
            assert "PN-0001" in fake_postgresql
    finally:
        app.set_document(None)


async def test_the_sql_dialog_sets_a_field_parameter_and_keeps_the_lookup(folder, monkeypatch):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    document, weight = with_query(folder, sqlite_lookup(parameters=[SqlParameter(name="pn")]))
    package = load(folder / "part-label.fpine")
    package.document = document
    container.save(package, folder / "part-label.fpine")
    TrustStore().add(document.sources[1], folder)
    app.set_document(folder / "part-label.fpine")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            user.find(marker="source-1-edit").click()
            await user.should_see(marker="sql-param-pn-field")
            (choice,) = user.find(marker="sql-param-pn-field").elements
            assert weight.id not in choice.options and "part-number" in choice.options
            choice.value = "part-number"
            await user.should_see("Test uses the field's provisional value.")
            user.find(marker="sql-save").click()
            await user.should_not_see(marker="sql-dialog")
            session = app._current_session()
            source = session.document.sources[1]
            assert source.lookup == Lookup() and source.parameters[0].field == "part-number"
            await user.should_see("Runs for each record with :pn = PartNumber")
            assert session.data.values(1)[weight.id].text == "7 g"
    finally:
        app.set_document(None)


@pytest.mark.parametrize("operator", [False, True])
async def test_pending_prompt_lookup_stops_production(folder, printing, monkeypatch, operator):
    started, release = threading.Event(), threading.Event()
    calls = []

    def delayed(source, password):
        calls.append(source.parameters[0].value)
        if source.parameters[0].value == "ABC":
            started.set()
            release.wait(10)
        return Result(Table(("weight",), (("5 g",),)))

    monkeypatch.setitem(sql_source.SERVER_READERS, "postgresql", delayed)
    document, _ = with_query(folder, server_lookup())
    document.variables.append(Variable(id="scan", name="Scan", prompt=Prompt(input="text")))
    document.sources[1].parameters[0].field = "scan"
    path = folder / "pending.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    app._current_session().allow_query("w", always=False)
    printing.states = type(printing)(printers=["Office"]).states
    try:
        async with user_simulation(root=app.operator_root if operator else app.root) as user:
            await user.open("/")
            if not operator:
                user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="live-1-input")
            (field,) = user.find(marker="live-1-input").elements
            field.value = "A"
            field.value = "AB"
            field.value = "ABC"
            assert not any(key in calls for key in ("A", "AB", "ABC"))
            user.find(marker="live-1-input").trigger("keydown.enter", {})
            user.find(marker="live-1-input").trigger("blur", {})
            assert await asyncio.to_thread(started.wait, 4)
            assert calls.count("ABC") == 1
            await user.should_see("Waiting for lookup results")
            (send,) = user.find(marker="print-send").elements
            assert not send.enabled
            assert not printing.jobs
            release.set()
            await user.should_see("Ready to print", retries=40)
            await user.should_see("Weight · 5 g")
            assert not any(key in calls for key in ("A", "AB"))
            assert calls.count("ABC") == 1
            assert send.enabled
            assert not printing.jobs
            user.find(marker="print-send").click()
            await user.should_see("Sent 1 label")
            assert "5 g" in printing.jobs[0]["scenes"][0].find("part-number-text").text.text
    finally:
        release.set()
        app.set_document(None)


async def test_lookup_on_blur_shows_missing_match_and_recovers(folder, printing):
    document, _ = with_query(folder, sqlite_lookup())
    document.variables.append(Variable(id="scan", name="Scan", prompt=Prompt(input="text")))
    document.sources[1].parameters[0].field = "scan"
    path = folder / "weight.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    app._current_session().allow_query("w", always=False)
    printing.states = type(printing)(printers=["Office"]).states
    try:
        async with user_simulation(root=app.operator_root) as user:
            await user.open("/")
            await user.should_see(marker="live-1-input")
            (field,) = user.find(marker="live-1-input").elements
            field.value = "unknown"
            user.find(marker="live-1-input").trigger("blur", {})
            await user.should_see("No match. Review before printing.")
            await user.should_see("Weight · No match")
            await user.should_see("Print anyway")
            field.value = "PN-0001"
            await user.should_not_see("Weight · No match")
            user.find(marker="live-1-input").trigger("keydown.enter", {})
            await user.should_see("Weight · 5 g")
            await user.should_not_see("No match. Review before printing.")
            session = app._current_session()
            session.run_once.clear()
            session.data.refresh_source("w")
            field.value = "PN-0002"
            user.find(marker="live-1-input").trigger("blur", {})
            await user.should_see("Lookup failed. Review before printing.")
            await user.should_not_see("Weight · 5 g")
            assert not printing.jobs
    finally:
        app.set_document(None)


@pytest.mark.parametrize("column_key", [True, False])
def test_per_label_lookup_cannot_determine_filter_or_quantity(folder, column_key):
    from freepine.document.model import Condition, Expression, PrintSettings

    source = sqlite_lookup()
    if column_key:
        source.parameters = []
        source.query = "SELECT pn, weight FROM weights"
        source.lookup = Lookup(key_column="pn", key_field="scan")
    else:
        source.parameters[0].field = "scan"
    document, weight = with_query(folder, sqlite_lookup())
    document.sources[1] = source
    scan = Variable(id="scan", name="Scan", prompt=Prompt(input="text", per_label=True))
    derived = Variable(
        id="amount", name="Amount", expression=Expression(text="Weight", refs={"Weight": weight.id})
    )
    document.variables.extend([scan, derived])
    document.check()
    assert document.per_label_fields() == {scan.id, weight.id, derived.id}
    for key in (weight.id, derived.id):
        for settings in (
            PrintSettings(quantity_field=key),
            PrintSettings(filter=[Condition(field=key, op="empty")]),
        ):
            document.print = settings
            with pytest.raises(ValueError, match="each label"):
                document.check()
            with pytest.raises(ValidationError, match="each label"):
                LabelDocument.model_validate(document.model_dump())
            scan.prompt.per_label = False
            document.check()
            scan.prompt.per_label = True


async def test_records_omits_per_label_lookup_results(folder, printing):
    document, weight = with_query(folder, sqlite_lookup())
    document.variables.append(
        Variable(id="scan", name="Scan", prompt=Prompt(input="text", per_label=True))
    )
    document.sources[1].parameters[0].field = "scan"
    path = folder / "indirect.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    app._current_session().allow_query("w", always=False)
    printing.states = type(printing)(printers=["Office"]).states
    try:
        async with user_simulation(root=app.operator_root) as user:
            await user.open("/")
            await user.should_see(marker="print-view")
            (view,) = user.find(marker="print-view").elements
            view.value = "records"
            user.find(marker="add-filter").click()
            for marker in ("filter-0-field", "quantity-field"):
                (control,) = user.find(marker=marker).elements
                assert weight.id not in control.options
                assert "scan" not in control.options
                assert "part-number" in control.options
    finally:
        app.set_document(None)


async def test_preview_default_uses_the_temporary_lookup_key(folder, printing):
    from freepine.document.model import Expression

    document, weight = with_query(folder, sqlite_lookup())
    document.variables.extend(
        [
            Variable(id="scan", name="Scan", prompt=Prompt(input="text")),
            Variable(
                id="answer",
                name="Answer",
                prompt=Prompt(
                    input="text", default=Expression(text="weight", refs={"weight": weight.id})
                ),
            ),
        ]
    )
    document.sources[1].parameters[0].field = "scan"
    path = folder / "weight.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    app._current_session().allow_query("w", always=False)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            (switch,) = user.find(marker="data-view").elements
            switch.value = "form"
            user.find(marker="show-form-preview").click()
            (key,) = user.find(marker="preview-1-input").elements
            (answer,) = user.find(marker="preview-2-input").elements
            key.value = "PN-0001"
            user.find(marker="preview-1-input").trigger("blur", {})
            assert answer.value == "5 g"
            answer.value = "Override"
            key.value = "PN-0002"
            user.find(marker="preview-1-input").trigger("keydown.enter", {})
            assert answer.value == "Override"
    finally:
        app.set_document(None)
