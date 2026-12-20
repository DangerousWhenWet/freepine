"""Issue #121, ADR-0027: the Data panel links, reads again and removes CSV sources."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app, files
from open_label.data.dataset import DataSet
from open_label.document import load
from open_label.editing.commands import AddSource, History, RemoveVariables

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def test_removing_a_source_removes_its_fields_from_the_label_and_undo_restores_them():
    document = load(EXAMPLES / "part-label.olabel").document
    before = document.model_copy(deep=True)
    history = History(document)
    source = document.sources[0]
    ids = [v.id for v in document.variables if v.source == source.id]
    history.execute(RemoveVariables(ids, source.id, "Remove"))
    assert document.sources == [] and document.variables == []
    text = document.find("part-number-text")
    assert text.runs and all(r.type == "literal" for r in text.runs)
    assert document.find("part-number-qr").data == []
    history.undo()
    assert document == before
    history.redo()
    history.undo()
    assert document == before


def test_sync_reads_new_sources_and_forgets_removed_ones(tmp_path):
    shutil.copy(EXAMPLES / "parts.csv", tmp_path)
    document = load(EXAMPLES / "part-label.olabel").document
    data = DataSet(document, tmp_path)
    data.refresh()
    source = document.sources[0]
    history = History(document)
    history.execute(RemoveVariables([], source.id))
    data.sync()
    assert data.sources == {}
    history.execute(AddSource(source))
    data.sync()
    assert data.record_count(source.id) == 4


class Dialogs:
    def __init__(self) -> None:
        self.answers: list[Path | None] = []

    async def ask(self, kind, suggested):
        assert kind == "csv"
        return self.answers.pop(0)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    dialogs = Dialogs()
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(dialogs.ask))
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    yield tmp_path, dialogs
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_link_a_csv_file_then_undo(folder):
    tmp_path, dialogs = folder
    app.set_document(None)  # a new, unsaved label
    session = app._current_session()
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see("No data source.")
        dialogs.answers.append(tmp_path / "parts.csv")
        user.find(marker="link-csv").click()
        await user.should_see(marker="source-0-records")
        assert widget(user, "source-0-records").text == "4 records"
        (source,) = session.document.sources
        assert (source.name, source.delimiter) == ("parts", ",")
        await user.should_see(marker="record-selector")
        session_undo = user.find(marker="undo")
        session_undo.click()
        await user.should_see("No data source.")
        assert session.document.sources == []


async def test_read_again_and_a_missing_file(folder):
    tmp_path, _ = folder
    app.set_document(tmp_path / "part-label.olabel")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see(marker="source-0-records")
        with (tmp_path / "parts.csv").open("a") as stream:
            stream.write("PN-0099,Spring washer,C-01\n")
        user.find(marker="source-0-refresh").click()
        await user.should_see("5 records")
        await user.should_see("1 / 5")  # the record selector follows
        (tmp_path / "parts.csv").unlink()
        user.find(marker="source-0-refresh").click()
        await user.should_see(marker="source-0-problem")
        assert widget(user, "source-0-problem").text == "parts.csv was not found."


async def test_remove_a_source_asks_first(folder):
    tmp_path, _ = folder
    app.set_document(tmp_path / "part-label.olabel")
    session = app._current_session()
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see(marker="source-0-remove")
        assert widget(user, "source-0-refresh").props["aria-label"] == "Refresh source Parts"
        assert widget(user, "source-0-remove").props["aria-label"] == "Remove source Parts"
        user.find(marker="source-0-remove").click()
        await user.should_see(marker="remove-source-dialog")
        await user.should_see(
            'Its fields "PartNumber" and "Description" are removed too, also from the text '
            "and barcodes that use them."
        )
        assert widget(user, "remove-source-cancel").props["autofocus"]
        user.find(marker="remove-source-cancel").click()
        await user.should_not_see(marker="remove-source-dialog")
        assert len(session.document.sources) == 1

        user.find(marker="source-0-remove").click()
        await user.should_see(marker="remove-source-confirm")
        user.find(marker="remove-source-confirm").click()
        await user.should_see("No data source.")
        assert session.document.variables == []
        await user.should_not_see(marker="record-selector")


async def test_a_browser_cannot_link_a_file(monkeypatch):
    monkeypatch.setattr(files, "make_files", files.BrowserFiles)
    app.set_document(None)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            user.find(marker="link-csv").click()
            await user.should_see("Linking a data file needs the desktop window.")
    finally:
        app.set_document(None)
