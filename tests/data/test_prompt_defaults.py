"""Default expressions across the editor, form preview and live print form (#346)."""

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data.dataset import DataSet
from freepine.document import container
from freepine.document.model import Expression, LabelDocument, Media, Prompt, Variable
from freepine.printing.form import FormState, form


def prompt(key, text, **refs):
    return Variable(
        id=key,
        name=key,
        provisional="sample",
        prompt=Prompt(input="text", default=Expression(text=text, refs=refs)),
    )


def test_defaults_in_dependency_order_and_overrides(tmp_path):
    end = prompt("endvalue", "middle + '!'", middle="middle")
    middle = prompt("middle", "startvalue + ' world'", startvalue="startvalue")
    start = prompt("startvalue", "'Hello'")
    start.name = "Greeting"
    start.prompt.remember = True
    doc = LabelDocument(
        media=Media(width=50, height=12), variables=[end, middle, start, prompt("blank", "''")]
    )
    data = DataSet(doc, tmp_path)
    assert data.values(0)["endvalue"].text == "Hello world!"
    assert data.values(0)["blank"].text == "sample"
    state = FormState.start(form(doc), {"startvalue": "Saved"})
    state.update_defaults(data, 0)
    assert state.value("endvalue") == "Saved world!"
    assert state.value("blank") == ""
    state.set("middle", "Typed")
    state.set("startvalue", "Changed")
    state.update_defaults(data, 0)
    assert state.value("endvalue") == "Typed!"
    state.set("endvalue", "")
    state.update_defaults(data, 0)
    assert state.value("endvalue") == ""


def test_cycle_is_reported_without_repeating_reads(tmp_path):
    doc = LabelDocument(
        media=Media(width=50, height=12),
        variables=[
            prompt("leftkey", "rightkey", rightkey="rightkey"),
            prompt("rightkey", "leftkey", leftkey="leftkey"),
        ],
    )
    data = DataSet(doc, tmp_path)
    state = FormState.start(form(doc))
    state.update_defaults(data, 0)
    assert "depend on each other" in state.check("leftkey").message
    state.set("leftkey", "Valid")
    state.update_defaults(data, 0)
    assert state.value("rightkey") == "Valid"


@pytest.mark.parametrize("operator", [False, True])
async def test_recalculate_until_typed(tmp_path, printing, operator):
    doc = LabelDocument(
        media=Media(width=50, height=12),
        variables=[
            prompt("inputkey", "'Hello'"),
            prompt("computeddefault", "inputkey + '!'", inputkey="inputkey"),
            prompt("amount", "1 + 2"),
        ],
    )
    path = tmp_path / "defaults.fpine"
    container.save(container.DocumentPackage(doc), path)
    app.set_document(path)
    printing.states = type(printing)(printers=["Office"]).states
    try:
        async with user_simulation(root=app.operator_root if operator else app.root) as user:

            def widget(marker):
                (item,) = user.find(marker=marker).elements
                return item

            await user.open("/")
            if not operator:
                user.find(marker="tab-data").click()
                widget("data-view").value = "form"
                user.find(marker="show-form-preview").click()
                assert widget("preview-3-input").value == "3"
                widget("preview-1-input").value = "Trial"
                assert widget("preview-2-input").value == "Trial!"
                user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="live-1-input")
            assert widget("live-2-input").value == "Hello!"
            assert widget("live-3-input").value == "3"
            widget("live-1-input").value = "Next"
            assert widget("live-2-input").value == "Next!"
            widget("live-2-input").value = "Override"
            widget("live-1-input").value = "Last"
            assert widget("live-2-input").value == "Override"
    finally:
        app.set_document(None)
