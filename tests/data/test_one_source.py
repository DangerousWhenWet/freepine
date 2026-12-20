"""Issue #249: a label has one data source until lookup sources exist (ADR-0037). Before,
a second source was combined with the first by row number."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from open_label import app, files
from open_label.data.dataset import EXTRA_SOURCE, ONE_SOURCE, DataSet
from open_label.document import container, load
from open_label.document.model import CsvSource, Variable
from open_label.editing.commands import AddSource, EditError, History
from open_label.session import DocumentSession

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


@pytest.fixture
def folder(tmp_path):
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    (tmp_path / "other.csv").write_text("PN,Weight\nX-1,5 g\nX-2,7 g\n", encoding="utf-8")
    return tmp_path


def two_sources(folder: Path) -> Path:
    """A label with a second source and a field bound to it, as files could be before."""
    package = load(folder / "part-label.olabel")
    other = CsvSource(name="other", path="other.csv")
    package.document.sources.append(other)
    package.document.variables.append(
        Variable(name="Weight", source=other.id, column="Weight", provisional="? g")
    )
    path = folder / "two.olabel"
    container.save(package, path)
    return path


def test_linking_a_second_csv_file_is_refused(folder):
    session = DocumentSession.open(folder / "part-label.olabel")
    with pytest.raises(ValueError, match="only one data source"):
        session.link_csv(folder / "other.csv")
    assert len(session.document.sources) == 1


def test_the_add_command_refuses_a_second_source(folder):
    document = load(folder / "part-label.olabel").document
    history = History(document)
    with pytest.raises(EditError) as error:
        history.execute(AddSource(CsvSource(name="other", path="other.csv")))
    assert str(error.value) == ONE_SOURCE
    assert len(document.sources) == 1
    assert not history.can_undo


def test_a_second_source_in_an_old_file_is_not_read(folder):
    session = DocumentSession.open(two_sources(folder))
    first, second = session.document.sources
    assert session.data.record_count(first.id) == 4
    state = session.data.sources[second.id]
    assert state.table is None and state.problem == EXTRA_SOURCE
    weight = next(v for v in session.document.variables if v.name == "Weight")
    for record in (0, 1):  # no longer row 1 of other.csv next to row 1 of parts.csv
        value = session.data.values(record)[weight.id]
        assert value.text != "7 g" and value.text != "5 g"
        assert value.problem == EXTRA_SOURCE
    # The first source is read as before.
    data = DataSet(session.document, folder)
    data.refresh()
    assert data.record_count(first.id) == 4


async def test_the_data_panel_disables_adding_a_second_source(folder, monkeypatch):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    app.set_document(folder / "part-label.olabel")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            await user.should_see(marker="source-0-records")
            for marker in ("link-csv", "add-sql"):
                (button,) = user.find(marker=marker).elements
                assert not button.enabled
    finally:
        app.set_document(None)


async def test_opening_a_label_with_two_sources_warns(folder, monkeypatch):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    app.set_document(two_sources(folder))
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see("Only the first data source is used.")
    finally:
        app.set_document(None)
