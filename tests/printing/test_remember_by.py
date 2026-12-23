"""#391, ADR-0049: one remembered value for each value of a key field."""

import json

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data.dataset import Value
from freepine.document import container
from freepine.document.model import (
    Counter,
    CsvSource,
    Expression,
    LabelDocument,
    Lookup,
    Media,
    Prompt,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.document.serialize import from_json, to_json
from freepine.editing.commands import EditError, RemoveVariables, SetVariable, expression_uses
from freepine.printing import form as form_module
from freepine.printing.form import FormState, Remembered, form

ROWS = [("1", "Red"), ("2", "Green"), ("3", "Blue")]


def lot(by="bottle", **prompt) -> Variable:
    settings = {"input": "text", "per_label": True, "remember": True, "remember_by": by, **prompt}
    return Variable(id="lot", name="Lot", prompt=Prompt(**settings))


def label(*variables) -> LabelDocument:
    variables = [
        Variable(id="bottle", name="Bottle", source="s", column="Bottle"),
        Variable(id="color", name="Color", source="s", column="Color"),
        *(variables or [lot()]),
    ]
    return LabelDocument(
        media=Media(kind="tape", width=60, height=12),
        sources=[CsvSource(id="s", name="Bottles", path="bottles.csv")],
        variables=variables,
        elements=[
            TextElement(
                id="t",
                width=50,
                height=8,
                runs=[VariableRun(variable=v.id) for v in variables],
            )
        ],
    )


def bottle(text, **value):
    return {"bottle": Value(text, **value)}


# ---------------------------------------------------------------- the setting


def test_the_setting_is_stored_and_needs_remember():
    document = label()
    assert json.loads(to_json(document))["variables"][2]["prompt"]["remember_by"] == "bottle"
    assert from_json(to_json(document)) == document
    assert "remember_by" not in to_json(label(lot(by=None)))
    with pytest.raises(ValueError, match="needs remember"):
        lot(remember=False)


def test_an_expression_or_another_input_can_be_the_key():
    refs = {"Bottle": "bottle"}
    label(
        Variable(id="key", name="Key", expression=Expression(text="Bottle + 'x'", refs=refs)),
        lot(by="key"),
    )
    label(
        Variable(id="scan", name="Scan", prompt=Prompt(input="text", per_label=True)), lot("scan")
    )
    label(
        Variable(id="scan", name="Scan", prompt=Prompt(input="text")), lot("scan", per_label=False)
    )


@pytest.mark.parametrize(
    ("variables", "message"),
    [
        ([lot(by="nope")], "unknown field 'nope'"),
        ([lot(by="lot")], "depends on it"),
        (
            [
                Variable(
                    id="up", name="Up", expression=Expression(text="Lot + 'x'", refs={"Lot": "lot"})
                ),
                lot(by="up"),
            ],
            "depends on it",
        ),
        (
            [
                Variable(
                    id="b",
                    name="B",
                    prompt=Prompt(input="text", per_label=True, remember=True, remember_by="lot"),
                ),
                lot(by="b"),
            ],
            "depends on it",
        ),
        ([Variable(id="n", name="N", counter=Counter()), lot(by="n")], "changes with each print"),
        ([Variable(id="d", name="D", clock="date"), lot(by="d")], "changes with each print"),
        ([lot(per_label=False)], "asked once per job"),
        (
            [
                Variable(id="scan", name="Scan", prompt=Prompt(input="text", per_label=True)),
                lot(by="scan", per_label=False),
            ],
            "asked once per job",
        ),
    ],
)
def test_keys_that_cannot_work_are_refused(variables, message):
    with pytest.raises(ValueError, match=message):
        label(*variables)


def test_a_looked_up_key_that_depends_on_the_input_is_refused():
    data = label(lot(by=None)).model_dump()
    data["sources"].append(
        CsvSource(
            id="w", name="W", path="w.csv", lookup=Lookup(key_column="K", key_field="lot")
        ).model_dump()
    )
    data["variables"].append(Variable(id="v", name="V", source="w", column="V").model_dump())
    LabelDocument.model_validate(data)
    data["variables"][2]["prompt"]["remember_by"] = "v"
    with pytest.raises(ValueError, match="depends on it"):
        LabelDocument.model_validate(data)


def test_edits_keep_the_key_valid():
    document = label()
    with pytest.raises(EditError, match="asked once per job"):
        SetVariable.build(document, "lot", prompt=lot(per_label=False).prompt)
    assert expression_uses(document, {"bottle"}) == ['the remembered values of "Lot"']
    command = RemoveVariables(["bottle", "color"], "s")  # its source is removed
    command.apply(document)
    document.check()
    assert document.variables[0].prompt.remember_by is None
    command.revert(document)
    assert document == label().model_copy(update={"document_id": document.document_id})


# ---------------------------------------------------------------- the values


def test_the_value_follows_the_key_and_a_typed_value_wins():
    state = FormState.start(form(label()), keyed={"lot": {"1": "L1", "3": "L3"}})
    assert state.update_remembered(bottle(" 1 ")) == ["lot"]
    assert state.value("lot") == "L1"
    assert state.remembered_note("lot") == "Remembered for Bottle 1. Check it."
    assert state.update_remembered(bottle("2")) == ["lot"]
    assert (state.value("lot"), state.remembered_note("lot")) == ("", "")
    state.set("lot", "typed")
    assert state.update_remembered(bottle("3")) == []
    assert (state.value("lot"), state.remembered_note("lot")) == ("typed", "")


@pytest.mark.parametrize(
    "value",
    [Value(""), Value("1", provisional=True), Value("1", problem="x"), Value("1", no_match=True)],
)
def test_without_a_key_nothing_is_filled_in_or_kept(tmp_path, value):
    shape = form(label())
    state = FormState.start(shape, keyed={"lot": {"": "bad", "1": "L1"}})
    state.update_remembered({"bottle": value})
    assert state.value("lot") == ""
    state.set("lot", "x")
    store = Remembered(tmp_path / "r.json")
    store.save("doc", shape, state)
    assert store.load_keyed("doc", shape) == {}


def test_a_key_without_a_value_uses_the_default():
    state = FormState.start(form(label()))
    state.set_default("lot", "NEW")
    state.update_remembered(bottle("2"))
    assert (state.value("lot"), state.remembered_note("lot")) == ("NEW", "")


def test_the_store_keeps_the_keys_used_last(tmp_path, monkeypatch):
    monkeypatch.setattr(form_module, "MAX_KEYS", 2)
    shape, store = form(label()), Remembered(tmp_path / "r.json")
    for key, value in [("1", "A"), ("2", "B"), ("1", "C"), ("3", "D")]:
        state = FormState.start(shape)
        state.update_remembered(bottle(key))
        state.set("lot", value)
        store.save("doc", shape, state)
    assert store.load_keyed("doc", shape) == {"lot": {"1": "C", "3": "D"}}
    assert store.load("doc") == {}  # not a value for all labels
    other = form(label(lot(by="color")))
    assert store.load_keyed("doc", other) == {}  # kept for another key field
    plain = form(label(lot(by=None)))
    assert FormState.start(plain, store.load("doc")).value("lot") == ""


def test_a_value_for_all_labels_is_not_used_for_a_key(tmp_path):
    state = FormState.start(form(label()), {"lot": "old"})
    state.update_remembered(bottle("1"))
    assert state.value("lot") == ""


# ---------------------------------------------------------------- the dialog


def write_rows(path, rows):
    path.write_text("Bottle,Color\n" + "".join(f"{b},{c}\n" for b, c in rows))


@pytest.fixture
def saved(tmp_path, printing):
    printing.states = type(printing)(printers=["Office"]).states

    def save(document, rows=ROWS):
        write_rows(tmp_path / "bottles.csv", rows)
        path = tmp_path / "bottles.fpine"
        container.save(container.DocumentPackage(document), path)
        app.set_document(path)

    yield save
    app.set_document(None)


def widget(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


def note(user):
    """The note of the first input. A hidden note is not found: it is empty."""
    try:
        return widget(user, "live-1-remembered").text
    except AssertionError:
        return ""


async def print_all(user, entries, printing):
    """Print all records. `entries`: for each label, the value that the form shows, and
    the value to type or None."""
    await user.open("/")
    user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
    await user.should_see(marker="print")
    widget(user, "print-records").value = True
    notes = []
    for shown, typed in entries:
        assert widget(user, "live-1-input").value == shown
        notes.append(note(user))
        if typed is not None:
            widget(user, "live-1-input").value = typed
            assert note(user) == ""
        done = len(printing.jobs) + 1
        user.find(marker="print-send").click()
        await user.should_see(f"(job Office-{done})")
    return notes


def texts(printing):
    return [job["scenes"][0].find("t").text.text for job in printing.jobs]


async def test_each_record_gets_its_own_last_value_after_the_rows_move(saved, printing):
    document = label()
    saved(document)
    async with user_simulation(root=app.root) as user:
        notes = await print_all(user, [("", "L1"), ("", "L2"), ("", "L3")], printing)
    assert notes == ["", "", ""]
    saved(document, [ROWS[2], ("4", "Pink"), ROWS[0]])
    async with user_simulation(root=app.root) as user:
        notes = await print_all(user, [("L3", None), ("", "L4"), ("L1", "L1b")], printing)
    assert notes == [
        "Remembered for Bottle 3. Check it.",
        "",
        "Remembered for Bottle 1. Check it.",
    ]
    assert texts(printing) == [
        "1RedL1",
        "2GreenL2",
        "3BlueL3",
        "3BlueL3",
        "4PinkL4",
        "1RedL1b",
    ]


async def test_without_a_key_the_last_value_is_marked(saved, printing):
    saved(label(lot(by=None)))
    async with user_simulation(root=app.root) as user:
        notes = await print_all(user, [("", "A"), ("A", None), ("A", "B")], printing)
    assert notes == ["", *["Last value entered. Check it."] * 2]
    assert texts(printing) == ["1RedA", "2GreenA", "3BlueB"]


async def test_a_later_label_with_the_same_key_gets_the_value_of_this_job(saved, printing):
    saved(label(), [ROWS[0], ROWS[1], ROWS[0]])
    async with user_simulation(root=app.root) as user:
        await print_all(user, [("", "L1"), ("", "L2"), ("L1", None)], printing)


async def test_a_typed_key_fills_in_its_value_and_what_depends_on_it(saved, printing, tmp_path):
    copy = Expression(text="Lot", refs={"Lot": "lot"})
    saved(
        label(
            Variable(id="scan", name="Scan", prompt=Prompt(input="text")),
            lot(by="scan", per_label=False),
            Variable(id="copy", name="Copy", prompt=Prompt(input="text", default=copy)),
        )
    )
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="live-1-input")
        for index, (scan, value) in enumerate([("A", "L-A"), ("B", "L-B")], 1):
            widget(user, "live-1-input").value = scan
            widget(user, "live-2-input").value = value
            user.find(marker="print-send").click()
            await user.should_see(f"(job Office-{index})")
        assert widget(user, "live-2-input").value == ""
        widget(user, "live-1-input").value = "A"
        assert widget(user, "live-2-input").value == "L-A"
        assert widget(user, "live-3-input").value == "L-A"
        assert widget(user, "live-2-remembered").text == "Remembered for Scan A. Check it."
        widget(user, "live-1-input").value = "AB"
        assert widget(user, "live-2-input").value == ""
        assert widget(user, "live-3-input").value == ""


# ---------------------------------------------------------------- the Data panel


async def test_the_data_panel_sets_the_key(saved):
    saved(label(lot(by=None, remember=False)))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        widget(user, "data-view").value = "form"
        prompt = lambda: app._current_session().document.variables[2].prompt  # noqa: E731
        await user.should_not_see(marker="prompt-remember_by")
        widget(user, "prompt-remember").value = True
        key = widget(user, "prompt-remember_by")
        assert key.options == {"": "All labels", "bottle": "Bottle", "color": "Color"}
        key.value = "bottle"
        assert prompt().remember_by == "bottle"
        widget(user, "prompt-frequency").value = False  # the key differs between records
        assert prompt().per_label and widget(user, "prompt-frequency").value is True
        widget(user, "prompt-remember_by").value = ""
        assert prompt().remember_by is None and prompt().remember
        widget(user, "prompt-remember_by").value = "color"
        widget(user, "prompt-remember").value = False
        assert prompt().remember_by is None
        await user.should_not_see(marker="prompt-remember_by")
        user.find(marker="undo").click()
        assert prompt().remember_by == "color"
