"""Issue #122, ADR-0027: fields in the Data panel."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.data_panel import free_name, uses_text
from freepine.document import load
from freepine.document.model import PrintSettings, TextElement, Variable

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def test_free_name_adds_a_number():
    document = load(EXAMPLES / "part-label.fpine").document
    assert free_name(document, "Bin") == "Bin"
    assert free_name(document, "PartNumber") == "PartNumber 2"
    document.variables.append(Variable(name="PartNumber 2"))
    assert free_name(document, "PartNumber") == "PartNumber 3"


def test_uses_text_names_elements():
    named = TextElement(name="Title", x=0, y=0, width=1, height=1)
    plain = TextElement(x=0, y=0, width=1, height=1)
    assert uses_text([named]) == '"Title"'
    assert uses_text([named, plain]) == '"Title" and a text'
    assert uses_text([plain] * 4) == "4 elements"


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


async def open_data(user: User) -> None:
    await user.open("/")
    user.find(marker="tab-data").click()
    await user.should_see(marker="field-0")


async def test_add_a_field_from_a_column_rename_and_remove_it(part_label):
    session = part_label
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        assert widget(user, "field-0-name").value == "PartNumber"
        assert widget(user, "field-0-remove").enabled is False
        assert widget(user, "field-0-uses").text == "Used by a text and a barcode"
        user.find(marker="add-field").click()
        user.find(marker="add-field-Bin").click()
        await user.should_see(marker="field-2")
        variable = session.document.variables[2]
        assert (variable.name, variable.column) == ("Bin", "Bin")
        assert widget(user, "field-2-remove").enabled is True
        await user.should_see("Column 'Bin' of Parts")

        widget(user, "field-2-name").value = "Shelf"
        assert session.document.variables[2].name == "Shelf"
        assert widget(user, "field-2-remove").props["aria-label"] == "Remove field Shelf"
        user.find(marker="undo").click()
        await user.should_see(marker="field-2-name")
        assert session.document.variables[2].name == "Bin"
        assert widget(user, "field-2-name").value == "Bin"
        assert widget(user, "field-2-remove").props["aria-label"] == "Remove field Bin"

        user.find(marker="field-2-remove").click()
        await user.should_not_see(marker="field-2")
        assert [v.name for v in session.document.variables] == ["PartNumber", "Description"]


async def test_a_used_field_says_where_it_is_used(part_label):
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        text = widget(user, "field-1-uses").text
        assert text == "Used by a text", text


async def test_without_a_source_add_field_offers_print_date_and_time():
    app.set_document(None)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            await user.should_see("No field.")
            user.find(marker="add-field").click()
            assert user.find(marker="add-field-date").elements
            assert user.find(marker="add-field-time").elements
    finally:
        app.set_document(None)


async def test_form_order_preview_and_undo(part_label):
    doc = part_label.document
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        user.find(marker="add-prompt").click()
        user.find(marker="show-form-preview").click()
        first = doc.prompted()[0]
        widget(user, "prompt-name").value = "Attendee"
        widget(user, "prompt-caption").value = "Your name"
        widget(user, "prompt-remember").value = True
        assert first.prompt.remember
        assert widget(user, "preview-1-caption").text == "1 · Your name *"
        user.find(marker="add-prompt").click()
        widget(user, "prompt-frequency").value = True
        second = doc.prompted()[1]
        assert second.prompt.per_label
        user.find(marker="add-prompt").click()
        third = doc.prompted()[2]
        widget(user, "form-enter").value = True
        assert widget(user, "preview-3-caption").text == f"3 · {second.name} *"
        user.find("Earlier").click()
        assert doc.prompted() == [third, second, first]
        assert doc.print.print_when_complete
        user.find(marker="undo").click()
        assert doc.prompted() == [first, second, third]
        user.find(marker="preview-1").click()
        assert widget(user, "prompt-name").value == "Attendee"
        widget(user, "prompt-required").value = False
        assert widget(user, "prompt-1-caption").text == "1 · Your name"
        assert widget(user, "preview-1-caption").text == "1 · Your name"


async def test_prompt_validation_and_input_changes(part_label):
    doc = part_label.document
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        user.find(marker="add-prompt").click()
        field = doc.prompted()[0]
        widget(user, "prompt-max_length").value = "32"
        assert field.prompt.max_length == 32
        widget(user, "prompt-input").value = "number"
        assert field.prompt.max_length is None
        widget(user, "prompt-min").value = "5"
        widget(user, "prompt-max").value = "2"
        assert field.prompt.max is None
        assert widget(user, "prompt-max").error
        widget(user, "prompt-max").value = "20"
        assert field.prompt.max == "20"
        widget(user, "prompt-input").value = "date"
        assert field.prompt.min is None
        widget(user, "prompt-input").value = "checkbox"
        widget(user, "prompt-on_value").value = "Yes"
        assert field.prompt.checked_value == "Yes"
        widget(user, "prompt-input").value = "choice"
        widget(user, "choice-0-value").value = "A"
        widget(user, "choice-0-caption").value = "Adult"
        widget(user, "prompt-default").value = "A"
        assert field.prompt.default.text == "A"
        assert field.prompt.choices[0].caption == "Adult"
        assert field.prompt.on_value is None


async def test_per_label_refused_for_quantity_field(part_label):
    doc = part_label.document
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        user.find(marker="add-prompt").click()
        field = doc.prompted()[0]
        doc.print = PrintSettings(quantity_field=field.id)
        widget(user, "prompt-frequency").value = True
        assert not field.prompt.per_label
        assert widget(user, "prompt-frequency").value is False
        assert doc.print.quantity_field == field.id


async def test_preview_is_temporary_and_uses_model_defaults(part_label):
    doc = part_label.document
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        user.find(marker="add-prompt").click()
        widget(user, "prompt-input").value = "number"
        widget(user, "prompt-min").value = "3"
        widget(user, "prompt-default").value = "12"
        before = doc.model_dump()
        user.find(marker="show-form-preview").click()
        assert widget(user, "preview-1-input").value == "12"
        widget(user, "preview-1-input").value = "1"
        assert "3" in widget(user, "preview-1-error").text
        widget(user, "preview-1-input").value = "4"
        assert not widget(user, "preview-1-error").text
        assert doc.model_dump() == before
        widget(user, "prompt-caption").value = "Count"
        assert widget(user, "preview-1-input").value == "4"
        user.find(marker="reset-preview").click()
        assert widget(user, "preview-1-input").value == "12"
        user.find(marker="close-preview").click()
        assert widget(user, "show-form-preview").props["aria-expanded"] == "false"
        user.find(marker="show-form-preview").click()
        widget(user, "data-view").value = "data"
        await user.should_not_see(marker="form-preview")


async def test_preview_group_order_and_moving_across_groups(part_label):
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        for label, group in [("First", "Names"), ("Age", ""), ("Last", "Names")]:
            user.find(marker="add-prompt").click()
            widget(user, "prompt-caption").value = label
            widget(user, "prompt-group").value = group
        user.find(marker="show-form-preview").click()
        assert widget(user, "preview-2-caption").text == "2 · Last *"
        assert widget(user, "prompt-2-caption").text == "2 · Last *"
        user.find("Later").click()
        assert widget(user, "preview-1-caption").text == "1 · Age *"
        user.find(marker="undo").click()
        assert widget(user, "preview-1-caption").text == "1 · First *"
        widget(user, "prompt-input").value = "checkbox"
        widget(user, "preview-2-input").value = True
        widget(user, "prompt-input").value = "choice"
        widget(user, "preview-2-input").value = "Option 1"
        widget(user, "prompt-input").value = "date"
        widget(user, "preview-2-input").value = "invalid"
        assert "date" in widget(user, "preview-2-error").text


async def test_default_binds_to_the_field_after_rename(part_label):
    async with user_simulation(root=app.root) as user:
        await open_data(user)
        widget(user, "data-view").value = "form"
        user.find(marker="add-prompt").click()
        widget(user, "prompt-name").value = "Greeting"
        widget(user, "prompt-default").value = "'Hi'"
        user.find(marker="add-prompt").click()
        widget(user, "prompt-default").value = "greeting + '!'"
        first, second = part_label.document.prompted()
        assert second.prompt.default.refs == {"greeting": first.id}
        user.find(marker="show-form-preview").click()
        assert widget(user, "preview-2-input").value == "Hi!"
        widget(user, "preview-1-input").value = "Trial"
        assert widget(user, "preview-2-input").value == "Trial!"
        widget(user, "preview-2-input").value = "Override"
        widget(user, "preview-1-input").value = "Changed"
        assert widget(user, "preview-2-input").value == "Override"
        user.find(marker="reset-preview").click()
        user.find(marker="preview-1").click()
        widget(user, "prompt-name").value = "Welcome"
        user.find(marker="preview-2").click()
        assert widget(user, "prompt-default").value == "welcome + '!'"
        assert widget(user, "preview-2-input").value == "Hi!"
        widget(user, "prompt-default").value = "welcome +"
        assert "character" in widget(user, "prompt-default-error").text
