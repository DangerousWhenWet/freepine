"""Issue #133, ADR-0028: the SQL editor with Test."""

import asyncio
import sqlite3

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.data.dataset import DataSet
from freepine.data.sql_source import query_parameters
from freepine.data.trust import TrustStore
from freepine.document.model import LabelDocument, Media, SqlSource
from freepine.editing.commands import History, SetSource


def test_query_parameters():
    query = (
        "SELECT a::text, ':x', \"col:y\" FROM t WHERE lot = :lot AND b=:b_2 -- :c\n"
        " AND d = :lot /* :e */"
    )
    assert query_parameters(query) == ["lot", "b_2"]
    assert query_parameters("SELECT 1") == []


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "stock.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE parts (pn TEXT, lot TEXT)")
        rows = [(f"PN-{i:04}", "A" if i % 2 else "B") for i in range(1, 51)]
        connection.executemany("INSERT INTO parts VALUES (?, ?)", rows)
    connection.close()
    return path


def test_a_changed_source_is_read_again_and_undo_restores_it(db):
    source = SqlSource(
        id="s", name="S", driver="sqlite", path=str(db), query="SELECT pn FROM parts"
    )
    document = LabelDocument(media=Media(kind="tape", width=50, height=12), sources=[source])
    data = DataSet(document, None, trust=lambda s: True)
    data.refresh()
    history = History(document)
    changed = source.model_copy(update={"query": "SELECT pn FROM parts WHERE lot = 'A'"})
    history.execute(SetSource(changed))
    data.sync()
    assert data.record_count("s") == 25
    history.undo()
    data.sync()
    assert data.record_count("s") == 50


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


@pytest.fixture
def blank():
    app.set_document(None)
    yield app._current_session()
    app.set_document(None)


async def open_editor(user: User) -> None:
    await user.open("/")
    user.find(marker="tab-data").click()
    user.find(marker="add-sql").click()
    await user.should_see(marker="sql-dialog")


async def test_write_test_and_add_a_query(blank, db):
    session = blank
    async with user_simulation(root=app.root) as user:
        await open_editor(user)
        widget(user, "sql-path").value = str(db)
        widget(user, "sql-query").value = "SELECT pn, lot FROM parts WHERE lot = :lot ORDER BY pn"
        await user.should_see(marker="sql-param-lot")
        widget(user, "sql-param-lot").value = "A"
        user.find(marker="sql-test").click()
        await user.should_see(marker="sql-summary")
        assert widget(user, "sql-summary").text == "✓ 25 rows returned"
        user.find(marker="sql-toggle").click()
        preview = widget(user, "sql-preview")
        assert len(preview.rows) == 20 and preview.rows[0]["c0"] == "PN-0001"
        user.find(marker="sql-next").click()
        assert len(preview.rows) == 5 and preview.rows[0]["c0"] == "PN-0041"
        user.find(marker="sql-prev").click()
        assert len(preview.rows) == 20
        user.find(marker="sql-toggle").click()
        widget(user, "sql-param-lot").value = "unused"
        await user.should_not_see(marker="sql-summary")
        user.find(marker="sql-test").click()
        await user.should_see("0 rows returned")
        widget(user, "sql-param-lot").value = "A"
        assert session.document.sources == []  # Test does not change the label

        user.find(marker="sql-save").click()
        await user.should_not_see(marker="sql-dialog")
        (source,) = session.document.sources
        assert (source.driver, source.query, source.parameters[0].value) == (
            "sqlite",
            "SELECT pn, lot FROM parts WHERE lot = :lot ORDER BY pn",
            "A",
        )
        assert TrustStore().trusts(source, session.data.document_dir)  # written here: trusted
        await user.should_see("25 records")
        await user.should_see(f"SQLite: {db}")


async def test_change_a_query_and_undo(blank, db):
    session = blank
    async with user_simulation(root=app.root) as user:
        await open_editor(user)
        widget(user, "sql-path").value = str(db)
        widget(user, "sql-query").value = "SELECT pn FROM parts"
        widget(user, "sql-row-limit").value = 100
        user.find(marker="sql-save").click()
        await user.should_see("50 records")

        user.find(marker="source-0-edit").click()
        await user.should_see(marker="sql-dialog")
        assert widget(user, "sql-query").value == "SELECT pn FROM parts"
        widget(user, "sql-query").value = "SELECT pn FROM parts LIMIT 3"
        user.find(marker="sql-save").click()
        await user.should_see("3 records")
        assert len(session.document.sources) == 1
        user.find(marker="undo").click()
        await user.should_see("50 records")


async def test_errors_are_shown_in_the_dialog(blank, db):
    async with user_simulation(root=app.root) as user:
        await open_editor(user)
        user.find(marker="sql-test").click()
        await user.should_see("Choose the database file.")
        widget(user, "sql-path").value = str(db)
        widget(user, "sql-query").value = "SELECT nope FROM parts"
        user.find(marker="sql-test").click()
        await user.should_see("The query failed: no such column: nope")
        widget(user, "sql-driver").value = "postgresql"
        await user.should_see(marker="sql-host")
        assert widget(user, "sql-port").value == 5432
        user.find(marker="sql-save").click()
        await user.should_see("Enter the server.")
        user.find(marker="sql-cancel").click()
        await user.should_not_see(marker="sql-dialog")
        assert app._current_session().document.sources == []


async def test_edit_during_test_ignores_late_result(blank, db, monkeypatch):
    async with user_simulation(root=app.root) as user:
        await open_editor(user)
        widget(user, "sql-path").value = str(db)
        query = widget(user, "sql-query")
        query.value = "SELECT pn FROM parts"
        started = asyncio.Event()
        finish = asyncio.Event()
        done = asyncio.Event()

        async def delayed(job, *args):
            started.set()
            await finish.wait()
            result = job(*args)
            done.set()
            return result

        monkeypatch.setattr("freepine.sql_dialog.run.io_bound", delayed)
        user.find(marker="sql-test").click()
        await asyncio.wait_for(started.wait(), 3)
        query.value = "SELECT lot FROM parts"
        finish.set()
        await asyncio.wait_for(done.wait(), 3)
        await user.should_not_see(marker="sql-summary")
