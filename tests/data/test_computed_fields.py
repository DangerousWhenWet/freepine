"""ADR-0040, #238: computed fields and conditional elements in the model, data and
rendering."""

from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from freepine.data.computed import Expressions, bound_text, refs_for
from freepine.data.dataset import DataSet, Value
from freepine.document.model import (
    BarcodeElement,
    Counter,
    CsvSource,
    Expression,
    GroupElement,
    LabelDocument,
    Lookup,
    Media,
    NumberFormat,
    PrintSettings,
    Prompt,
    ShapeElement,
    SqlParameter,
    SqlSource,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from freepine.document.serialize import from_json, to_json
from freepine.printing import planner
from freepine.printing.check import data_problems, text_fit, used_counters, used_variables
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot
from freepine.render.scene import build_scene
from freepine.text.fonts import default_library

PARTS = "PN,Market,Qty,Price\nPN-1,EU,3,2.50\npn-2,US,x,1\n,EU,4,10\n"
WEIGHTS = "PN,Weight\nPN-1,5 g\nPN-2,7 g\n"


def expression(text: str, **refs: str) -> Expression:
    return Expression(text=text, refs=refs)


def label(*computed: Variable, elements=(), **kwargs) -> LabelDocument:
    """parts.csv with part number, market, quantity and price, and computed fields."""
    variables = [
        Variable(id="pn", name="Part number", source="s", column="PN", provisional="PN-?"),
        Variable(id="market", name="Market", source="s", column="Market"),
        Variable(id="qty", name="Qty", source="s", column="Qty"),
        Variable(id="price", name="Price", source="s", column="Price"),
        *computed,
    ]
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=variables,
        elements=list(elements)
        or [TextElement(id="t", width=40, height=8, runs=[VariableRun(variable="pn")])],
        **kwargs,
    )


def computed(field_id: str, name: str, text: str, **refs: str) -> Variable:
    return Variable(id=field_id, name=name, expression=expression(text, **refs))


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "parts.csv").write_text(PARTS, encoding="utf-8")
    (tmp_path / "weights.csv").write_text(WEIGHTS, encoding="utf-8")
    return tmp_path


def data_for(document, folder) -> DataSet:
    data = DataSet(document, folder)
    data.refresh()
    return data


# ---------------------------------------------------------------- the model


def test_a_computed_field_has_only_its_expression():
    with pytest.raises(ValidationError, match="a computed field has no source"):
        Variable(name="x", source="s", column="PN", expression=expression("1"))
    with pytest.raises(ValidationError, match="a computed field has no source"):
        Variable(name="x", counter=Counter(), expression=expression("1"))
    with pytest.raises(ValidationError, match="a computed field has no source"):
        Variable(name="x", prompt=Prompt(input="text"), expression=expression("1"))


def test_references_must_name_fields_and_cannot_form_a_cycle():
    with pytest.raises(ValidationError, match="uses 'gone', which refers to unknown field"):
        label(computed("c", "Code", "gone", gone="nope"))
    with pytest.raises(ValidationError, match="the condition of element 't' uses 'x'"):
        label(
            elements=[TextElement(id="t", width=9, height=9, visible_when=expression("x", x="no"))]
        )
    with pytest.raises(ValidationError, match="the computed field 'A' uses itself"):
        label(computed("a", "A", "b", b="b"), computed("b", "B", "a", a="a"))
    with pytest.raises(ValidationError, match="uses itself"):
        label(computed("a", "A", "a + 1", a="a"))


def test_the_driving_query_cannot_take_a_computed_field_of_the_records():
    def document(text, **refs):
        return LabelDocument(
            media=Media(kind="tape", width=50, height=18),
            sources=[
                SqlSource(
                    id="q",
                    name="Orders",
                    driver="sqlite",
                    path="orders.db",
                    query="SELECT * FROM o WHERE wo = :wo",
                    parameters=[SqlParameter(name="wo", field="c")],
                )
            ],
            variables=[
                Variable(id="n", name="Number", counter=Counter()),
                Variable(id="w", name="Work order", prompt=Prompt(input="text")),
                Variable(id="col", name="Col", source="q", column="x"),
                computed("c", "Code", text, **refs),
            ],
        )

    assert document("upper(w)", w="w").driving_inputs() == []  # not a prompt itself
    with pytest.raises(ValidationError, match="it changes with the records"):
        document("text(n)", n="n")
    with pytest.raises(ValidationError, match="it changes with the records"):
        document("col", col="col")


