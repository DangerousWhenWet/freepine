"""#389, ADR-0049: labels with per-label inputs that are held and print as one job."""

import asyncio
import json

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data.dataset import Value
from freepine.document import container
from freepine.document.model import (
    Counter,
    CsvSource,
    LabelDocument,
    Media,
    PageSize,
    PrintSettings,
    Prompt,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.document.serialize import from_json, to_json
from freepine.printing import planner
from freepine.printing.form import FormState, LabelSteps, Remembered, StaleProof, form
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot

TAPE = Media(kind="tape", width=60, height=12)


def label(*extra, media=TAPE, output="together", quantity=None, **lot) -> LabelDocument:
    prompt = Prompt(**{"input": "text", "per_label": True, **lot})
    variables = [
        Variable(id="bottle", name="Bottle", source="s", column="Bottle"),
        Variable(id="qty", name="Qty", source="s", column="Qty"),
        Variable(id="lot", name="Lot", prompt=prompt),
        *extra,
    ]
    shown = [v.id for v in variables if v.id != "qty"]
    return LabelDocument(
        media=media,
        sources=[CsvSource(id="s", name="Bottles", path="bottles.csv")],
        variables=variables,
        elements=[
            TextElement(id="t", width=50, height=8, runs=[VariableRun(variable=v) for v in shown])
        ],
        print=PrintSettings(
            per_label_output=output, quantity_field=quantity, print_when_complete=True
        ),
    )


# ---------------------------------------------------------------- the model


def test_the_setting_is_stored():
    document = label()
    assert json.loads(to_json(document))["print"]["per_label_output"] == "together"
    assert from_json(to_json(document)) == document
    assert "per_label_output" not in to_json(label(output=None))
    with pytest.raises(ValueError):
        label(output="later")


def held_steps(count=3, **lot):
    document = label(**lot)
    snapshot = Snapshot(document, count, lambda r: {"bottle": Value(str(r)), "qty": Value("1")})
    job = planner.plan_snapshot(document, snapshot, Choices(records=list(range(count))))
    state = FormState.start(form(document))
    return LabelSteps(job, state, together=True), state


def hold(steps, state, text=None):
    if text is not None:
        state.set("lot", text)
    steps.hold(steps.prepare(), {"lot": Value(state.value("lot"))})


def test_labels_are_held_until_all_are_complete():
    steps, state = held_steps()
    with pytest.raises(StaleProof, match="not valid"):
        steps.hold(steps.prepare(), {})
    hold(steps, state, "A")
    assert (steps.current().index, state.value("lot"), steps.held) == (1, "", 1)
    assert not steps.last
    hold(steps, state, "B")
    assert steps.last and not steps.reviewing
    hold(steps, state, "C")
    assert steps.reviewing and steps.current() is None
    assert [held.values["lot"].text for _, held in steps.labels()] == ["A", "B", "C"]


def test_a_changed_label_must_be_completed_again_and_keeps_what_was_typed():
    steps, state = held_steps()
    for text in "ABC":
        hold(steps, state, text)
    steps.go(1)
    assert state.value("lot") == "B"
    steps.go(2)  # only looked at: it is still complete
    assert steps.held == 3
    steps.go(1)
    state.set("lot", "")
    steps.go(0)
    assert steps.held == 2 and not steps.last
    hold(steps, state)  # opens the incomplete label, not the review
    assert (steps.current().index, state.value("lot")) == (1, "")
    hold(steps, state, "B2")
    if not steps.reviewing:
        hold(steps, state)
    assert [held.values["lot"].text for _, held in steps.labels()] == ["A", "B2", "C"]


def test_an_accepted_remembered_value_does_not_change_later():
    steps, state = held_steps(remember=True)
    state.remembered["lot"] = "old"
    hold(steps, state)
    hold(steps, state, "new")
    steps.go(0)
    assert state.value("lot") == "old"
    assert state.remembered_note("lot") == "Last value entered. Check it."


def test_the_store_keeps_a_value_for_each_held_key(tmp_path):
    document = label(remember=True, remember_by="bottle")
    states = []
    for bottle, text in [("1", "A"), ("2", "B"), ("1", "C")]:
        state = FormState.start(form(document))
        state.update_remembered({"bottle": Value(bottle)})
        state.set("lot", text)
        states.append(state)
    store = Remembered(tmp_path / "values.json")
    store.save("doc", form(document), *states)
    assert store.load_keyed("doc", form(document)) == {"lot": {"2": "B", "1": "C"}}


# ---------------------------------------------------------------- the dialog


@pytest.fixture
def saved(tmp_path, printing):
    printing.states = type(printing)(printers=["Office", "Tape"]).states

    def save(document, rows=(("1", "1"), ("2", "1"), ("3", "1"))):
        (tmp_path / "bottles.csv").write_text(
            "Bottle,Qty\n" + "".join(f"{b},{q}\n" for b, q in rows)
        )
        path = tmp_path / "bottles.fpine"
        container.save(container.DocumentPackage(document), path)
        app.set_document(path)
        return path

    yield save
    app.set_document(None)


def widget(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


async def open_dialog(user):
    await user.open("/")
    user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
    await user.should_see(marker="print")
    widget(user, "print-records").value = True


async def enter_all(user, entries):
    """Complete all labels. None: accept the value that the input shows."""
    for index, text in enumerate(entries, 1):
        await user.should_see(f"Label {index} of {len(entries)}")
        if text is not None:
            widget(user, "live-1-input").value = text
        user.find(marker="print-send").click()
    await user.should_see(marker="held-1")


def texts(job):
    return [scene.find("t").text.text for scene in job["scenes"]]


def events(tmp_path):
    (path,) = tmp_path.glob("*.fpine-state")
    found = [json.loads(line) for line in path.read_text().splitlines()]
    return [e for e in found if e.get("type") in ("reserve", "result", "job")]


async def test_three_labels_print_as_one_job(saved, printing, tmp_path):
    saved(label())
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert widget(user, "print-send").text == "Next label"
        assert not widget(user, "print-send").enabled
        for index, text in enumerate("AB"):
            widget(user, "live-1-input").value = text
            user.find(marker="print-send").click()
            await user.should_see(f"Label {index + 2} of 3")
        assert widget(user, "print-send").text == "Review"
        assert not widget(user, "print-records").enabled
        assert not widget(user, "print-copies").enabled
        assert widget(user, "print-printer").enabled
        widget(user, "live-1-input").value = "C"
        user.find(marker="print-send").click()
        await user.should_see(marker="held-3")
        assert printing.jobs == [] and not list(tmp_path.glob("*.fpine-state"))
        assert "Lot: B" in widget(user, "held-2-values").text
        user.find(marker="held-2").click()  # change one label
        await user.should_see("Label 2 of 3")
        assert widget(user, "live-1-input").value == "B"
        widget(user, "live-1-input").value = "B2"
        user.find(marker="print-send").click()
        await user.should_see(marker="held-2")
        widget(user, "print-printer").value = "Tape"
        user.find(marker="print-send").click()
        await user.should_see("(job Tape-1)")
    (job,) = printing.jobs
    assert texts(job) == ["1A", "2B2", "3C"]
    found = events(tmp_path)
    assert sorted(e["type"] for e in found) == ["job", "reserve", "result"]
    assert all("series" not in e for e in found)
    (details,) = [e for e in found if e["type"] == "job"]
    assert [entry["values"]["lot"] for entry in details["labels"]] == ["A", "B2", "C"]


async def test_enter_goes_to_the_next_label_and_never_prints(saved, printing):
    saved(label(), [("1", "1"), ("2", "1")])
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        for text in "AB":
            widget(user, "live-1-input").value = text
            user.find(marker="live-1-input").trigger("keydown.enter", {})
        await user.should_see(marker="held-2")
        assert printing.jobs == []
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    assert texts(printing.jobs[0]) == ["1A", "2B"]


async def test_numbers_are_reserved_once_and_a_failed_job_keeps_the_labels(
    saved, printing, tmp_path
):
    saved(label(Variable(id="n", name="N", counter=Counter(start=7))))
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, ["A-", "B-", "C-"])
        printing.fail = "Paper jam"
        user.find(marker="print-send").click()
        await user.should_see("Paper jam")
        await user.should_see(marker="held-3")
        # 7 to 9 stay used. The dialog shows it after the history is written: this can be
        # later than the message, for example on Windows.
        for _ in range(100):
            if widget(user, "print-first-n").value == 10:
                break
            await asyncio.sleep(0.05)
        assert widget(user, "print-first-n").value == 10
        printing.fail = None
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    assert texts(printing.jobs[0]) == ["1A-10", "2B-11", "3C-12"]
    counters = [e["counters"] for e in events(tmp_path) if e["type"] == "reserve"]
    assert len(counters) == 2 and all(len(c) == 1 for c in counters)


async def test_the_labels_share_a_sheet_and_the_start_slot_can_change(saved, printing):
    sheet = Media(
        kind="sheet",
        width=60,
        height=20,
        page=PageSize(width=210, height=297),
        columns=3,
        rows=10,
    )
    saved(label(media=sheet))
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, "ABC")
        widget(user, "print-start").value = 5
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    (job,) = printing.jobs
    assert (job["labels"], len(job["pages"]), job["slots"].start) == (3, 1, 5)


