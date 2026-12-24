"""#113: a record where a required field is empty is skipped, and never silently."""

import json

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data.dataset import Value
from freepine.document import container
from freepine.document.model import (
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
from freepine.document.serialize import from_json, to_json
from freepine.editing.commands import EditError, SetVariable
from freepine.printing import planner
from freepine.printing.planner import Check, Choices, Result
from freepine.printing.selection import Snapshot

ROWS = [("P-1", "A1"), ("P-2", ""), ("", "C3"), ("P-4", "  ")]


def label(*more, required=("bin",), **settings) -> LabelDocument:
    """Only the part is on the label."""
    return LabelDocument(
        media=Media(kind="tape", width=60, height=12),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[
            Variable(id=i, name=i.title(), source="s", column=i.title(), required=i in required)
            for i in ("part", "bin")
        ]
        + list(more),
        elements=[TextElement(id="t", width=50, height=8, runs=[VariableRun(variable="part")])],
        print=PrintSettings(**settings) if settings else None,
    )


def job(document, rows=ROWS):
    def values(record):
        return {k: Value(v) for k, v in zip(("part", "bin"), rows[record], strict=True)}

    snapshot = Snapshot(document, len(rows), values)
    return planner.plan_snapshot(document, snapshot, Choices(records=list(range(len(rows)))))


def test_the_setting_is_stored_only_when_it_is_on():
    document = label()
    stored = json.loads(to_json(document))["variables"]
    assert [v.get("required") for v in stored] == [None, True]
    assert from_json(to_json(document)) == document


def test_records_with_an_empty_value_are_skipped():
    planned = job(label())
    assert [p.result for p in planned.record_plans()] == [
        Result.PRINT,
        Result.SKIP,
        Result.PRINT,  # an empty field that is not required is a warning
        Result.SKIP,
    ]
    assert planned.record_plans()[2].check is Check.WARNING
    assert planned.skipped == [1, 3]
    totals = planned.totals()
    assert (totals.printing, totals.skipped, totals.needs_approval) == (2, 2, True)
    assert [p.message for p in planned._required_problems()] == [
        'The required field "Bin" is empty in records 2 and 4, so they are skipped.'
    ]


def test_the_reason_is_in_the_record_table():
    (reason,) = job(label()).record_plans()[1].reasons
    assert (reason.code, reason.field) == ("required", "bin")
    assert reason.message == 'The required field "Bin" is empty.'


def test_a_quantity_of_zero_is_not_a_problem():
    document = label(quantity_field="part")
    plans = job(document, [("0", ""), ("2", "")]).record_plans()
    assert [p.result for p in plans] == [Result.ZERO, Result.SKIP]


def test_nothing_prints_when_every_record_is_skipped():
    assert "every record is skipped" in job(label(), [("P-1", "")]).totals().blocked


def test_a_stand_in_value_does_not_count():
    values = {"bin": Value("A1", provisional=True, problem="parts.csv was not found.")}
    (reason,) = planner._required_reasons([label().variables[1]], values)
    assert reason.message.endswith("is empty: parts.csv was not found.")


def test_which_fields_can_be_required():
    computed = Variable(
        id="c", name="C", expression=Expression(text="bin", refs={"bin": "bin"}), required=True
    )
    assert label(computed).variables[-1].required
    with pytest.raises(ValueError, match="only a column or a computed field"):
        Variable(name="Fixed", required=True)
    with pytest.raises(ValueError, match="only a column or a computed field"):
        Variable(name="Lot", prompt=Prompt(input="text"), required=True)
    asked = Variable(id="lot", name="Lot", prompt=Prompt(input="text", per_label=True))
    uses = Variable(id="c", name="C", expression=Expression(text="lot", refs={"lot": "lot"}))
    document = label(asked, uses)
    with pytest.raises(EditError, match="asked for each label"):
        SetVariable.build(document, "c", "Change required", required=True).apply(document)


async def test_the_setting_and_the_print_dialog(tmp_path, printing):
    (tmp_path / "parts.csv").write_text("Part,Bin\nP-1,A1\nP-2,\nP-3,C3\n")
    path = tmp_path / "x.fpine"
    container.save(container.DocumentPackage(label(required=())), path)
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            await user.should_see(marker="field-1-required")
            user.find(marker="field-1-required").click()
            await user.should_see(marker="field-1-required")
            assert app._current_session().document.variables[1].required
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            (records,) = user.find(marker="print-records").elements
            records.value = True
            await user.should_see('"Bin" is empty in record 2, so it is skipped.')
            (send,) = user.find(marker="print-send").elements
            assert send.text == "Print anyway"
    finally:
        app.set_document(None)
