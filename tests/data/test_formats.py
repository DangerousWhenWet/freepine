"""Issue #123, ADR-0027: value formats of fields."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation
from pydantic import ValidationError

from open_label import app
from open_label.data.formats import apply
from open_label.document.model import (
    Counter,
    DateFormat,
    NumberFormat,
    TextFormat,
    Variable,
)

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


@pytest.mark.parametrize(
    ("value_format", "text", "shown"),
    [
        (None, "Hex bolt", "Hex bolt"),
        (TextFormat(case="upper"), "Hex bolt", "HEX BOLT"),
        (TextFormat(case="lower"), "Hex Bolt", "hex bolt"),
        (TextFormat(), "Hex Bolt", "Hex Bolt"),
        (NumberFormat(), "1234.5", "1235"),  # half up
        (NumberFormat(decimals=2, thousands=","), "1234567.891", "1,234,567.89"),
        (NumberFormat(decimals=2, thousands="."), "1234567.891", "1.234.567,89"),
        (NumberFormat(decimals=1, thousands=" "), "-1234.25", "-1 234.3"),
        (NumberFormat(decimals=3), "2,5", "2.500"),  # a decimal comma in the data
        (NumberFormat(decimals=2), " 7 ", "7.00"),
        (NumberFormat(decimals=2), "n/a", "n/a"),  # not a number: as it is
        (NumberFormat(decimals=2), "NaN", "NaN"),
        (NumberFormat(decimals=2), "", ""),
        (DateFormat(), "2026-12-18", "2026-12-18"),
        (DateFormat(pattern="dd.mm.yyyy"), "2026-12-18", "18.12.2026"),
        (DateFormat(pattern="mm/dd/yyyy"), "2026-12-18T14:30:00", "12/18/2026"),
        (DateFormat(pattern="dd.mm.yyyy"), "2026-02-03 08:00", "03.02.2026"),
        (DateFormat(pattern="dd.mm.yyyy"), "18/12/2026", "18/12/2026"),  # not ISO: as it is
    ],
)
def test_apply(value_format, text, shown):
    assert apply(value_format, text) == shown


def test_a_counter_has_no_format():
    with pytest.raises(ValidationError, match="a counter has no format"):
        Variable(name="N", counter=Counter(), format=TextFormat(case="upper"))


@pytest.fixture
def part_label(tmp_path):
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    app.set_document(tmp_path / "part-label.olabel")
    yield app._current_session()
    app.set_document(None)


def test_values_use_the_format_also_for_stand_ins(part_label):
    session = part_label
    description = session.document.variables[1]
    description.format = TextFormat(case="upper")
    assert session.data.values(0)[description.id].text == "HEX BOLT M6 X 20"
    description.provisional = "washer"
    session.data.sources = {}
    value = session.data.values(0)[description.id]
    assert (value.text, value.provisional) == ("WASHER", True)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_set_formats_in_the_data_panel(part_label):
    session = part_label
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see(marker="field-1-format")
        assert widget(user, "field-1-format").value == "none"
        widget(user, "field-1-format").value = "upper"
        assert session.document.variables[1].format == TextFormat(case="upper")
        description = session.document.variables[1].id
        assert session.data.values(0)[description].text == "HEX BOLT M6 X 20"

        widget(user, "field-1-format").value = "number"
        await user.should_see(marker="field-1-decimals")
        widget(user, "field-1-decimals").value = 2
        widget(user, "field-1-thousands").value = "."
        assert session.document.variables[1].format == NumberFormat(decimals=2, thousands=".")

        widget(user, "field-1-format").value = "date"
        await user.should_see(marker="field-1-pattern")
        await user.should_not_see(marker="field-1-decimals")
        widget(user, "field-1-pattern").value = "mm/dd/yyyy"
        assert session.document.variables[1].format == DateFormat(pattern="mm/dd/yyyy")

        user.find(marker="undo").click()
        await user.should_see(marker="field-1-pattern")
        assert session.document.variables[1].format == DateFormat()
        user.find(marker="undo").click()
        await user.should_see(marker="field-1-decimals")
        assert widget(user, "field-1-thousands").value == "."

        widget(user, "field-1-format").value = "none"
        await user.should_not_see(marker="field-1-decimals")
        assert session.document.variables[1].format is None
