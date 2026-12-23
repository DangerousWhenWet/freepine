"""Issue #134, ADR-0028: a query in a received file runs only when the user agrees."""

import os
import sqlite3
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.data import credentials, sql_source, trust
from freepine.data.csv_source import SourceUnavailable
from freepine.data.dataset import UNTRUSTED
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
from freepine.session import DocumentSession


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
    path = tmp_path / "received.fpine"
    container.save(DocumentPackage(document), path)
    return path


def test_the_key_covers_connection_and_query_only():
    def key(**changes):
        return trust.key(parts_source(**changes), "/labels")

    base = key()
    assert key(parameters=[SqlParameter(name="lot", value="B")]) == base
    assert key(row_limit=100) == base
    assert key(name="Other") == base
    assert key(query="SELECT pn FROM parts") != base
    assert key(path="other.db") != base


def test_the_store_is_kept_on_this_computer(app_data):
    store = TrustStore()
    assert not store.trusts(parts_source(), "/labels")
    store.add(parts_source(), "/labels")
    assert TrustStore().trusts(parts_source(), "/labels")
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
    TrustStore().add(parts_source(), received.parent)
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
            await user.should_see(f"File: {received.parent / 'parts.db'}")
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
        assert TrustStore().trusts(parts_source(), received.parent)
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
        assert not TrustStore().trusts(parts_source(), received.parent)
    finally:
        app.set_document(None)


# ---------------------------------------------------------- the file of a query (#423)


def test_trust_is_for_one_database_file():
    here = trust.key(parts_source(), "/labels")
    assert trust.key(parts_source(), "/downloads") != here  # another file with this name
    assert trust.key(parts_source(absolute_path="/home/ana/private.db"), "/labels") != here
    same = parts_source(path="/labels/parts.db", absolute_path="/labels/parts.db")
    assert trust.key(same, None) == here


def test_the_key_does_not_touch_the_disk(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the file was looked for")

    monkeypatch.setattr("pathlib.Path.is_file", refuse)
    trust.key(parts_source(absolute_path="//server/share/a.db"), "/labels")
    sql_source.details(parts_source(absolute_path="//server/share/a.db"), "/labels")


def test_the_second_place_of_a_file_is_shown():
    source = parts_source(absolute_path="/other/a.db")
    folder = os.path.abspath("/labels")
    assert sql_source.details(source, folder) == [
        f"File: {Path(folder) / 'parts.db'}",
        f"If it is not there: {Path('/other/a.db')}",
    ]


@pytest.mark.parametrize("always", [True, False])
def test_save_as_in_another_folder_does_not_ask_again(received, tmp_path, always):
    session = DocumentSession.open(received)
    session.allow_query("parts", always=always)
    (tmp_path / "new").mkdir()
    session.save(tmp_path / "new" / "copy.fpine")
    session.refresh()
    assert session.untrusted_sources() == []
    again = DocumentSession.open(tmp_path / "new" / "copy.fpine")
    assert bool(again.untrusted_sources()) is not always


# ------------------------------------------------------------------ ODBC settings (#418)


def odbc(**changes) -> SqlSource:
    fields = {"host": "erp", "database": "stock", "user": "ana", "query": "SELECT 1", **changes}
    return SqlSource(id="s", name="Stock", driver="odbc", **fields)


def test_the_driver_and_the_options_are_shown():
    source = odbc(odbc_driver="ODBC Driver 18 for SQL Server", options="Encrypt=no")
    assert sql_source.details(source, None) == [
        "ODBC driver: ODBC Driver 18 for SQL Server",
        "ODBC options: Encrypt=no",
    ]


@pytest.mark.parametrize(
    "driver", ["/home/ana/Downloads/evil.so", "evil.so", "..\\evil.dll", "libx.so.2"]
)
def test_a_driver_that_is_a_file_is_refused(driver):
    with pytest.raises(SourceUnavailable, match="is a file"):
        sql_source.odbc_connection_string(odbc(odbc_driver=driver), "pw")


@pytest.mark.parametrize(
    "options",
    [
        "SERVER=evil", "Encrypt=yes;Address=evil", "Failover_Partner=evil", "DRIVER={x}",
        "UID=sa", "PWD=x", "DSN=x", "FILEDSN=x", "SAVEFILE=x", "TraceFile=x", "Encrypt",
        "Encrypt=yes;encrypt=no", "Encrypt={yes;SERVER=evil", "APP={a}SERVER=evil",
        "APP={a};SERVER=evil", "APP=a}b",
    ],
)  # fmt: skip
def test_options_that_could_change_the_connection_are_refused(options):
    with pytest.raises(SourceUnavailable, match="ODBC option"):
        sql_source.odbc_connection_string(odbc(options=options), "pw")


def test_useful_options_still_work():
    options = "Encrypt=yes; TrustServerCertificate = no;APP={a;SERVER=x};"
    text = sql_source.odbc_connection_string(odbc(options=options), None)
    assert text.endswith("UID={ana};Encrypt=yes;TrustServerCertificate=no;APP={a;SERVER=x}")


def test_a_saved_password_is_for_the_same_settings():
    credentials.store(odbc(options="Encrypt=yes"), "secret")
    assert credentials.get(odbc(options="Encrypt=yes")) == "secret"
    assert credentials.get(odbc(options="Encrypt=no")) is None
    assert credentials.get(odbc(options="Encrypt=yes", odbc_driver="Other")) is None


async def test_the_dialogs_show_the_odbc_settings(tmp_path):
    source = odbc(odbc_driver="Some Driver", options="Encrypt=no")
    media = Media(kind="tape", width=50, height=12)
    container.save(
        DocumentPackage(LabelDocument(media=media, sources=[source])), tmp_path / "x.fpine"
    )
    app.set_document(tmp_path / "x.fpine")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see(marker="trust-dialog")
            await user.should_see("ODBC driver: Some Driver")
            await user.should_see("ODBC options: Encrypt=no")
            user.find(marker="trust-once").click()
            await user.should_see(marker="password-dialog")
            assert len(user.find(marker="password-detail").elements) == 2
    finally:
        app.set_document(None)
