"""Issue #134, ADR-0028: a query in a received file runs only when the user agrees."""

import sqlite3

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.data import trust
from open_label.data.dataset import UNTRUSTED
from open_label.data.trust import TrustStore
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import (
    LabelDocument,
    Media,
    SqlParameter,
    SqlSource,
    Variable,
)
from open_label.session import DocumentSession


def parts_source(**changes) -> SqlSource:
    fields = {
        "id": "parts",
        "name": "Parts",
        "driver": "sqlite",
        "path": "parts.db",
        "query": "SELECT pn FROM parts WHERE lot = :lot",
        "parameters": [SqlParameter(name="lot", value="A")],
        **changes,
    }
    return SqlSource(**fields)


@pytest.fixture
def received(tmp_path):
    with sqlite3.connect(tmp_path / "parts.db") as db:
        db.execute("CREATE TABLE parts (pn TEXT, lot TEXT)")
        db.executemany("INSERT INTO parts VALUES (?, ?)", [("007", "A"), ("008", "B")])
    db.close()
    document = LabelDocument(
        media=Media(kind="tape", width=50, height=12),
        sources=[parts_source()],
        variables=[Variable(id="pn", name="PN", source="parts", column="pn", provisional="?")],
    )
    path = tmp_path / "received.olabel"
    container.save(DocumentPackage(document), path)
    return path


def test_the_key_covers_connection_and_query_only():
    base = trust.key(parts_source())
    assert trust.key(parts_source(parameters=[SqlParameter(name="lot", value="B")])) == base
    assert trust.key(parts_source(row_limit=100)) == base
    assert trust.key(parts_source(name="Other")) == base
    assert trust.key(parts_source(query="SELECT pn FROM parts")) != base
    assert trust.key(parts_source(path="other.db")) != base


def test_the_store_is_kept_on_this_computer(app_data):
    store = TrustStore()
    assert parts_source() not in store
    store.add(parts_source())
    assert parts_source() in TrustStore()
    assert (app_data / "trusted-queries.json").is_file()
    assert "SELECT" not in (app_data / "trusted-queries.json").read_text()  # only hashes


def test_a_received_query_does_not_run_until_allowed(received):
    session = DocumentSession.open(received)
    state = session.data.sources["parts"]
    assert (state.untrusted, state.problem, state.table) == (True, UNTRUSTED, None)
    assert session.data.values(0)["pn"].provisional
    assert [s.id for s in session.untrusted_sources()] == ["parts"]

    session.allow_query("parts", always=False)
    assert session.data.values(0)["pn"].text == "007"
    assert DocumentSession.open(received).untrusted_sources()  # once: this session only

    session.allow_query("parts", always=True)
    again = DocumentSession.open(received)
    assert again.untrusted_sources() == []
    assert again.data.values(0)["pn"].text == "007"


def test_a_changed_query_asks_again(received, app_data):
    TrustStore().add(parts_source())
    package = container.load(received)
    package.document.sources[0].query = "SELECT pn FROM parts"
    container.save(package, received)
    assert [s.id for s in DocumentSession.open(received).untrusted_sources()] == ["parts"]


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_the_dialog_shows_the_query_and_runs_it(received):
    app.set_document(received)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see(marker="trust-dialog")
            await user.should_see("SQLite: parts.db")
            await user.should_see("Parameters: lot = 'A'")
            user.find(marker="trust-not-now").click()
            await user.should_not_see(marker="trust-dialog")
            session = app._current_session()
            assert session.untrusted_sources()

            user.find(marker="tab-data").click()
            await user.should_see(UNTRUSTED)
            user.find(marker="source-0-refresh").click()  # asks again
            await user.should_see(marker="trust-dialog")
            user.find(marker="trust-always").click()
            await user.should_see("1 record")
            assert session.data.values(0)["pn"].text == "007"
        assert parts_source() in TrustStore()
    finally:
        app.set_document(None)


async def test_run_once_does_not_remember(received):
    app.set_document(received)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see(marker="trust-dialog")
            user.find(marker="trust-once").click()
            await user.should_not_see(marker="trust-dialog")
            assert app._current_session().data.values(0)["pn"].text == "007"
        assert parts_source() not in TrustStore()
    finally:
        app.set_document(None)
