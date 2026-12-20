"""Print settings and prompted fields in the model (ADR-0039, ADR-0041, #294)."""

import json

import pytest
from pydantic import ValidationError

from open_label.document import from_json, to_json
from open_label.document.model import (
    Choice,
    Condition,
    Counter,
    CsvSource,
    Expression,
    LabelDocument,
    Media,
    PrintSettings,
    Prompt,
    Variable,
)
from open_label.editing.commands import (
    EditError,
    History,
    RemoveVariables,
    SetPrint,
    SetVariable,
)


def doc(**kwargs) -> LabelDocument:
    return LabelDocument(media=Media(width=50, height=25), **kwargs)


def production() -> LabelDocument:
    """A label with a source, a quantity column, and job and per-label prompts."""
    return doc(
        sources=[CsvSource(id="s1", name="Parts", path="parts.csv")],
        variables=[
            Variable(id="f-pn", name="Part", source="s1", column="PN"),
            Variable(id="f-qty", name="Qty", source="s1", column="Qty"),
            Variable(id="f-status", name="Status", source="s1", column="Status"),
            Variable(
                id="f-wo",
                name="Work order",
                prompt=Prompt(input="text", pattern=r"WO-\d{5}", group="Job"),
            ),
            Variable(
                id="f-weight",
                name="Weight",
                prompt=Prompt(input="number", min="0", max="50", decimals=2, per_label=True),
            ),
            Variable(
                id="f-line",
                name="Line",
                prompt=Prompt(
                    input="choice",
                    choices=[Choice(value="L1", caption="Line 1"), Choice(value="L2")],
                    remember=True,
                    default=Expression(text="'L1'"),
                ),
            ),
        ],
        print=PrintSettings(
            quantity_field="f-qty",
            filter=[Condition(field="f-status", op="equals", value="Open")],
            form=["f-line", "f-wo", "f-weight"],
            print_when_complete=True,
        ),
    )


def test_print_settings_and_prompts_round_trip():
    document = production()
    text = to_json(document)
    assert from_json(text) == document
    data = json.loads(text)
    assert data["print"] == {
        "quantity_field": "f-qty",
        "filter": [{"field": "f-status", "op": "equals", "value": "Open"}],
        "form": ["f-line", "f-wo", "f-weight"],
        "print_when_complete": True,
    }
    weight = next(v for v in data["variables"] if v["id"] == "f-weight")
    assert weight["prompt"]["per_label"] is True
    assert "pattern" not in weight["prompt"]  # keys of other input types stay out


def test_a_label_without_print_settings_writes_no_print_object():
    text = to_json(doc(variables=[Variable(id="v", name="A")]))
    assert "print" not in json.loads(text)
    assert "prompt" not in json.loads(text)["variables"][0]


def test_defaults_of_type_keys():
    prompt = Prompt(input="text")
    assert prompt.length_limit == 200
    assert prompt.required is True
    box = Prompt(input="checkbox")
    assert (box.checked_value, box.unchecked_value) == ("true", "false")


def test_prompted_fields_follow_the_form_order_then_field_order():
    document = production()
    document.variables.append(Variable(id="f-extra", name="Extra", prompt=Prompt(input="date")))
    assert [v.id for v in document.prompted()] == ["f-line", "f-wo", "f-weight", "f-extra"]
    document.print = None
    assert [v.id for v in document.prompted()] == ["f-wo", "f-weight", "f-line", "f-extra"]


@pytest.mark.parametrize(
    ("prompt", "message"),
    [
        ({"input": "text", "min": "1"}, "a text input has no min"),
        ({"input": "number", "pattern": "x"}, "a number input has no pattern"),
        ({"input": "date", "decimals": 2}, "a date input has no decimals"),
        ({"input": "choice", "max_length": 5, "choices": [{"value": "a"}]}, "no max_length"),
        ({"input": "text", "on_value": "yes"}, "a text input has no on_value"),
        ({"input": "text", "choices": [{"value": "a"}]}, "a text input has no choices"),
        ({"input": "choice"}, "at least one choice"),
        ({"input": "choice", "choices": [{"value": "a"}, {"value": "a"}]}, "must differ"),
        ({"input": "number", "min": "ten"}, "'ten' is not a number"),
        ({"input": "number", "min": "NaN"}, "is not a number"),
        ({"input": "date", "max": "20.12.2026"}, "is not a date"),
        ({"input": "number", "min": "5", "max": "1"}, "min is larger than max"),
        ({"input": "date", "min": "2027-01-01", "max": "2026-12-31"}, "min is larger"),
        ({"input": "text", "pattern": "("}, "not a regular expression"),
        ({"input": "text", "max_length": 1001}, "less than or equal to 1000"),
        ({"input": "checkbox", "on_value": "x", "off_value": "x"}, "must differ"),
        ({"input": "slider"}, "input"),
    ],
)
def test_prompt_keys_must_fit_the_input(prompt, message):
    with pytest.raises(ValidationError, match=message):
        Prompt.model_validate(prompt)


