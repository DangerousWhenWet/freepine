"""Preflight: text that does not fit its box, for each record (#239, ADR-0045)."""

import pytest

from open_label.data.dataset import Value
from open_label.document.model import (
    Counter,
    CsvSource,
    LabelDocument,
    LiteralRun,
    Media,
    PrintSettings,
    TextElement,
    TextStyle,
    Variable,
    VariableRun,
)
from open_label.printing import check, planner
from open_label.printing.check import text_fit
from open_label.printing.planner import Check, Choices, Result
from open_label.printing.selection import Snapshot
from open_label.text.fonts import FontLibrary


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def label(wrap: bool = True, height: float = 5, **text) -> LabelDocument:
    """A 20 mm wide box with the part name in 10 pt, one line high by default."""
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[Variable(id="name", name="Name", source="s", column="Name")],
        elements=[
            TextElement(
                id="t",
                name="Description",
                width=20,
                height=height,
                wrap=wrap,
                style=TextStyle(size=10),
                runs=[VariableRun(variable="name")],
                **text,
            )
        ],
    )


def job(document, names, fonts):
    snapshot = Snapshot(document, len(names), lambda r: {"name": Value(names[r])})
    choices = Choices(records=list(range(len(names))))
    return planner.plan_snapshot(document, snapshot, choices, fonts)


SHORT = "Washer"
LONG = "Hex bolt M6 x 40 zinc plated, pack of 100"  # wraps to more lines than fit
WORD = "Supercalifragilisticexpialidocious"  # one word wider than 20 mm


def test_text_fit_finds_tall_and_wide_text(fonts):
    document = label()
    assert text_fit(document, {"name": Value(SHORT)}, fonts) == []
    (tall,) = text_fit(document, {"name": Value(LONG)}, fonts)
    assert (tall.tall, tall.wide, tall.unbreakable) == (True, False, False)
    (wide,) = text_fit(document, {"name": Value(WORD)}, fonts)
    assert (wide.wide, wide.unbreakable) == (True, True)


def test_text_without_wrapping_is_too_wide_not_a_word(fonts):
    (fit,) = text_fit(label(wrap=False), {"name": Value(LONG)}, fonts)
    assert (fit.wide, fit.unbreakable) == (True, False)


def test_records_whose_text_does_not_fit_print_with_a_warning(fonts):
    plans = job(label(), [SHORT, LONG, WORD], fonts).record_plans()
    assert [(p.check, p.result) for p in plans] == [
        (Check.OK, Result.PRINT),
        (Check.WARNING, Result.PRINT),
        (Check.WARNING, Result.PRINT),
    ]
    assert [(r.code, r.element, r.message) for r in plans[1].reasons] == [
        ("text-overflow", "t", '"Description" does not fit its box: it prints past the edge.')
    ]
    assert [(r.code, r.message) for r in plans[2].reasons] == [
        (
            "word-too-wide",
            'A word in "Description" is wider than its box: it prints past the edge.',
        )
    ]
    assert not any(r.skips for p in plans for r in p.reasons)


def test_the_dialog_problem_names_the_element_and_records(fonts):
    planned = job(label(), [SHORT, LONG, LONG, WORD], fonts)
    messages = [(p.message, p.element_id) for p in planned.problems(lambda r: {}, None, None, None)]
    assert (
        '"Description" does not fit its box in records 2 and 3. It prints past the edge.',
        "t",
    ) in messages
    assert (
        'A word in "Description" is wider than its box in record 4. It prints past the edge.',
        "t",
    ) in messages
    assert planned.totals().needs_approval


def test_without_fonts_text_is_not_checked(fonts):
    plans = job(label(), [LONG], None).record_plans()
    assert plans[0].check is Check.OK


def test_skipped_and_zero_records_are_not_measured(fonts):
    document = label()
    document.variables.append(Variable(id="qty", name="Qty", source="s", column="Qty"))
    document.print = PrintSettings(quantity_field="qty")
    rows = [(LONG, "0"), (LONG, "x"), (LONG, "1")]
    snapshot = Snapshot(
        document, 3, lambda r: {"name": Value(rows[r][0]), "qty": Value(rows[r][1])}
    )
    plans = planner.plan_snapshot(document, snapshot, Choices(records=[0, 1, 2]), fonts)
    assert [[r.code for r in p.reasons] for p in plans.record_plans()] == [
        [],
        ["quantity-not-whole"],
        ["text-overflow"],
    ]


def test_counter_numbers_of_each_record_are_measured(fonts):
    """A serial number grows with each record: the record that gets the long number warns."""
    document = LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[
            Variable(id="name", name="Name", source="s", column="Name"),
            Variable(id="n", name="Serial", counter=Counter(next=1, step=999_999)),
        ],
        elements=[
            TextElement(
                id="t",
                width=10,
                height=5,
                wrap=False,
                style=TextStyle(size=10),
                runs=[LiteralRun(text="No "), VariableRun(variable="n")],
            )
        ],
    )
    plans = job(document, ["a", "b"], fonts).record_plans()
    assert [p.check for p in plans] == [Check.OK, Check.WARNING]


def test_the_layout_is_cached_by_text(fonts, monkeypatch):
    calls = []
    original = check.text_layout

    def counting(*args):
        calls.append(args[1])
        return original(*args)

    monkeypatch.setattr(check, "text_layout", counting)
    job(label(), [LONG, SHORT, LONG, LONG], fonts).record_plans()
    assert len(calls) == 2