async def test_cancel_and_start_over_ask_first(saved, printing, tmp_path):
    saved(label())
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "A"
        user.find(marker="print-send").click()
        await user.should_see("Label 2 of 3")
        user.find(marker="print-cancel").click()
        await user.should_see("Discard the held labels?")
        user.find(marker="keep-held").click()
        await user.should_not_see("Discard the held labels?")
        await user.should_see("Label 2 of 3")
        user.find(marker="start-over").click()
        await user.should_see("Start over?")
        user.find(marker="discard-held").click()
        await user.should_see("Label 1 of 3")
        assert widget(user, "live-1-input").value == ""
        assert widget(user, "print-records").enabled
        widget(user, "live-1-input").value = "A"
        user.find(marker="print-send").click()
        await user.should_see("Label 2 of 3")
        user.find(marker="print-cancel").click()
        await user.should_see("Discard the held labels?")
        user.find(marker="discard-held").click()
        await user.should_not_see("Discard the held labels?")
        assert widget(user, "print").parent_slot.parent.value is False  # the dialog is closed
    assert printing.jobs == [] and not list(tmp_path.glob("*.fpine-state"))


async def test_one_print_anyway_for_the_warnings_of_all_labels(saved, printing):
    saved(label(), [("1", "1"), ("", "1"), ("3", "1")])
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, "ABC")
        assert widget(user, "print-send").text == "Print anyway"
        assert widget(user, "held-1-title").text.endswith("OK")
        assert widget(user, "held-2-title").text.endswith("Warning")
        await user.should_see('Label 2: "Bottle" is empty in record 2.')
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    assert texts(printing.jobs[0]) == ["1A", "B", "3C"]