def test_a_lookup_can_use_a_computed_key():
    document = label(computed("key", "Key", "upper(part_number)", part_number="pn"))
    weights = CsvSource(
        id="w", name="Weights", path="weights.csv", lookup=Lookup(key_column="PN", key_field="key")
    )
    document = document.model_copy(update={"sources": [*document.sources, weights]})
    document.variables.append(Variable(id="weight", name="Weight", source="w", column="Weight"))
    document = LabelDocument.model_validate(document.model_dump())
    assert [s.id for s in document.lookup_order()] == ["w"]
    own = computed("key2", "Key 2", "weight", weight="weight")
    data = document.model_dump()
    data["variables"].append(own.model_dump())
    data["sources"][1]["lookup"]["key_field"] = "key2"
    with pytest.raises(ValidationError, match="cannot use its own field"):
        LabelDocument.model_validate(data)


def test_ids_decide_over_stale_names():
    document = label(computed("c", "Code", "market + '-' + qty", market="qty", qty="market"))
    names = document.expression_names()
    assert names["c"] == "code" and names["pn"] == "part_number"
    # the file says market is the field qty: the names are swapped, all at once
    assert bound_text(document.variables[-1].expression, names) == "qty + '-' + market"
    assert refs_for("part_number + x", names) == {"part_number": "pn"}


def test_expressions_survive_a_save():
    document = label(
        computed("c", "Code", "f'{part_number}/{qty}'", part_number="pn", qty="qty"),
        elements=[
            TextElement(
                id="t",
                width=9,
                height=9,
                runs=[VariableRun(variable="c")],
                visible_when=expression("market == 'EU'", market="market"),
            )
        ],
    )
    again = from_json(to_json(document))
    assert again == document
    assert again.find("t").visible_when.refs == {"market": "market"}


# ---------------------------------------------------------------- values


def test_computed_values_for_each_record(folder):
    document = label(
        computed(
            "code", "Code", "f'{part_number | upper}-{market}'", part_number="pn", market="market"
        ),
        computed("total", "Total", "qty * price", qty="qty", price="price"),
        computed("big", "Big", "'yes' if total > 9 else 'no'", total="total"),
    )
    data = data_for(document, folder)
    first, second, third = (data.values(r) for r in range(3))
    assert first["code"].text == "PN-1-EU" and first["total"].text == "7.5"
    assert first["total"].typed == Decimal("7.5")  # other fields get the number, not the text
    assert first["big"].text == "no" and third["big"].text == "yes"
    assert second["total"].failed and second["total"].text == ""
    assert second["total"].problem == '"x" is not a number.'
    assert second["big"].text == "no"  # an empty input, not an error


def test_counters_are_numbers_and_print_dates_are_dates(folder):
    document = label(
        Variable(id="n", name="Serial", counter=Counter(start=7, digits=4)),
        Variable(id="d", name="Printed", clock="date"),
        computed("next", "Next", "serial + 1", serial="n"),
        computed("due", "Due", "add_days(printed, 30) | format_date('%d.%m.%Y')", printed="d"),
        computed(
            "lot", "Lot", "format_date(printed, '%y%j') + pad(serial, 5)", printed="d", serial="n"
        ),
    )
    values = data_for(document, folder).values(1, now=datetime(2026, 12, 20, 15, 30))
    assert values["n"].text == "0008" and values["next"].text == "9"
    assert values["due"].text == "19.01.2027"
    assert values["lot"].text == "2635400008"


def test_formats_apply_after_the_expression_and_expressions_see_raw_values(folder):
    document = label(computed("total", "Total", "qty * price", qty="qty", price="price"))
    document.variables[3].format = NumberFormat(decimals=2, thousands=".")  # 2,50
    document.variables[-1].format = NumberFormat(decimals=2)
    values = data_for(document, folder).values(0)
    assert values["price"].text == "2,50" and values["price"].typed == "2.50"
    assert values["total"].text == "7.50"


