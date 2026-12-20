"""Record selection for a print job (ADR-0039, #251): ranges, filters and checked rows."""

import pytest

from open_label.data.dataset import Value
from open_label.document.model import (
    Condition,
    Counter,
    CsvSource,
    LabelDocument,
    Media,
    NumberFormat,
    Variable,
)
from open_label.printing.selection import (
    RangeError,
    Selection,
    Snapshot,
    checked,
    matches,
    parse_ranges,
    rechecked,
    selected,
)

ROWS = [
    ("PN-1", "Open"),
    ("PN-2", "closed"),
    ("PN-3", " OPEN "),
    ("PN-4", ""),
    ("PN-5", "Open"),
]


def label() -> LabelDocument:
    return LabelDocument(
        media=Media(width=50, height=25),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[
            Variable(id="pn", name="Part", source="s", column="PN"),
            Variable(id="status", name="Status", source="s", column="Status"),
            Variable(id="n", name="Serial", counter=Counter()),
        ],
    )


def snapshot(rows=ROWS, revision=0) -> Snapshot:
    def values(record):
        pn, status = rows[record]
        return {"pn": Value(pn), "status": Value(status), "n": Value(str(record + 1))}

    return Snapshot(label(), len(rows), values, revision)


@pytest.mark.parametrize(
    ("text", "records"),
    [
        ("3-5, 1", [0, 2, 3, 4]),
        ("2", [1]),
        (" 2 - 3 ,, 3 ", [1, 2]),
        ("2\u20134", [1, 2, 3]),
        ("", []),
        ("  ", []),
    ],
)
def test_ranges_are_record_numbers_from_one(text, records):
    assert parse_ranges(text, 5) == records


@pytest.mark.parametrize(
    ("text", "message", "span"),
    [
        ("1, x", "'x' is not a record number", (2, 4)),
        ("4-2", "goes down: write 2-4", (0, 3)),
        ("1, 0", "Record 0 does not exist. There are 5 records.", (2, 4)),
        ("2-9", "Record 9 does not exist", (0, 3)),
        ("1.5", "not a record number", (0, 3)),
    ],
)
def test_bad_ranges_say_what_and_where(text, message, span):
    with pytest.raises(RangeError, match=message) as error:
        parse_ranges(text, 5)
    assert (error.value.start, error.value.end) == span


def test_one_record_in_the_message():
    with pytest.raises(RangeError, match=r"There is 1 record\."):
        parse_ranges("2", 1)


def test_modes_select_records_in_order():
    data = snapshot()
    assert selected(Selection(), data) == [0, 1, 2, 3, 4]
    assert selected(Selection(mode="current", current=3), data) == [3]
    assert selected(Selection(mode="current", current=9), data) == []
    assert selected(Selection(mode="ranges", ranges="5, 2-3"), data) == [1, 2, 4]
    assert selected(Selection(mode="checked", checked={4: "a", 1: "b", 9: "c"}), data) == [1, 4]


def test_a_label_without_a_driving_source_has_one_record():
    data = Snapshot(label(), 0, lambda record: {})
    assert (data.driven, data.size) == (False, 1)
    assert selected(Selection(), data) == [0]


def test_the_filter_narrows_every_mode_and_keeps_record_numbers():
    data = snapshot()
    open_ = (Condition(field="status", op="equals", value="open"),)
    assert selected(Selection(filter=open_), data) == [0, 2, 4]
    assert selected(Selection(mode="ranges", ranges="3-5", filter=open_), data) == [2, 4]
    both = (*open_, Condition(field="pn", op="not_equals", value="pn-5"))
    assert selected(Selection(filter=both), data) == [0, 2]


@pytest.mark.parametrize(
    ("op", "value", "text", "result"),
    [
        ("equals", "Open", " open ", True),
        ("equals", "Open", "Opened", False),
        ("not_equals", "a", "A", False),
        ("contains", "PEN", "open", True),
        ("contains", "", "x", True),
        ("empty", "", "  ", True),
        ("empty", "", "x", False),
        ("not_empty", "", "x", True),
    ],
)
def test_conditions_compare_text_without_case(op, value, text, result):
    assert matches(Condition(field="f", op=op, value=value), Value(text)) is result


def test_a_condition_on_a_missing_value_sees_empty_text():
    assert matches(Condition(field="f", op="empty"), None)


def test_the_filter_uses_the_formatted_value():
    document = LabelDocument(
        media=Media(width=50, height=25),
        variables=[Variable(id="w", name="W", format=NumberFormat(thousands=","))],
    )
    data = Snapshot(document, 2, lambda r: {"w": Value(["1,000", "999"][r])})
    filter_ = (Condition(field="w", op="equals", value="1,000"),)
    assert selected(Selection(filter=filter_), data) == [0]


def test_checked_rows_stay_where_they_are_when_the_data_does_not_change():
    before = snapshot()
    marks = checked(before, [1, 3])
    after, lost = rechecked(marks, snapshot(revision=1))
    assert (after, lost) == (marks, 0)


def test_checked_rows_follow_their_values_after_a_reload():
    marks = checked(snapshot(), [1, 4])  # PN-2 and PN-5
    reloaded = snapshot([ROWS[4], ROWS[0], ROWS[1], ROWS[2]], revision=1)  # PN-4 removed
    after, lost = rechecked(marks, reloaded)
    assert sorted(after) == [0, 2]
    assert lost == 0
    assert selected(Selection(mode="checked", checked=after), reloaded) == [0, 2]


def test_checked_rows_that_cannot_be_matched_are_counted():
    marks = checked(snapshot(), [1, 3])
    reloaded = snapshot([ROWS[0], ("PN-2", "Open"), ROWS[2]], revision=1)
    assert rechecked(marks, reloaded) == ({}, 2)


def test_duplicate_rows_map_one_to_one():
    rows = [("A", "x"), ("A", "x"), ("B", "y")]
    marks = checked(snapshot(rows), [0, 1])
    reloaded = snapshot([("B", "y"), ("A", "x"), ("A", "x"), ("A", "x")], revision=1)
    after, lost = rechecked(marks, reloaded)
    assert (sorted(after), lost) == ([1, 2], 0)
    fewer = snapshot([("A", "x"), ("B", "y")], revision=1)
    after, lost = rechecked(marks, fewer)
    assert (sorted(after), lost) == ([0], 1)


def test_counters_do_not_change_a_fingerprint():
    data = snapshot()
    moved = snapshot([ROWS[1], ROWS[0]])
    assert data.fingerprint(0) == moved.fingerprint(1)  # same row, other counter value


def test_values_are_read_once_per_record():
    calls = []

    def values(record):
        calls.append(record)
        return {}

    data = Snapshot(label(), 3, values)
    data.values(1)
    data.values(1)
    data.fingerprint(1)
    assert calls == [1]
