"""#346, ADR-0041: prompt defaults are the same in the editor, Preview, Print and Operator."""

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data.dataset import DataSet, Value
from freepine.document import container, load
from freepine.document.model import (
    Expression,
    LabelDocument,
    Lookup,
    Media,
    Prompt,
    SqlParameter,
    SqlSource,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.printing.form import FormState, form
from freepine.printing.selection import Snapshot

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def prompted(field_id: str, text: str | None, **prompt) -> Variable:
    default = Expression(text=text) if text is not None else None
    return Variable(
        id=field_id,
        name=field_id.capitalize(),
        provisional="sample",
        prompt=Prompt(**{"input": "text", **prompt, "default": default}),
    )


def label(*variables: Variable) -> LabelDocument:
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        variables=list(variables),
        elements=[
            TextElement(
                id="t",
                width=40,
                height=8,
                runs=[VariableRun(variable=v.id) for v in variables],
            )
        ],
    )


def both(document: LabelDocument, now: datetime | None = None) -> list[tuple[str, str]]:
    """Each prompted field's value in the editor and its default in the print form."""
    data = DataSet(document, None)
    data.refresh()
    editor = data.values(0, now=now)
    state = FormState.start(form(document))
    return [(editor[v.id].text, state.value(v.id)) for v in document.variables if v.prompt]


@pytest.mark.parametrize(
    ("default", "editor", "printed"),
    [
        ("'Hello'", "Hello", "Hello"),  # Codex's case on 0c69988: the editor showed "sample"
        ("1 + 2", "3", "3"),  # the form showed nothing
        ("upper('lot') + f'{7:03}'", "LOT007", "LOT007"),
        ("''", "sample", ""),  # empty: the editor falls back to the provisional value
        (None, "sample", ""),
        ("number('x')", "sample", ""),  # an error gives no default
        ("'a-b'.split('-')[1].upper()", "B", "B"),  # ADR-0050
    ],
)
def test_defaults_without_data(default, editor, printed):
    assert both(label(prompted("g", default))) == [(editor, printed)]


def test_checkbox_and_date_defaults():
    document = label(
        Variable(id="d", name="Printed", clock="date"),
        prompted("ok", "True", input="checkbox", on_value="Y", off_value="N"),
        prompted("off", None, input="checkbox"),
        prompted("due", "add_days(printed, 7)", input="date"),
    )
    document.variables[-1].prompt.default.refs["printed"] = "d"
    now = datetime(2026, 12, 20, 9, 30)
    # the form has no print date before the dialog calculates it with the data
    assert both(document, now) == [("Y", "Y"), ("false", "false"), ("2026-12-27", "")]


# ---------------------------------------------------------------- with a lookup


@pytest.fixture
def folder(tmp_path):
    for name in ("part-label.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    with sqlite3.connect(tmp_path / "weights.db") as connection:
        connection.execute("CREATE TABLE weights (pn TEXT, weight TEXT)")
        connection.executemany(
            "INSERT INTO weights VALUES (?, ?)", [("PN-0001", "5 g"), ("PN-0002", "7 g")]
        )
    connection.close()
    return tmp_path


def scanned(folder: Path) -> LabelDocument:
    """A scanned part number looks up its weight; the "Net" input defaults to it."""
    document = load(folder / "part-label.fpine").document
    document.sources.append(
        SqlSource(
            id="w",
            name="weights",
            driver="sqlite",
            path="weights.db",
            query="SELECT weight FROM weights WHERE pn = :pn",
            parameters=[SqlParameter(name="pn", field="scan")],
            lookup=Lookup(),
        )
    )
    document.variables += [
        Variable(id="scan", name="Scan", prompt=Prompt(input="text")),
        Variable(id="weight", name="Weight", source="w", column="weight", provisional="? g"),
        Variable(
            id="net",
            name="Net",
            provisional="? g",
            prompt=Prompt(
                input="text",
                required=False,
                remember=True,
                default=Expression(text="weight", refs={"weight": "weight"}),
            ),
        ),
    ]
    document.elements[0].runs.append(VariableRun(variable="net"))
    return LabelDocument.model_validate(document.model_dump())


def snapshot_for(document, data, state) -> Snapshot:
    return Snapshot(
        document, data.records(), data.values, inputs=state.values(), lookup=data.lookups
    )


def test_a_default_follows_a_lookup_and_typed_values_win(folder):
    document = scanned(folder)
    data = DataSet(document, folder, trust=lambda source: True)
    data.refresh()
    state = FormState.start(form(document))
    assert state.value("net") == ""
    state.set("scan", "PN-0002")
    snapshot = snapshot_for(document, data, state)
    assert state.update_defaults(snapshot.values(0)) == ["net"]
    assert state.value("net") == "7 g"
    # Preview, Print and Operator read the same value from the snapshot
    assert snapshot.values(0)["net"].text == "7 g"
    assert snapshot.values(3)["net"].text == "7 g"

    state.set("scan", "PN-0001")
    assert state.update_defaults(snapshot_for(document, data, state).values(0)) == ["net"]
    assert state.value("net") == "5 g"

    state.set("net", "6 g")  # typed: the default no longer shows
    state.set("scan", "PN-0002")
    snapshot = snapshot_for(document, data, state)
    assert state.update_defaults(snapshot.values(0)) == []
    assert state.value("net") == "6 g" and snapshot.values(0)["net"].text == "6 g"

    remembered = FormState.start(form(document), {"net": "8 g"})
    remembered.set("scan", "PN-0001")
    assert remembered.update_defaults(snapshot_for(document, data, remembered).values(0)) == []
    assert remembered.value("net") == "8 g"  # a remembered value wins over the default too


def test_the_editor_shows_the_default_from_its_provisional_inputs(folder):
    document = scanned(folder)
    data = DataSet(document, folder, trust=lambda source: True)
    data.refresh()
    # no scan in the editor: the lookup has no row, the default is empty: "? g" shows
    assert data.values(0)["net"].text == "? g"
    assert data.values(0)["net"].defaulted


async def test_the_operator_form_fills_the_default_after_the_lookup(folder, printing):
    document = scanned(folder)
    path = folder / "net.fpine"
    container.save(container.DocumentPackage(document), path)
    app.set_document(path)
    app._current_session().allow_query("w", always=False)
    printing.states = type(printing)(printers=["Office"]).states
    try:
        async with user_simulation(root=app.operator_root) as user:
            await user.open("/")
            await user.should_see(marker="live-2-input")
            (scan,) = user.find(marker="live-1-input").elements
            (net,) = user.find(marker="live-2-input").elements
            assert net.value == ""
            scan.value = "PN-0002"
            user.find(marker="live-1-input").trigger("keydown.enter", {})
            await user.should_see("Weight · 7 g")
            assert net.value == "7 g"
            net.value = "6 g"
            scan.value = "PN-0001"
            user.find(marker="live-1-input").trigger("keydown.enter", {})
            await user.should_see("Weight · 5 g")
            assert net.value == "6 g"  # typed: kept
    finally:
        app.set_document(None)


def test_values_from_the_form_say_whether_they_are_defaults():
    document = label(prompted("g", "'Hello'"))
    state = FormState.start(form(document))
    assert state.values()["g"] == Value("Hello") and state.values()["g"].defaulted
    state.set("g", "Hi")
    assert not state.values()["g"].defaulted
