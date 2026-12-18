import pytest

from open_label.document import to_json
from open_label.document.model import (
    BarcodeElement,
    CsvSource,
    GroupElement,
    LabelDocument,
    LabelSize,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from open_label.editing import elements
from open_label.editing.commands import EditError, History


@pytest.fixture
def document():
    return LabelDocument(
        label=LabelSize(width=50, height=12),
        sources=[CsvSource(id="parts", name="Parts", path="parts.csv")],
        variables=[Variable(id="pn", name="PartNumber", source="parts", column="PN")],
        elements=[
            TextElement(id="a", x=1, width=10, height=5, runs=[VariableRun(variable="pn")]),
            GroupElement(
                id="g",
                x=20,
                children=[
                    TextElement(id="b", width=10, height=5),
                    BarcodeElement(id="c", symbology="qr", data=[VariablePart(variable="pn")]),
                ],
            ),
        ],
    )


def ids(items):
    return [e.id for e in items]


def test_new_elements_fit_the_label(document):
    text = elements.new_text(document)
    assert text.x >= 0 and text.x + text.width <= 50 and text.y + text.height <= 12
    barcode = elements.new_barcode(document, "qr")
    assert barcode.y + 33 * barcode.module_size <= 12
    document.elements += [text, barcode]
    document.check()


def test_new_ids_for_a_group_and_its_children(document):
    copy = elements.with_new_ids(document.find("g"))
    assert not {e.id for e in elements._walk(copy)} & {"g", "b", "c"}
    assert ids(document.find("g").children) == ["b", "c"]  # the original is unchanged


def test_duplicate_puts_each_copy_above_its_original(document):
    history = History(document)
    command, new = elements.duplicate(document, ["a", "g"])
    history.execute(command)
    order = ids(document.elements)
    assert order[0] == "a" and order[2] == "g"
    assert order[1] == new[0] and order[3] == new[1]
    assert document.find(new[0]).x == 3
    document.check()
    history.undo()
    assert ids(document.elements) == ["a", "g"]


def test_delete_skips_children_of_a_deleted_group(document):
    before = to_json(document)
    history = History(document)
    history.execute(elements.delete(document, ["g", "b"]))
    assert ids(document.elements) == ["a"]
    history.undo()
    assert to_json(document) == before
    with pytest.raises(EditError):
        elements.delete(document, ["missing"])


def test_paste_in_the_same_document_moves_each_copy(document):
    history = History(document)
    clip = elements.copy(document, ["a"], origin="doc")
    for expected_x in (3, 5):
        command, new = elements.paste(document, clip, None, origin="doc")
        history.execute(command)
        assert document.find(new[0]).x == expected_x
    assert len(document.variables) == 1  # same name: the existing field
    document.check()


def test_paste_into_a_group(document):
    clip = elements.copy(document, ["a"], origin="doc")
    command, new = elements.paste(document, clip, "g", origin="doc")
    History(document).execute(command)
    assert ids(document.find("g").children)[-1] == new[0]


def test_paste_into_another_document_brings_its_fields(document):
    clip = elements.copy(document, ["g"], origin="doc")
    other = LabelDocument(
        label=LabelSize(width=30, height=20),
        variables=[Variable(id="pn", name="Something else")],  # same ID, other name
    )
    history = History(other)
    command, new = elements.paste(other, clip, None, origin="other")
    history.execute(command)
    other.check()
    (added,) = [v for v in other.variables if v.name == "PartNumber"]
    assert added.id != "pn" and added.source is None and added.column is None
    barcode = other.find(new[0]).children[1]
    assert barcode.data[0].variable == added.id
    assert other.elements[0].x == 20  # first paste elsewhere: same place
    history.undo()
    assert [v.name for v in other.variables] == ["Something else"]
    assert other.elements == []


def test_paste_matches_fields_by_name(document):
    clip = elements.copy(document, ["a"], origin="doc")
    other = LabelDocument(
        label=LabelSize(width=30, height=20),
        sources=[CsvSource(id="s", name="S", path="s.csv")],
        variables=[Variable(id="x", name="PartNumber", source="s", column="PN")],
    )
    command, _ = elements.paste(other, clip, None, origin="other")
    History(other).execute(command)
    assert other.elements[0].runs[0].variable == "x"
    assert len(other.variables) == 1