async def test_remembered_values_are_marked_in_the_review_and_kept(saved, printing):
    saved(label(remember=True, remember_by="bottle"))
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, "ABC")
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, [None, None, "new"])
        shown = [widget(user, f"held-{n}-values").text for n in (1, 2, 3)]
        assert shown == ["Lot: A (remembered)", "Lot: B (remembered)", "Lot: new"]


async def test_a_quantity_field_and_a_long_review(saved, printing):
    saved(label(quantity="qty"), [("1", "45"), ("2", "1")])
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await enter_all(user, [f"-{index}" for index in range(46)])
        await user.should_not_see(marker="held-11")
        assert widget(user, "print-send").enabled
        user.find(marker="print-send").click()
        await user.should_see("(job Office-1)")
    assert texts(printing.jobs[0]) == [f"1-{i}" for i in range(45)] + ["2-45"]


async def test_the_operator_gets_a_new_form_after_the_job(saved, printing):
    saved(label(), [("1", "1")])
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="live-1-input")
        for count in (1, 2):
            await enter_all(user, [f"-{count}"])
            user.find(marker="print-send").click()
            await user.should_see(f"(job Office-{count})")
            await user.should_see(marker="live-1-input")
            assert widget(user, "live-1-input").value == ""
    assert [texts(j) for j in printing.jobs] == [["1-1"], ["1-2"]]


async def test_the_data_panel_sets_the_output(saved):
    saved(label(output=None))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        widget(user, "data-view").value = "form"
        settings = lambda: app._current_session().document.print  # noqa: E731
        assert widget(user, "form-output").value == "each"
        widget(user, "form-output").value = "together"
        assert settings().per_label_output == "together"
        widget(user, "form-output").value = "each"
        assert settings().per_label_output is None
        widget(user, "prompt-frequency").value = False
        await user.should_not_see(marker="form-output")
