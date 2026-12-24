"""The print form model (ADR-0041, ADR-0045, #251): order, checks, values, lookups and
per-label steps."""

import json
import subprocess
import sys

import pytest

from freepine.data.dataset import Value
from freepine.document.model import (
    Choice,
    CsvSource,
    Expression,
    LabelDocument,
    Media,
    PrintSettings,
    Prompt,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.printing import planner
from freepine.printing.form import (
    Form,
    FormState,
    LabelSteps,
    Remembered,
    StaleProof,
    check_value,
    form,
    needs_steps,
)
from freepine.printing.planner import Check, Choices
from freepine.printing.selection import Snapshot


def prompted(variable_id, name, **prompt) -> Variable:
    return Variable(id=variable_id, name=name, prompt=Prompt(**prompt))


def label(variables, order=(), quantity=None) -> LabelDocument:
    sources = [CsvSource(id="s", name="Parts", path="parts.csv")]
    variables = [
        Variable(id="pn", name="Part", source="s", column="PN"),
        Variable(id="qty", name="Qty", source="s", column="Qty"),
        *variables,
    ]
    runs = [VariableRun(variable=v.id) for v in variables]
    return LabelDocument(
        media=Media(kind="tape", width=50, height=12),
        sources=sources,
        variables=variables,
        elements=[TextElement(id="t", width=40, height=8, runs=runs)],
        print=PrintSettings(form=list(order), quantity_field=quantity),
    )


def test_the_form_has_sections_by_frequency_and_keeps_groups_together():
    document = label(
        [
            prompted("a", "A", input="text", group="Job"),
            prompted("w", "Weight", input="number", per_label=True),
            prompted("b", "B", input="text"),
            prompted("c", "C", input="text", group="Job", caption="See"),
            prompted("x", "X", input="text", per_label=True, group="Box"),
        ],
        order=["b", "a", "x", "c", "w"],
    )
    result = form(document)
    assert [f.id for f in result.job_fields] == ["b", "a", "c"]  # "Job" stays together
    assert [f.id for f in result.label_fields] == ["x", "w"]
    assert result.field("c").caption == "See"
    assert result.field("a").caption == "A"
    assert result.level("w") == "label"
    assert not result.empty()


def test_a_label_without_prompts_has_an_empty_form():
    assert form(label([])).empty()


@pytest.mark.parametrize(
    ("prompt", "text", "state", "message"),
    [
        ({"input": "text"}, "", "empty", "Enter a value."),
        ({"input": "text", "required": False}, " ", "valid", ""),
        ({"input": "text", "pattern": r"WO-\d{3}"}, "WO-12", "malformed", "expected form"),
        ({"input": "text", "pattern": r"WO-\d{3}"}, "WO-123", "valid", ""),
        ({"input": "text", "pattern": r"(a|aa)+$"}, "a" * 60 + "!", "malformed", "too long"),
        ({"input": "text", "max_length": 3}, "abcd", "malformed", "at most 3 characters"),
        ({"input": "text", "required": False, "max_length": 3}, "abcd", "malformed", "at most"),
        ({"input": "number"}, "1,5", "malformed", "Use a point for decimals."),
        ({"input": "number"}, "x", "malformed", "Enter a number."),
        ({"input": "number"}, "inf", "malformed", "Enter a number."),
        ({"input": "number", "decimals": 1}, "1.50", "valid", ""),
        ({"input": "number", "decimals": 1}, "1.25", "malformed", "at most 1 decimal places"),
        ({"input": "number", "decimals": 0}, "2.5", "malformed", "whole number"),
        ({"input": "number", "decimals": 0}, "300", "valid", ""),
        ({"input": "number", "min": "0", "max": "50"}, "50.1", "malformed", "from 0 to 50"),
        ({"input": "number", "min": "0"}, "-1", "malformed", "Enter 0 or more."),
        ({"input": "number", "max": "9"}, "10", "malformed", "Enter 9 or less."),
        ({"input": "date"}, "20.12.2026", "malformed", "like 2026-12-20"),
        ({"input": "date", "max": "2026-12-31"}, "2027-01-01", "malformed", "or less"),
        ({"input": "date"}, "2026-12-20", "valid", ""),
        ({"input": "choice", "choices": [{"value": "L1"}]}, "", "empty", "Choose a value."),
        ({"input": "choice", "choices": [{"value": "L1"}]}, "L2", "malformed", "Choose one"),
        ({"input": "checkbox"}, "false", "valid", ""),
        ({"input": "checkbox"}, "maybe", "malformed", "Check or clear"),
    ],
)
def test_input_checks(prompt, text, state, message):
    result = check_value(Prompt(**prompt), text)
    assert result.state == state
    assert message in result.message
    assert result.blocks is (state in ("empty", "malformed"))


def two_inputs() -> Form:
    return form(
        label(
            [
                prompted("wo", "Work order", input="text", default=Expression(text="'WO-1'")),
                prompted(
                    "line",
                    "Line",
                    input="choice",
                    choices=[Choice(value="L1"), Choice(value="L2")],
                    remember=True,
                ),
                prompted("ok", "Checked", input="checkbox", required=True),
                prompted("w", "Weight", input="number", per_label=True, decimals=1),
            ]
        )
    )


def test_typed_beats_remembered_beats_default():
    state = FormState.start(two_inputs(), remembered={"line": "L2", "wo": "WO-9"})
    assert state.value("wo") == "WO-1"  # "wo" is not a remember field
    assert state.value("line") == "L2"
    assert state.value("ok") == "false"  # an unchecked box has a value
    state.set_default("wo", "WO-2")
    assert state.value("wo") == "WO-2"
    state.set("wo", "WO-3")
    state.set_default("wo", "WO-4")
    assert state.value("wo") == "WO-3"


def test_complete_per_level_and_values():
    state = FormState.start(two_inputs())
    assert state.blocking("job") == ["line"]
    assert not state.complete("job")
    state.set("line", "L1")
    assert state.complete("job")
    assert not state.complete("label")
    state.set("w", "1.5")
    assert state.complete("label")
    assert state.values("job") == {"wo": Value("WO-1"), "line": Value("L1"), "ok": Value("false")}
    assert state.values("label") == {"w": Value("1.5")}


def test_a_lookup_answer_for_an_older_value_is_ignored():
    state = FormState.start(two_inputs())
    state.set("line", "L1")
    revision = state.start_lookup("wo")
    assert state.pending("wo") == revision
    assert not state.complete("job")  # Enter waits for the lookup
    state.set("wo", "WO-7")  # an edit cancels it
    assert state.pending("wo") is None
    assert not state.apply_lookup("wo", revision, matched=True)


def test_a_lookup_sets_no_match_or_fills_defaults():
    state = FormState.start(two_inputs())
    state.set("line", "L1")
    revision = state.start_lookup("wo")
    assert state.apply_lookup("wo", revision, matched=False)
    assert state.check("wo").state == "no-match"
    assert not state.check("wo").blocks  # missing data: Print anyway, not a block
    assert state.complete("job")
    revision = state.start_lookup("wo")
    assert state.apply_lookup("wo", revision, matched=True, defaults={"line": "L2"})
    assert state.check("wo").state == "valid"
    assert state.value("line") == "L1"  # typed before the lookup


def test_cancel_drops_a_pending_lookup():
    state = FormState.start(two_inputs())
    revision = state.start_lookup("wo")
    state.cancel_lookup("wo")
    assert not state.apply_lookup("wo", revision, matched=True)


def test_remembered_values_by_document(tmp_path):
    store = Remembered(tmp_path / "remembered.json")
    assert store.load("doc-1") == {}
    shape = two_inputs()
    state = FormState.start(shape)
    state.set("line", "L2")
    state.set("wo", "WO-5")
    store.save("doc-1", shape, state)
    assert store.load("doc-1") == {"line": "L2"}  # only remember fields
    assert store.load("doc-2") == {}
    assert FormState.start(shape, store.load("doc-1")).value("line") == "L2"
    (tmp_path / "remembered.json").write_text("not json")
    assert store.load("doc-1") == {}


def stepped_job(rows, quantity="qty", copies=1):
    document = label(
        [prompted("w", "Weight", input="number", per_label=True, min="0")], quantity=quantity
    )

    def values(record):
        pn, qty = rows[record]
        return {"pn": Value(pn), "qty": Value(qty)}

    snapshot = Snapshot(document, len(rows), values)
    choices = Choices(records=list(range(len(rows))), copies=copies)
    return planner.plan_snapshot(document, snapshot, choices), form(document)


def test_copies_of_a_record_are_one_step():
    job, shape = stepped_job([("A", "5"), ("B", "5")], quantity=None, copies=2)
    steps = LabelSteps(job, FormState.start(shape)).steps
    assert [(s.index, s.total, s.record, s.copy, s.position) for s in steps] == [
        (0, 2, 0, 1, 0),
        (1, 2, 1, 1, 1),
    ]
    assert {(s.quantity, s.copies) for s in steps} == {(1, 2)}


def test_per_label_steps_number_the_labels_and_copies():
    job, shape = stepped_job([("A", "2"), ("B", "0"), ("C", "1")])
    steps = LabelSteps(job, FormState.start(shape))
    assert needs_steps(shape, job)
    assert [(s.index, s.total, s.record, s.copy, s.position) for s in steps.steps] == [
        (0, 3, 0, 1, 0),
        (1, 3, 0, 2, 0),
        (2, 3, 2, 1, 1),
    ]
    assert [(s.quantity, s.copies) for s in steps.steps] == [(2, 1), (2, 1), (1, 1)]


def test_prepare_checks_without_advancing_and_send_takes_the_same_values():
    job, shape = stepped_job([("A", "2")])
    state = FormState.start(shape)
    steps = LabelSteps(job, state)
    proof = steps.prepare()
    assert proof.check is Check.PROBLEM  # no weight yet
    assert [r.code for r in proof.reasons] == ["input"]
    with pytest.raises(StaleProof, match="not valid"):
        steps.send(proof, lambda p: None)
    state.set("w", "4.5")
    with pytest.raises(StaleProof, match="changed"):
        steps.send(proof, lambda p: None)  # prepared before the edit
    proof = steps.prepare(lambda step, values: f"scene {step.index} {values['w']}")
    assert (proof.check, proof.scene, steps.current().index) == (Check.OK, "scene 0 4.5", 0)
    sent = []
    steps.send(proof, sent.append)
    assert [p.values for p in sent] == [{"w": "4.5"}]
    assert steps.current().index == 1
    assert state.value("w") == ""  # the next label asks again


def test_stop_ends_the_steps():
    job, shape = stepped_job([("A", "3")])
    steps = LabelSteps(job, FormState.start(shape))
    steps.stop()
    assert steps.current() is None
    with pytest.raises(StaleProof):
        steps.prepare()


def test_record_warnings_show_in_the_proof():
    job, shape = stepped_job([("", "1")])  # empty part number
    state = FormState.start(shape)
    state.set("w", "1")
    proof = LabelSteps(job, state).prepare()
    assert proof.check is Check.WARNING
    assert [r.code for r in proof.reasons] == ["missing-value"]


def test_a_job_without_per_label_inputs_needs_no_steps():
    document = label([prompted("wo", "WO", input="text")])
    snapshot = Snapshot(document, 1, lambda record: {"pn": Value("A"), "qty": Value("1")})
    job = planner.plan_snapshot(document, snapshot, Choices(records=[0]))
    assert not needs_steps(form(document), job)


def test_the_form_model_runs_without_nicegui():
    code = """
import sys

class NoNiceGUI:
    def find_spec(self, name, path=None, target=None):
        if name == "nicegui" or name.startswith("nicegui."):
            raise ImportError("NiceGUI is not available")

sys.meta_path.insert(0, NoNiceGUI())
from freepine.printing import form
assert "nicegui" not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr


def test_remembered_file_is_json(tmp_path):
    shape = two_inputs()
    state = FormState.start(shape)
    state.set("line", "L1")
    Remembered(tmp_path / "r.json").save("d", shape, state)
    assert json.loads((tmp_path / "r.json").read_text()) == {"d": {"line": "L1"}}


def test_job_inputs_replace_the_stand_ins_in_every_record():
    document = label([prompted("wo", "WO", input="text")])
    state = FormState.start(form(document))
    stand_in = {"pn": Value("A"), "qty": Value("1"), "wo": Value("WO-0", provisional=True)}
    empty = Snapshot(document, 2, lambda record: stand_in, inputs=state.values("job"))
    job = planner.plan_snapshot(document, empty, Choices(records=[0, 1]))
    assert [r.message for r in job.record_plans()[0].reasons] == ['"WO" is empty.']
    state.set("wo", "WO-7")
    filled = Snapshot(document, 2, lambda record: stand_in, inputs=state.values("job"))
    assert filled.values(1)["wo"] == Value("WO-7")
    assert planner.plan_snapshot(document, filled, Choices(records=[0, 1])).totals().labels == 2
