"""Quantity per record, record outcomes and totals (ADR-0039, ADR-0045, #251)."""

from threading import Event

import pytest

from open_label.data.dataset import Value
from open_label.document.model import (
    BarcodeElement,
    Counter,
    CsvSource,
    LabelDocument,
    Media,
    NumberFormat,
    PageSize,
    PrintSettings,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from open_label.printing import planner
from open_label.printing.planner import (
    Cancelled,
    Check,
    Choices,
    Result,
    read_quantity,
)
from open_label.printing.selection import Snapshot


def label(quantity: bool = True, media: Media | None = None, **kwargs) -> LabelDocument:
    """Part number text, an EAN-13 of the code, and a quantity column."""
    return LabelDocument(
        media=media or Media(kind="tape", width=50, height=18),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[
            Variable(id="pn", name="Part", source="s", column="PN"),
            Variable(id="code", name="Code", source="s", column="Code"),
            Variable(id="qty", name="Qty", source="s", column="Qty", **kwargs),
        ],
        elements=[
            TextElement(id="t", width=30, height=6, runs=[VariableRun(variable="pn")]),
            BarcodeElement(id="b", y=6, symbology="ean13", data=[VariablePart(variable="code")]),
        ],
        print=PrintSettings(quantity_field="qty") if quantity else None,
    )


GOOD = "400638133393"


def job(rows, document=None, records=None, **choices):
    document = document or label()

    def values(record):
        pn, code, qty = rows[record]
        return {"pn": Value(pn), "code": Value(code), "qty": Value(qty)}

    snapshot = Snapshot(document, len(rows), values)
    chosen = list(range(len(rows))) if records is None else records
    return planner.plan_snapshot(document, snapshot, Choices(records=chosen, **choices))


def quantity(text, **kwargs):
    variable = Variable(id="qty", name="Qty", **kwargs)
    return read_quantity(Value(text), variable)


@pytest.mark.parametrize(
    ("text", "count"),
    [("3", 3), (" 0 ", 0), ("+2", 2), ("10000", 10_000), ("12.00", 12), ("4.0", 4)],
)
def test_whole_numbers_are_quantities(text, count):
    assert quantity(text) == (count, None)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "quantity-blank"),
        ("  ", "quantity-blank"),
        ("2.5", "quantity-not-whole"),
        ("two", "quantity-not-whole"),
        ("NaN", "quantity-not-whole"),
        ("10001", "quantity-range"),
        ("-1", "quantity-range"),
    ],
)
def test_other_values_are_problems(text, code):
    count, reason = quantity(text)
    assert (count, reason.code, reason.field) == (0, code, "qty")
    assert reason.skips


def test_the_number_format_is_undone():
    assert quantity("1,000", format=NumberFormat(thousands=",")) == (1000, None)
    assert quantity("1.000", format=NumberFormat(thousands=".")) == (1000, None)
    assert quantity("2.000,00", format=NumberFormat(decimals=2, thousands="."))[0] == 2000


def test_a_provisional_quantity_is_not_used():
    variable = Variable(id="qty", name="Qty", source="s", column="Qty", provisional="5")
    count, reason = read_quantity(Value("5", provisional=True, problem="No file."), variable)
    assert (count, reason.code, reason.message) == (
        0,
        "quantity-unavailable",
        'The quantity "Qty" has no value: No file.',
    )


def test_each_record_prints_its_quantity_with_shared_counter_positions():
    rows = [("A", GOOD, "2"), ("B", GOOD, "0"), ("C", GOOD, "3")]
    planned = job(rows)
    assert planned.plan() == [(0, 0), (0, 0), (2, 1), (2, 1), (2, 1)]
    assert planned.label_records() == [0, 0, 2, 2, 2]
    assert planned.printed_records() == [0, 2]


def test_check_and_result_are_separate():
    rows = [
        ("A", GOOD, "2"),  # prints
        ("B", GOOD, "0"),  # zero
        ("C", GOOD, "x"),  # bad quantity: skipped
        ("D", "12", "1"),  # barcode: skipped
        ("", GOOD, "1"),  # empty part number: prints with a warning
    ]
    plans = job(rows).record_plans()
    assert [(p.record, p.check, p.result, p.quantity) for p in plans] == [
        (0, Check.OK, Result.PRINT, 2),
        (1, Check.OK, Result.ZERO, 0),
        (2, Check.PROBLEM, Result.SKIP, 0),
        (3, Check.PROBLEM, Result.SKIP, 0),
        (4, Check.WARNING, Result.PRINT, 1),
    ]
    assert [r.code for r in plans[2].reasons] == ["quantity-not-whole"]
    assert plans[2].raw_quantity == "x"
    assert [(r.code, r.element) for r in plans[3].reasons] == [("barcode", "b")]
    assert [(r.code, r.field, r.message) for r in plans[4].reasons] == [
        ("missing-value", "pn", '"Part" is empty.')
    ]


