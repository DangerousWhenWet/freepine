"""Issue #10: link a CSV file, bind a variable, refresh on reopen, work without the file."""

import pytest

from open_label.document.model import Media, TextElement, VariableRun
from open_label.session import DocumentSession


@pytest.fixture
def workspace(tmp_path):
    csv = tmp_path / "parts.csv"
    csv.write_text("PN,Description\n0001,Bolt\n0002,Nut\n", encoding="utf-8")
    return tmp_path, csv


def linked(workspace):
    folder, csv = workspace
    session = DocumentSession.new(Media(width=62, height=29))
    session.save(folder / "label.olabel")
    source = session.link_csv(csv)
    part = session.bind("PartNumber", source, "PN")
    session.document.elements.append(
        TextElement(id="t", width=40, height=10, runs=[VariableRun(variable=part.id)])
    )
    session.save()
    return session, source, part


def test_link_exposes_columns_and_binds_a_variable(workspace):
    session, source, part = linked(workspace)
    assert source.path == "parts.csv"
    assert session.data.columns(source.id) == ("PN", "Description")
    assert session.data.record_count(source.id) == 2
    assert part.provisional == "0001"
    values = session.data.values(record=1)
    assert values[part.id].text == "0002"
    assert not values[part.id].provisional


def test_appended_row_appears_on_reopen(workspace):
    session, source, part = linked(workspace)
    _, csv = workspace
    with open(csv, "a", encoding="utf-8") as stream:
        stream.write("0003,Washer\n")
    reopened = DocumentSession.open(session.path)
    assert reopened.data.record_count(source.id) == 3
    assert reopened.data.values(record=2)[part.id].text == "0003"


def test_changed_column_is_seen_on_refresh(workspace):
    session, _source, part = linked(workspace)
    _, csv = workspace
    csv.write_text("PN,Description\n9999,Gear\n", encoding="utf-8")
    session.refresh()
    assert session.data.values()[part.id].text == "9999"


def test_missing_file_gives_provisional_values_and_stays_editable(workspace):
    session, source, part = linked(workspace)
    _, csv = workspace
    csv.unlink()
    reopened = DocumentSession.open(session.path)
    value = reopened.data.values()[part.id]
    assert value.provisional
    assert value.text == "0001"
    assert "parts.csv was not found" in value.problem
    assert reopened.data.columns(source.id) == ()

    reopened.document.media.width = 50  # still editable and savable
    reopened.save()
    assert DocumentSession.open(session.path).document.media.width == 50


def test_missing_column_gives_a_provisional_value(workspace):
    session, _source, part = linked(workspace)
    _, csv = workspace
    csv.write_text("Part,Description\n1,Bolt\n", encoding="utf-8")
    session.refresh()
    value = session.data.values()[part.id]
    assert value.provisional
    assert "column 'PN'" in value.problem


def test_record_out_of_range_and_unbound_variable(workspace):
    from open_label.document.model import Variable

    session, _source, part = linked(workspace)
    fixed = Variable(name="Site", provisional="Plant 2")
    session.document.variables.append(fixed)
    values = session.data.values(record=5)
    assert values[part.id].provisional
    assert values[fixed.id].text == "Plant 2"
    assert not values[fixed.id].provisional


def test_save_as_to_another_folder_keeps_the_link(workspace):
    session, source, part = linked(workspace)
    folder, _ = workspace
    (folder / "sub").mkdir()
    session.save(folder / "sub" / "copy.olabel")
    assert source.path == "../parts.csv"
    reopened = DocumentSession.open(folder / "sub" / "copy.olabel")
    assert reopened.data.values()[part.id].text == "0001"


def test_a_failed_save_as_changes_nothing(tmp_path):
    """Issue #190: a Save As that fails keeps the links and the file of the document."""
    original = tmp_path / "original"
    original.mkdir()
    linked_session, source, part = linked((original, _write(original / "parts.csv", "0001")))
    _write(tmp_path / "parts.csv", "9999")  # what "../parts.csv" would find
    before = (source.path, source.absolute_path)
    with pytest.raises(OSError):
        linked_session.save(original / "missing" / "label.olabel")
    assert (source.path, source.absolute_path) == before
    assert linked_session.path == original / "label.olabel"
    assert linked_session.data.document_dir == original
    linked_session.refresh()
    assert linked_session.data.values()[part.id].text == "0001"
    # The next save goes to the old file, with the old link.
    linked_session.save()
    reopened = DocumentSession.open(original / "label.olabel")
    assert reopened.document.sources[0].path == "parts.csv"
    assert reopened.data.values()[part.id].text == "0001"


def _write(path, part_number):
    path.write_text(f"PN,Description\n{part_number},Bolt\n", encoding="utf-8")
    return path


def test_unsaved_document_links_with_an_absolute_path(workspace):
    folder, csv = workspace
    session = DocumentSession.new(Media(width=62, height=29))
    source = session.link_csv(csv)
    assert source.path == str(csv)
    session.save(folder / "label.olabel")
    assert source.path == "parts.csv"


def test_save_without_a_path_is_refused():
    with pytest.raises(ValueError, match="no file name"):
        DocumentSession.new(Media(width=10, height=10)).save()


def test_bind_to_an_unknown_column_is_refused(workspace):
    session, source, _part = linked(workspace)
    with pytest.raises(ValueError, match="no column 'Nope'"):
        session.bind("X", source, "Nope")
