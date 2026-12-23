"""#241: lengths in mm, inches, points or printer dots. The document stays in mm."""

import contextlib
import json
import random

import pytest
from nicegui.testing import user_simulation

from freepine import app, units
from freepine.document import container
from freepine.document.model import (
    BarcodeElement,
    LabelDocument,
    LineElement,
    LiteralPart,
    LiteralRun,
    Media,
    PageSize,
    TextElement,
)
from freepine.document.serialize import to_json
from freepine.media.library import builtin_entries, describe
from freepine.printing.settings import PrintSettings

INCH, POINT, DOTS = units.INCH, units.POINT, units.unit("dots", 180)


# ---------------------------------------------------------------- the units


@pytest.mark.parametrize("unit", [units.MM, INCH, POINT, DOTS, units.unit("dots", 600)])
def test_a_length_keeps_4_decimals_there_and_back(unit):
    rng = random.Random(241)
    for _ in range(5000):
        length = round(rng.uniform(-500, 1500), 4)
        assert unit.to_mm(unit.from_mm(length)) == length


def test_exact_sizes():
    assert INCH.to_mm(1.125) == 28.575 and POINT.to_mm(72) == 25.4
    assert DOTS.to_mm(180) == 25.4 and units.unit("dots", 203).to_mm(203) == 25.4
    assert INCH.size(101.6, 152.4) == "4 \u00d7 6 in"
    assert INCH.size(62, 29) == "2.4409 \u00d7 1.1417 in"
    assert units.MM.size(62, 29.5) == "62 \u00d7 29.5 mm"
    assert POINT.number(25.4) == "72" and DOTS.number(2.54) == "18"


def test_dots_need_a_printer():
    assert units.unit("dots") is units.MM and units.unit("nonsense") is units.MM
    assert units.stock_unit("dots") is units.MM and units.stock_unit("in") is INCH


def test_stock_descriptions():
    tape = Media(kind="tape", width=50.8, height=12)
    assert describe(tape, INCH) == "12 mm tape, labels 2 in long"  # a tape's width is its name
    assert describe(tape) == "12 mm tape, labels 50.8 mm long"
    sheet = Media(
        kind="sheet", width=66.675, height=25.4, columns=3, rows=10,
        page=PageSize(width=215.9, height=279.4),
    )  # fmt: skip
    assert describe(sheet, INCH) == "Sheet 8.5 x 11 in, 3 x 10 labels of 2.625 x 1 in"


@pytest.mark.parametrize("unit", [units.MM, INCH, POINT, DOTS])
def test_ruler_steps_grow(unit):
    steps = [step for step, _ in unit.ruler()["steps"]]
    assert steps == sorted(steps) and all(parts >= 1 for _, parts in unit.steps)
    json.dumps(unit.ruler())


def test_the_setting_is_kept_and_checked(tmp_path):
    path = tmp_path / "settings.json"
    settings = PrintSettings(path)
    assert settings.unit == "mm"
    settings.set_unit("in")
    settings.remember("roll", "Office")
    assert PrintSettings(path).unit == "in"
    path.write_text('{"unit": "furlong", "show_printable": false}')
    assert PrintSettings(path).unit == "mm" and not PrintSettings(path).show_printable
    path.write_text('{"unit": ["in"]}')
    assert PrintSettings(path).unit == "mm"


# ---------------------------------------------------------------- the editor


@pytest.fixture
def label(tmp_path, printing):
    printing.states = type(printing)(printers=["Office"]).states  # 180 dpi
    document = LabelDocument(
        media=Media(kind="roll", width=62, height=29),
        elements=[
            TextElement(id="t", x=2.54, y=3, width=29, height=8, runs=[LiteralRun(text="A")]),
            BarcodeElement(id="b", symbology="qr", module_size=0.5, data=[LiteralPart(text="1")]),
            LineElement(id="l", x=5, y=5, dx=10, dy=0),
        ],
    )
    path = tmp_path / "label.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    yield path
    app.set_document(None)


def document():
    return app._current_session().document


def widget(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


def shown(user, marker):
    return widget(user, marker).props["model-value"]


async def choose(user, key):
    user.find(marker="unit").click()
    user.find(marker=f"unit-{key}").click()


def select(user, *ids):
    user.find(marker="label-canvas").trigger("select", {"ids": list(ids), "scope": None})


async def test_changing_the_unit_changes_no_label(label):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        before = to_json(document())
        for key in ("in", "pt", "dots", "mm"):
            await choose(user, key)
            for ids in ([], ["t"], ["b"], ["l"]):
                select(user, *ids)
                for marker in ("prop-x", "prop-width", "prop-module_size", "prop-end-x"):
                    with contextlib.suppress(AssertionError):  # not all elements have it
                        user.find(marker=marker).trigger("blur")  # entered and left
        assert to_json(document()) == before
        assert not app._current_session().history.modified


async def test_the_inspector_and_the_rulers_use_the_unit(label):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert widget(user, "media-size").text == "Roll  62 \u00d7 29 mm"
        await choose(user, "in")
        await user.should_see("Roll  2.4409 \u00d7 1.1417 in")
        assert widget(user, "unit").text == "in"
        assert widget(user, "label-canvas").props["ruler"] == INCH.ruler()
        assert shown(user, "media-width") == "2.4409"
        select(user, "t")
        assert shown(user, "prop-x") == "0.1000" and widget(user, "prop-x").props["suffix"] == "in"
        assert shown(user, "prop-width") == "1.1417"
        widget(user, "prop-width").value = 1.125
        assert document().find("t").width == 28.575
        assert widget(user, "prop-width").value == 1.125
        assert widget(user, "prop-rotation").props["suffix"] == "\u00b0"
        user.find(marker="undo").click()
        assert document().find("t").width == 29 and shown(user, "prop-width") == "1.1417"
        await choose(user, "pt")
        assert shown(user, "prop-x") == "7.20"
    async with user_simulation(root=app.root) as user:  # kept for the next start
        await user.open("/")
        assert widget(user, "unit").text == "pt"


async def test_typed_dots_are_not_written_over(label):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await choose(user, "dots")
        select(user, "t")
        assert shown(user, "prop-x") == "18.0"
        widget(user, "prop-x").value = 33
        assert document().find("t").x == 4.6567
        assert widget(user, "prop-x").value == 33
        select(user, "b")
        widget(user, "prop-module_size").value = 3
        assert document().find("b").module_size == 0.4233
        assert "0.423 mm (3 dots at 180 dpi)" in widget(user, "prop-prints").text
        select(user, "l")
        widget(user, "prop-end-x").value = 180
        assert document().find("l").dx == 20.4


async def test_dots_are_off_without_a_printer(label, printing):
    printing.states = []
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="unit").click()
        await user.should_see("Printer dots (needs a printer)")
        assert not widget(user, "unit-dots").enabled


async def test_a_new_tape_label_in_inches(label):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await choose(user, "in")
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-tape").click()
        length = widget(user, "new-length")
        assert length.props["suffix"] == "in"
        wanted = next(e.media.width for e in builtin_entries() if e.media.kind == "tape")
        user.find(marker="new-create").click()
        await user.should_see("Tape  ")
        assert document().media.width == wanted  # as in the library: not rounded in inches
        user.find(marker="new").click()
        user.find(marker="new-tape").click()
        widget(user, "new-length").value = 1.5
        user.find(marker="new-create").click()
        await user.should_see("Tape  1.5 \u00d7")
        assert document().media.width == 38.1