def test_a_zero_record_is_not_checked():
    plans = job([("", "1", "0")]).record_plans()  # empty part, bad barcode, but quantity 0
    assert (plans[0].result, plans[0].reasons) == (Result.ZERO, ())


def test_totals():
    rows = [("A", GOOD, "2"), ("B", GOOD, "0"), ("C", GOOD, "x"), ("", GOOD, "3")]
    totals = job(rows).totals()
    assert (totals.selected, totals.printing, totals.zero, totals.skipped) == (4, 2, 1, 1)
    assert totals.labels == 5
    assert totals.pages is None  # tape: not imposed
    assert totals.needs_approval
    assert not totals.large
    assert totals.blocked is None


def test_a_clean_job_needs_no_approval():
    totals = job([("A", GOOD, "2"), ("B", GOOD, "0")]).totals()
    assert not totals.needs_approval
    assert totals.labels == 2


def test_a_large_job_is_flagged():
    rows = [("A", GOOD, "10000"), ("B", GOOD, "1")]
    assert job(rows).totals().large


def test_sheet_pages_are_counted():
    page = PageSize(width=210, height=297)
    sheet = Media(kind="sheet", width=63.5, height=38.1, rows=7, columns=3, page=page)
    rows = [("A", GOOD, "15"), ("B", GOOD, "10")]  # 25 labels, 21 a page
    assert job(rows, label(media=sheet)).totals().pages == 2


def test_blocked_jobs_say_why():
    assert job([("A", GOOD, "1")], records=[]).blocked() == "No records are selected."
    assert job([("A", GOOD, "0"), ("B", GOOD, "0")]).blocked() == (
        "No label prints: the quantity is 0 in every selected record."
    )
    assert job([("A", GOOD, "x"), ("B", GOOD, "0")]).blocked() == (
        "No label can print: every record is skipped."
    )


def test_without_a_quantity_field_copies_apply_to_every_record():
    rows = [("A", GOOD, "x"), ("B", GOOD, "")]
    planned = job(rows, label(quantity=False), copies=2)
    assert planned.plan() == [(0, 0), (0, 0), (1, 1), (1, 1)]
    assert [p.raw_quantity for p in planned.record_plans()] == [None, None]


def test_counters_without_a_driving_source_print_numbers():
    document = LabelDocument(
        media=Media(kind="tape", width=50, height=12),
        variables=[Variable(id="n", name="N", counter=Counter())],
        elements=[TextElement(id="t", width=30, height=6, runs=[VariableRun(variable="n")])],
    )
    snapshot = Snapshot(document, 0, lambda record: {})
    planned = planner.plan_snapshot(document, snapshot, Choices(records=[0], numbers=3, copies=2))
    assert planned.plan() == [(0, 0), (0, 0), (0, 1), (0, 1), (0, 2), (0, 2)]
    assert planned.totals().labels == 6


def test_the_dialog_problems_name_the_skipped_quantities():
    rows = [("A", GOOD, "x"), ("B", GOOD, ""), ("C", GOOD, "y")]
    planned = job(rows)
    messages = [p.message for p in planned.problems(planned.snapshot.values, None, None, None)]
    assert 'The quantity "Qty" is not a whole number in records 1 and 3, so they are skipped.' in (
        messages
    )
    assert 'The quantity "Qty" is empty in record 2, so it is skipped.' in messages


def test_pages_of_record_plans():
    rows = [(str(n), GOOD, "1") for n in range(10)]
    planned = job(rows)
    assert [p.record for p in planned.records(4, 3)] == [4, 5, 6]
    assert [p.record for p in planned.records(8)] == [8, 9]


def test_a_long_pass_can_be_cancelled():
    stop = Event()
    stop.set()
    with pytest.raises(Cancelled):
        job([("A", GOOD, "1")]).totals(stop)
