"""Issue #122, ADR-0027: fields in the Data panel."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.data_panel import free_name, uses_text
from open_label.document import load
from open_label.document.model import TextElement, Variable

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def test_free_name_adds_a_number():
    document = load(EXAMPLES / "part-label.olabel").document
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
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    app.set_document(tmp_path / "part-label.olabel")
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
