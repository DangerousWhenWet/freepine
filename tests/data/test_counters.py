"""Issue #117, ADR-0026: counter fields."""

import pytest
from nicegui.testing import User, user_simulation
from pydantic import ValidationError

from open_label import app
from open_label.data.dataset import DataSet
from open_label.document.model import (
    Counter,
    LabelDocument,
    LiteralRun,
    Media,
    TextElement,
    Variable,
    VariableRun,
)
from open_label.editing.commands import EditError, History, SetVariable


def labelled(counter: Counter) -> LabelDocument:
    serial = Variable(id="serial", name="Serial", counter=counter)
    text = TextElement(
        id="t", width=40, height=8, runs=[LiteralRun(text="SN "), VariableRun(variable="serial")]
    )
    return LabelDocument(media=Media(width=50, height=20), variables=[serial], elements=[text])


def test_numbers_are_zero_padded():
    assert Counter(digits=4).text(7) == "0007"
    assert Counter(digits=2).text(1043) == "1043"


def test_a_counter_has_no_source():
    with pytest.raises(ValidationError, match="a counter has no source"):
        Variable(name="x", source="s", column="c", counter=Counter())


def test_record_n_shows_the_number_it_would_get():
    data = DataSet(labelled(Counter(start=1, step=5, digits=4, next=1043)))
    assert [data.values(r)["serial"].text for r in range(3)] == ["1043", "1048", "1053"]
    assert not data.values(0)["serial"].provisional


def test_counter_settings_change_through_undoable_commands():
    document = labelled(Counter())
    history = History(document)
    command = SetVariable.build(
        document,
        "serial",
        "Change counter",
        counter={"start": 1, "step": 1, "digits": 3, "next": 9},
    )
    history.execute(command)
    assert document.variables[0].counter.text(document.variables[0].counter.next) == "009"
    history.undo()
    assert document.variables[0].counter == Counter()
    with pytest.raises(EditError, match="Invalid value"):
        SetVariable.build(document, "serial", counter={"step": 0})
    with pytest.raises(EditError, match="does not exist"):
        SetVariable.build(document, "nope", name="x")


@pytest.fixture
def blank(tmp_path):
    from open_label.document import container
    from open_label.document.container import DocumentPackage

    path = tmp_path / "blank.olabel"
    text = TextElement(id="t", x=2, y=2, width=40, height=8, runs=[LiteralRun(text="SN ")])
    container.save(
        DocumentPackage(LabelDocument(media=Media(width=50, height=20), elements=[text])), path
    )
    app.set_document(path)
    yield
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


@pytest.mark.usefixtures("blank")
async def test_add_and_set_a_counter_in_the_data_panel():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        user.find(marker="add-counter").click()
        await user.should_see(marker="field-0-start")
        document = app._current_session().document
        (variable,) = document.variables
        assert (variable.name, variable.counter) == ("Counter", Counter())

        widget(user, "field-0-start").value = 1000  # nothing printed: next follows
        widget(user, "field-0-digits").value = 6
        widget(user, "field-0-name").value = "Serial"
        assert document.variables[0].name == "Serial"
        assert document.variables[0].counter == Counter(start=1000, digits=6)
        assert widget(user, "field-0-next").value == 1000

        # the text uses it: the canvas shows the number
        document.elements[0].runs.append(VariableRun(variable=variable.id))
        app._current_session().history._changed()
        canvas = widget(user, "label-canvas")
        node = next(n for n in canvas.scene["nodes"] if n["id"] == "t")
        assert len(node["glyphs"]) == len("SN001000")

        # The next number goes to the label's state file, not into the label (ADR-0036).
        next_field = user.find(marker="field-0-next")
        widget(user, "field-0-next").value = 1200
        next_field.trigger("blur")
        session = app._current_session()
        assert session.state.next_values() == {variable.id: 1200}
        assert session.document.variables[0].counter.next is None
        assert session.state.read().events[-1]["value"] == 1200
        assert app._current_session().data.values(0)[variable.id].text == "001200"

        user.find(marker="add-counter").click()
        await user.should_see(marker="field-1-start")
        assert document.variables[1].name == "Counter"  # "Serial" was renamed
        app._current_session().history.undo()
        await user.should_not_see(marker="field-1-start")
