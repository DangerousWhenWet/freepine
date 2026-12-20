"""ADR-0037, #252: lookup sources in the Data panel."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app, files
from open_label.document.model import Lookup
from open_label.session import DocumentSession

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


@pytest.fixture
def label(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    (tmp_path / "weights.csv").write_text(
        "PN,Weight\nPN-0001,5 g\nPN-0002,7 g\nPN-0003,9 g\n", encoding="utf-8"
    )
    session = DocumentSession.open(tmp_path / "part-label.olabel")
    session.link_csv(tmp_path / "weights.csv")
    session.save()
    app.set_document(tmp_path / "part-label.olabel")
    yield tmp_path
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def open_data(user: User) -> None:
    await user.open("/")
    user.find(marker="tab-data").click()
    await user.should_see(marker="source-1-lookup")


@pytest.mark.usefixtures("label")
async def test_choose_the_key_of_a_lookup_source():
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        assert widget(user, "source-0-records").text == "Drives the records · 4 records"
        assert widget(user, "source-1-lookup").text == "Choose the key column and the key field."
        await user.should_see("Choose the key column and the key field of the lookup source")
        widget(user, "source-1-key-column").value = "PN"
        widget(user, "source-1-key-field").value = "part-number"
        assert widget(user, "source-1-lookup").text == "Looks up PN = PartNumber"
        document = app._current_session().document
        assert document.sources[1].lookup == Lookup(key_column="PN", key_field="part-number")
        widget(user, "source-1-ignore-case").value = True
        assert document.sources[1].lookup.ignore_case
        user.find(marker="undo").click()
        assert not document.sources[1].lookup.ignore_case


@pytest.mark.usefixtures("label")
async def test_make_another_source_drive_the_records():
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        user.find(marker="source-1-make-driving").click()
        await user.should_see("Drives the records · 3 records")
        parts, weights = app._current_session().document.sources
        assert weights.lookup is None and parts.lookup == Lookup()
        assert widget(user, "source-0-records").text == "Drives the records · 3 records"
        assert widget(user, "source-1-lookup").text == "Choose the key column and the key field."


@pytest.mark.usefixtures("label")
async def test_removing_a_key_source_says_which_lookup_needs_a_new_key():
    session = app._current_session()
    session.document.sources[1].lookup = Lookup(key_column="PN", key_field="part-number")
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        user.find(marker="source-0-remove").click()
        await user.should_see('The lookup "weights" then needs a new key field.')
        user.find(marker="remove-source-confirm").click()
        await user.should_see("Choose the key column and the key field.")
    assert session.document.sources[0].lookup == Lookup(key_column="PN")