def test_a_renamed_field_keeps_working(folder):
    document = label(computed("c", "Code", "upper(part_number)", part_number="pn"))
    document.variables[0].name = "Article"  # the expression still says part_number
    assert data_for(document, folder).values(0)["c"].text == "PN-1"


def test_a_lookup_keyed_by_a_computed_field(folder):
    document = label(computed("key", "Key", "upper(part_number)", part_number="pn"))
    data = document.model_dump()
    data["sources"].append(
        {"type": "csv", "id": "w", "name": "Weights", "path": "weights.csv",
         "lookup": {"key_column": "PN", "key_field": "key"}}
    )  # fmt: skip
    data["variables"].append({"id": "weight", "name": "Weight", "source": "w", "column": "Weight"})
    data["variables"].append(
        computed("label", "Label", "f'{key}: {weight}'", key="key", weight="weight").model_dump()
    )
    document = LabelDocument.model_validate(data)
    values = [data_for(document, folder).values(r) for r in range(2)]
    assert [v["weight"].text for v in values] == ["5 g", "7 g"]  # pn-2 found as PN-2
    assert values[1]["label"].text == "PN-2: 7 g"


def test_a_broken_expression_empties_the_field(folder):
    document = label(computed("c", "Code", "upper(part_number", part_number="pn"))
    value = data_for(document, folder).values(0)["c"]
    assert value.failed and value.problem.startswith("The expression has an error: Syntax error")
    assert [p.field.id for p in Expressions(document).problems()] == ["c"]


def test_python_forms_in_fields_and_conditions(folder):
    """ADR-0050: also with counters, after a rename and after a save."""
    document = label(
        Variable(id="n", name="Serial", counter=Counter(start=7)),
        computed("c", "Code", "part_number.split('-')[1].zfill(3)", part_number="pn"),
        computed("sn", "SN", "serial.zfill(4) + f'{serial:X}'", serial="n"),
        computed("e", "Tail", "part_number.split('-')[2]", part_number="pn"),
        elements=[
            TextElement(id="t", width=40, height=8, runs=[VariableRun(variable="c")]),
            ShapeElement(
                shape="rectangle",
                id="box",
                width=5,
                height=5,
                visible_when=expression(
                    "part_number[0].upper() == part_number[0]", part_number="pn"
                ),
            ),
        ],
    )
    document.variables[0].name = "Upper"  # a field can have the name of a method
    document = from_json(to_json(document))
    data = data_for(document, folder)
    first, second, third = (data.values(r) for r in range(3))
    assert (first["c"].text, first["sn"].text) == ("001", "00077")
    assert first["e"].failed and "no part [2] in 2" in first["e"].problem
    assert third["c"].failed  # an empty part number has one part
    fonts = default_library()
    assert build_scene(document, first, fonts).find("box") is not None
    assert build_scene(document, second, fonts).find("box") is None
    assert Expressions(document).hidden(third)["box"] == '"" has no character [0].'


# ---------------------------------------------------------------- conditions and scenes


def conditional() -> LabelDocument:
    eu = expression("market == 'EU'", market="market")
    return label(
        elements=[
            TextElement(id="t", width=40, height=8, runs=[VariableRun(variable="pn")]),
            ShapeElement(shape="rectangle", id="ce", width=5, height=5, visible_when=eu),
            GroupElement(
                id="g",
                visible_when=expression("number(qty) > 3", qty="qty"),
                children=[ShapeElement(shape="rectangle", id="inner", width=5, height=5)],
            ),
        ]
    )


def test_hidden_elements_are_left_out_of_the_scene(folder):
    document = conditional()
    data = data_for(document, folder)
    fonts = default_library()

    def ids(record):
        return {n.id for n in build_scene(document, data.values(record), fonts).walk()}

    assert ids(0) == {"t", "ce"}  # EU, qty 3
    assert ids(1) == {"t"}  # US, and "x" is not a number
    assert ids(2) == {"t", "ce", "g", "inner"}
    hidden = Expressions(document).hidden(data.values(1))
    assert hidden == {"ce": "", "g": '"x" is not a number.', "inner": ""}


