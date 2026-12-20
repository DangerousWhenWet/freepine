"""ADR-0042, #257: locked and do-not-print elements."""

import json
import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.data.dataset import Value
from freepine.document import load
from freepine.document.model import (
    BarcodeElement,
    Expression,
    GroupElement,
    LabelDocument,
    Media,
    ShapeElement,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from freepine.document.serialize import from_json, to_json
from freepine.editing import elements
from freepine.editing.commands import EditError, History
from freepine.printing import planner
from freepine.printing.check import text_fit
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot
from freepine.render.scene import build_scene, canvas_data
from freepine.text.fonts import default_library

EXAMPLES = Path(__file__).parent.parent / "examples"


def label() -> LabelDocument:
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        variables=[Variable(id="pn", name="Part", provisional="PN-1")],
        elements=[
            ShapeElement(id="stock", shape="rectangle", width=50, height=18, do_not_print=True),
            TextElement(id="t", width=3, height=3, runs=[VariableRun(variable="pn")]),
            GroupElement(
                id="g",
                locked=True,
                children=[ShapeElement(id="frame", shape="rectangle", width=9, height=9)],
            ),
            GroupElement(
                id="notes",
                do_not_print=True,
                children=[
                    BarcodeElement(id="b", symbology="ean13", data=[VariablePart(variable="pn")])
                ],
            ),
        ],
    )


def test_the_file_stores_the_flags_only_when_set():
    document = label()
    data = json.loads(to_json(document))
    stock, text, group, notes = data["elements"]
    assert stock["do_not_print"] is True and "locked" not in stock
    assert "locked" not in text and "do_not_print" not in text
    assert group["locked"] is True and "locked" not in group["children"][0]
    assert notes["do_not_print"] is True
    assert from_json(to_json(document)) == document


def test_printing_leaves_out_elements_that_do_not_print_and_the_editor_marks_them():
    document = label()
    fonts = default_library()
    printed = build_scene(document, None, fonts)
    assert {n.id for n in printed.walk()} == {"t", "g", "frame"}
    editor = build_scene(document, None, fonts, keep_unprinted=True)
    assert {n.id for n in editor.walk()} == {"stock", "t", "g", "frame", "notes", "b"}
    data, _ = canvas_data(editor, fonts)
    flags = {n["id"]: (n.get("noPrint", False), n.get("locked", False)) for n in data["nodes"]}
    assert flags == {
        "stock": (True, False),
        "t": (False, False),
        "g": (False, True),
        "notes": (True, False),
    }
    group = next(n for n in data["nodes"] if n["id"] == "g")
    assert group["children"][0]["locked"] is True  # a locked group locks its children


def test_preflight_does_not_check_elements_that_do_not_print():
    document = label()
    snapshot = Snapshot(document, 0, lambda r: {"pn": Value("PN-1")})
    job = planner.plan_snapshot(document, snapshot, Choices(records=[0]))
    assert job.failures == []  # the EAN-13 of "PN-1" cannot be encoded, but it does not print
    assert [f.element.id for f in text_fit(document, {"pn": Value("PN-1")}, default_library())] == [
        "t"
    ]
    document.find("t").do_not_print = True
    assert text_fit(document, {"pn": Value("PN-1")}, default_library()) == []


def test_lock_and_print_commands_undo():
    history = History(label())
    history.execute(elements.set_flag(history.document, ["t", "stock"], "locked", True))
    assert history.document.find("t").locked and history.document.find("stock").locked
    assert history.undo_label == "Lock"
    history.undo()
    assert not history.document.find("t").locked
    history.execute(elements.set_flag(history.document, ["stock"], "do_not_print", False))
    assert not history.document.find("stock").do_not_print
    with pytest.raises(EditError, match="Nothing to change"):
        elements.set_flag(history.document, ["stock"], "do_not_print", False)


def test_a_pasted_condition_and_computed_field_keep_their_fields():
    source = label()
    source.variables.append(
        Variable(id="code", name="Code", expression=Expression(text="part", refs={"part": "pn"}))
    )
    source.find("t").visible_when = Expression(text="code != ''", refs={"code": "code"})
    clip = elements.copy(source, ["t"], origin=source)
    assert [v.id for v in clip.variables] == ["pn", "code"]  # the computed field's input too

    target = load(EXAMPLES / "part-label.fpine").document
    history = History(target)
    command, (pasted,) = elements.paste(history.document, clip, None, origin=history)
    history.execute(command)
    names = {v.name: v for v in history.document.variables}
    code = names["Code"]
    assert code.expression.refs == {"part": names["Part"].id}
    assert history.document.find(pasted).visible_when.refs == {"code": code.id}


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


async def test_lock_from_the_context_menu_and_print_from_the_inspector(part_label):
    session = part_label
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-text"], "scope": None}
        )
        await user.should_see(marker="prop-locked")
        assert widget(user, "ctx-lock").enabled and not widget(user, "ctx-unlock").enabled
        user.find(marker="ctx-lock").click()
        assert session.document.find("part-number-text").locked
        assert widget(user, "ctx-unlock").enabled and not widget(user, "ctx-lock").enabled
        assert widget(user, "prop-locked").value is True

        widget(user, "prop-do-not-print").value = True
        assert session.document.find("part-number-text").do_not_print
        assert session.history.undo_label == "Do not print"
        assert widget(user, "ctx-print-again").enabled
