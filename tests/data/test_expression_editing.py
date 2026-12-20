"""ADR-0040, #238: editing computed fields and element conditions."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.document import load
from freepine.document.model import Expression, Variable
from freepine.editing.commands import (
    AddVariable,
    EditError,
    History,
    SetProperties,
    SetVariable,
    expression_uses,
    rename_field,
)
from freepine.expression_input import expression_error, expression_text, expression_value
from freepine.render.scene import build_scene, canvas_data
from freepine.text.fonts import default_library

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def example():
    return load(EXAMPLES / "part-label.fpine").document


def with_code(document):
    """A computed field "Code" from the part number, and a condition on the text."""
    ids = {v.name: v.id for v in document.variables}
    document.variables.append(
        Variable(
            id="code",
            name="Code",
            expression=Expression(
                text="upper(partnumber) + '/' + description",
                refs={"partnumber": ids["PartNumber"], "description": ids["Description"]},
            ),
        )
    )
    text = document.elements[0]
    text.visible_when = Expression(text="not blank(code)", refs={"code": "code"})
    return document


# ---------------------------------------------------------------- commands


def test_a_rename_writes_the_expressions_with_the_new_name():
    history = History(with_code(example()))
    part = history.document.variables[0].id
    history.execute(rename_field(history.document, part, "Article no"))
    code = history.document.variables[-1].expression
    assert code.text == "upper(article_no) + '/' + description"
    assert code.refs == {"article_no": part, "description": history.document.variables[1].id}
    history.execute(rename_field(history.document, "code", "Lot"))
    assert history.document.elements[0].visible_when.text == "not blank(lot)"
    history.undo()
    history.undo()
    assert history.document.variables[-1].expression.text == (
        "upper(partnumber) + '/' + description"
    )
    assert history.document.elements[0].visible_when.text == "not blank(code)"
    history.redo()
    assert history.document.variables[-1].expression.text.startswith("upper(article_no)")


def test_typing_a_name_is_one_undo_step():
    history = History(with_code(example()))
    part = history.document.variables[0].id
    for name in ("A", "Ar", "Art"):
        history.execute(rename_field(history.document, part, name), merge=True)
    assert history.document.variables[-1].expression.text.startswith("upper(art)")
    history.undo()
    assert history.document.variables[0].name == "PartNumber"
    assert history.document.variables[-1].expression.text.startswith("upper(partnumber)")


def test_a_duplicate_name_gets_a_number_in_expressions():
    history = History(with_code(example()))
    description = history.document.variables[1].id
    history.execute(rename_field(history.document, description, "PartNumber"))
    assert history.document.expression_names()[description] == "partnumber_2"
    assert history.document.variables[-1].expression.text == (
        "upper(partnumber) + '/' + partnumber_2"
    )


def test_fields_used_by_expressions_are_listed():
    document = with_code(example())
    part = document.variables[0].id
    assert expression_uses(document, {part}) == ['the field "Code"']
    assert expression_uses(document, {"code"}) == ["the condition of a text"]
    assert expression_uses(document, {document.variables[1].id, "code"})[0] == 'the field "Code"'


def test_a_cycle_is_refused_when_the_expression_is_saved():
    document = with_code(example())
    history = History(document)
    b = Variable(id="b", name="B", expression=Expression(text="code", refs={"code": "code"}))
    history.execute(AddVariable(b))
    with pytest.raises(EditError, match="uses itself"):
        SetVariable.build(
            history.document,
            "code",
            "Change expression",
            expression=expression_value(history.document, "b + 'x'"),
        )


def test_the_input_shows_current_names_and_errors_with_a_position():
    document = with_code(example())
    stale = document.variables[-1].expression
    document.variables[0].name = "Article"  # the stored text still says partnumber
    assert expression_text(document, stale) == "upper(article) + '/' + description"
    assert expression_value(document, "  ") is None
    assert expression_value(document, "article + x ") == {
        "text": "article + x ",  # typed spaces stay while the user types
        "refs": {"article": document.variables[0].id},
    }
    broken = Expression(**expression_value(document, "article + x "))
    assert expression_error(document, broken) == "Unknown name 'x' (character 11)."
    assert expression_error(document, stale) == ""


# ---------------------------------------------------------------- the editor


def test_the_editor_scene_keeps_hidden_elements_faded():
    document = with_code(example())
    document.elements[0].visible_when = Expression(text="False")
    fonts = default_library()
    assert build_scene(document, None, fonts).find(document.elements[0].id) is None
    scene = build_scene(document, None, fonts, keep_hidden=True)
    node = scene.find(document.elements[0].id)
    assert node is not None and node.hidden
    data, _ = canvas_data(scene, fonts)
    flags = {n["id"]: n.get("hidden", False) for n in data["nodes"]}
    assert flags[document.elements[0].id] is True
    assert not any(flags[e.id] for e in document.elements[1:])


@pytest.fixture
def part_label(tmp_path):
    for name in ("part-label.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    app.set_document(tmp_path / "part-label.fpine")
    yield app._current_session()
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_add_a_computed_field_in_the_data_panel(part_label):
    session = part_label
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see(marker="field-0")
        assert widget(user, "field-0-expression-name").text == "In expressions: partnumber"
        user.find(marker="add-field").click()
        user.find(marker="add-field-computed").click()
        await user.should_see(marker="field-2-expression")
        assert session.document.variables[2].name == "Computed"
        await user.should_see("Computed from other fields")

        widget(user, "field-2-expression").value = "upper(partnumber) + nope"
        assert session.document.variables[2].expression.text == "upper(partnumber) + nope"
        assert (
            widget(user, "field-2-expression-error").text == "Unknown name 'nope' (character 21)."
        )
        await user.should_see('The expression of "Computed" has an error: Unknown name')
        widget(user, "field-2-expression").value = "upper(partnumber)"
        assert widget(user, "field-2-expression-error").text == ""
        assert session.data.values(0)[session.document.variables[2].id].text == "PN-0001"
        # the part number is used by the computed field now
        assert widget(user, "field-0-uses").text.endswith('and the field "Computed"')

        widget(user, "field-0-name").value = "Article"
        assert session.document.variables[2].expression.text == "upper(article)"
        assert widget(user, "field-2-expression").value == "upper(article)"


async def test_set_a_condition_in_the_inspector(part_label):
    session = part_label
    text = session.document.elements[0]
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("select", {"ids": [text.id], "scope": None})
        await user.should_see(marker="prop-condition")
        widget(user, "prop-condition").value = "partnumber == 'PN-0001'"
        condition = session.document.elements[0].visible_when
        assert condition.text == "partnumber == 'PN-0001'"
        assert condition.refs == {"partnumber": session.document.variables[0].id}
        widget(user, "prop-condition").value = ""
        assert session.document.elements[0].visible_when is None
        assert isinstance(session.history._undo[-1], SetProperties)