def test_scenes_recalculate_with_the_job_counters(folder):
    document = label(
        Variable(id="n", name="Serial", counter=Counter(digits=3)),
        computed("sn", "SN", "f'S{serial:04}'", serial="n"),
        elements=[TextElement(id="t", width=40, height=8, runs=[VariableRun(variable="sn")])],
    )
    data = data_for(document, folder)
    overrides = {"n": Value("042", typed=Decimal(42))}
    scene = build_scene(document, {**data.values(0), **overrides}, default_library())
    assert scene.find("t").text.text == "S0042"
    assert [v.id for v in used_counters(document)] == ["n"]  # used through "SN"


# ---------------------------------------------------------------- printing


def job(document, values, records=None):
    snapshot = Snapshot(document, len(values), lambda r: values[r])
    chosen = list(range(len(values))) if records is None else records
    return planner.plan_snapshot(document, snapshot, Choices(records=chosen))


def test_a_broken_expression_blocks_printing():
    document = conditional()
    document.find("ce").visible_when = expression("market ==", market="market")
    planned = job(document, [{"pn": Value("A"), "market": Value("EU"), "qty": Value("1")}])
    assert planned.blocked().startswith("The condition of Rectangle has an error: Syntax error")
    assert planner.expression_problems(conditional()) == []


def test_errors_for_one_record_need_print_anyway(folder):
    document = label(
        computed("total", "Total", "qty * price", qty="qty", price="price"),
        elements=[
            TextElement(id="t", width=40, height=8, runs=[VariableRun(variable="total")]),
            ShapeElement(
                shape="rectangle",
                id="s1",
                width=4,
                height=4,
                visible_when=expression("number(qty) > 1", qty="qty"),
            ),
        ],
    )
    data = data_for(document, folder)
    planned = job(document, [data.values(r) for r in range(3)])
    reasons = {p.record: [r.code for r in p.reasons] for p in planned.record_plans()}
    assert reasons[0] == []
    assert reasons[1] == ["expression-failed", "condition-failed"]
    messages = [r.message for r in planned.record_plans()[1].reasons]
    assert messages == [
        '"Total" is empty: "x" is not a number.',
        'Rectangle is left out: "x" is not a number.',
    ]
    assert planned.totals().needs_approval
    problems = [p.message for p in data_problems(document, data.values, [0, 1, 2])]
    assert '"Total" is empty in record 2: "x" is not a number.' in problems
    assert 'Rectangle is left out in record 2: "x" is not a number.' in problems


def test_hidden_elements_do_not_report_missing_data_or_failed_barcodes(folder):
    document = label(
        elements=[
            TextElement(
                id="t",
                width=40,
                height=8,
                runs=[VariableRun(variable="pn")],
                visible_when=expression("not blank(part_number)", part_number="pn"),
            ),
            BarcodeElement(
                id="b",
                y=8,
                symbology="ean13",
                data=[VariablePart(variable="pn")],
                visible_when=expression("False"),
            ),
        ]
    )
    data = data_for(document, folder)
    planned = job(document, [data.values(r) for r in range(3)])
    assert planned.failures == []  # the EAN-13 of "PN-1" would fail, but it is hidden
    assert [list(p.reasons) for p in planned.record_plans()] == [[], [], []]  # row 3: no PN
    assert data_problems(document, data.values, [2]) == []
    assert used_variables(document) == ["pn"]
    assert used_variables(document, {"t": "", "b": ""}) == []  # nor their conditions


def test_text_fit_skips_hidden_text(folder):
    long = TextElement(
        id="t",
        width=3,
        height=3,
        runs=[VariableRun(variable="pn")],
        visible_when=expression("market == 'US'", market="market"),
    )
    document = label(elements=[long])
    data = data_for(document, folder)
    assert text_fit(document, data.values(0), default_library()) == []
    assert [f.element.id for f in text_fit(document, data.values(1), default_library())] == ["t"]


def test_the_quantity_cannot_depend_on_a_per_label_prompt():
    with pytest.raises(ValidationError, match="the quantity field cannot be asked for each label"):
        label(
            Variable(id="p", name="P", prompt=Prompt(input="number", per_label=True)),
            computed("q", "Q", "p * 2", p="p"),
            print=PrintSettings(quantity_field="q"),
        )