def test_limits_of_the_right_type_are_accepted():
    assert Prompt(input="number", min="-1.5", max="1e3", decimals=1).max == "1e3"
    assert Prompt(input="date", min="2026-01-01", max="2026-12-31").min == "2026-01-01"


def test_a_prompted_field_has_no_other_source():
    with pytest.raises(ValidationError, match="prompted field has no source"):
        Variable(name="A", source="s", column="c", prompt=Prompt(input="text"))
    with pytest.raises(ValidationError, match="prompted field has no source"):
        Variable(name="A", counter=Counter(), prompt=Prompt(input="text"))
    with pytest.raises(ValidationError, match="prompted field has no source"):
        Variable(name="A", clock="date", prompt=Prompt(input="text"))


def test_a_condition_without_a_value_test_has_no_value():
    assert Condition(field="f", op="empty").value == ""
    with pytest.raises(ValidationError, match="has no value"):
        Condition(field="f", op="not_empty", value="x")
    with pytest.raises(ValidationError):
        Condition(field="f", op="matches", value="x")


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"quantity_field": "nope"}, "quantity refers to unknown field 'nope'"),
        ({"filter": [{"field": "nope", "op": "empty"}]}, "filter refers to unknown field"),
        ({"form": ["nope"]}, "form refers to unknown field"),
        ({"form": ["f-wo", "f-wo"]}, "lists a field twice"),
        ({"quantity_field": "f-weight"}, "quantity field cannot be asked for each label"),
        ({"filter": [{"field": "f-weight", "op": "empty"}]}, "asked for each label"),
    ],
)
def test_print_settings_must_refer_to_fields_that_fit(settings, message):
    data = json.loads(to_json(production()))
    data["print"] = settings
    with pytest.raises(ValidationError, match=message):
        LabelDocument.model_validate(data)


def test_a_form_entry_that_is_not_prompted_keeps_its_place():
    document = production()
    document.print.form.insert(0, "f-pn")
    document.check()
    assert [v.id for v in document.prompted()] == ["f-line", "f-wo", "f-weight"]


def test_removing_fields_removes_them_from_the_print_settings_and_undo_restores_them():
    document = production()
    history = History(document)
    history.execute(RemoveVariables(["f-qty", "f-status", "f-wo"]))
    assert document.print == PrintSettings(form=["f-line", "f-weight"], print_when_complete=True)
    to_json(document)  # still valid
    history.undo()
    assert document.print == production().print


def test_removing_the_last_print_setting_leaves_no_print_object():
    document = doc(
        sources=[CsvSource(id="s1", name="Parts", path="parts.csv")],
        variables=[Variable(id="f-qty", name="Qty", source="s1", column="Qty")],
        print=PrintSettings(quantity_field="f-qty"),
    )
    History(document).execute(RemoveVariables(["f-qty"]))
    assert document.print is None


def test_set_print_replaces_the_settings_and_undo_restores_them():
    document = production()
    history = History(document)
    history.execute(SetPrint.build(document, PrintSettings(quantity_field="f-qty")))
    assert document.print == PrintSettings(quantity_field="f-qty")
    history.execute(SetPrint.build(document, PrintSettings()))
    assert document.print is None
    history.undo()
    history.undo()
    assert document.print == production().print


def test_set_print_refuses_settings_that_do_not_fit():
    document = production()
    with pytest.raises(EditError, match=r"The quantity refers to unknown field 'nope'\."):
        SetPrint.build(document, PrintSettings(quantity_field="nope"))
    assert document.print == production().print


def test_set_variable_refuses_a_change_that_breaks_the_print_settings():
    document = production()
    per_label = document.variables[3].prompt.model_copy(update={"per_label": True})
    SetVariable.build(document, "f-wo", prompt=per_label)  # the work order is not the quantity
    with pytest.raises(EditError, match="cannot test 'Status': it is asked for each label"):
        SetVariable.build(
            document,
            "f-status",
            source=None,
            column=None,
            prompt=Prompt(input="text", per_label=True),
        )


def test_a_field_can_lose_and_regain_its_prompt():
    document = production()
    history = History(document)
    history.execute(SetVariable.build(document, "f-wo", prompt=None))
    assert [v.id for v in document.prompted()] == ["f-line", "f-weight"]
    to_json(document)
    history.undo()
    assert [v.id for v in document.prompted()] == ["f-line", "f-wo", "f-weight"]
