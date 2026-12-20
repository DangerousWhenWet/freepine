"""Issue #235, ADR-0039: the print job planner runs without the print dialog."""

import subprocess
import sys
from datetime import datetime, timedelta

import pytest

from freepine.data.dataset import Value
from freepine.document.model import (
    BarcodeElement,
    Counter,
    CsvSource,
    DateFormat,
    LabelDocument,
    LiteralPart,
    LiteralRun,
    Media,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from freepine.printing import planner
from freepine.printing.compose import ComposeError, JobSlots
from freepine.printing.planner import MAX_COPIES, Choices, clamp, select

MOMENT = datetime(2026, 12, 18, 9, 5, 30)


def serial_label(counter: Counter | None = None, media: Media | None = None) -> LabelDocument:
    variables = [
        Variable(id="serial", name="Serial", counter=counter or Counter(next=7)),
        Variable(id="day", name="Day", clock="date", format=DateFormat(pattern="dd.mm.yyyy")),
    ]
    runs = [VariableRun(variable="serial"), LiteralRun(text=" "), VariableRun(variable="day")]
    text = TextElement(id="t", x=2, y=2, width=40, height=8, runs=runs)
    return LabelDocument(
        media=media or Media(kind="tape", width=50, height=12),
        variables=variables,
        elements=[text],
    )


def ean_label() -> LabelDocument:
    """An EAN-13 bound to a field: records whose value is not 12 digits are skipped."""
    source = CsvSource(id="s", name="codes", path="codes.csv")
    code = Variable(id="code", name="Code", source="s", column="Code", provisional="0")
    data = [VariablePart(variable="code")]
    barcode = BarcodeElement(id="b", x=2, y=2, symbology="ean13", data=data)
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        sources=[source],
        variables=[code],
        elements=[barcode],
    )


def values(codes: list[str]):
    return lambda record: {"code": Value(codes[record])}


def no_values(_record: int) -> dict:
    return {}


def test_select_all_or_this_record():
    assert select(True, 4, 2) == [0, 1, 2, 3]
    assert select(False, 4, 2) == [2]
    assert select(True, 1, 0) == [0]  # one record: "this record"
    assert select(True, 0, 0) == [0]  # no data source: one record


def test_clamp_keeps_number_fields_in_range():
    assert clamp(None) == 1
    assert clamp(0) == 1
    assert clamp(3.0) == 3
    assert clamp(10**6) == MAX_COPIES


def test_copies_repeat_each_record_with_its_counter_position():
    document = serial_label()
    job = planner.plan(document, no_values, 3, Choices(records=[0, 1, 2], copies=2))
    assert job.plan() == [(0, 0), (0, 0), (1, 1), (1, 1), (2, 2), (2, 2)]
    assert job.label_count() == 6
    assert job.plan(limit=3) == [(0, 0), (0, 0), (1, 1)]
    assert job.label_records() == [0, 0, 1, 1, 2, 2]
    texts = [job.counter_values(p, MOMENT)["serial"].text for _, p in job.plan()]
    assert texts == ["7", "7", "8", "8", "9", "9"]  # copies share a number (ADR-0026)


def test_numbers_print_one_record_many_times_without_a_data_source():
    document = serial_label()
    job = planner.plan(document, no_values, 0, Choices(records=[0], numbers=3, copies=2))
    assert job.counted
    assert job.printed_records() == [0, 0, 0]
    assert len(job.plan()) == 6
    # With a data source, "numbers" does not apply.
    job = planner.plan(document, no_values, 2, Choices(records=[0], numbers=3))
    assert not job.counted and job.printed_records() == [0]


def test_counter_values_start_at_the_first_number_and_advance_past_the_job():
    document = serial_label(Counter(next=1000, step=5, digits=4))
    job = planner.plan(document, no_values, 0, Choices(records=[0], numbers=3))
    assert [job.counter_values(p, MOMENT)["serial"].text for p in range(3)] == [
        "1000",
        "1005",
        "1010",
    ]
    assert job.counter_counts() == {"serial": 3}  # the numbers the job reserves
    # Numbers printed before: listed.
    again = planner.plan(
        document, no_values, 0, Choices(records=[0], numbers=2, first={"serial": 990})
    )
    problems = again.problems(no_values, None, None, None)
    assert [p.message for p in problems] == [
        'Numbers 0990 to 0995 of "Serial" were printed before.'
    ]


def test_all_labels_of_a_job_share_one_time(monkeypatch):
    class Clock:
        calls = 0

        @classmethod
        def now(cls):
            cls.calls += 1
            return MOMENT + timedelta(days=cls.calls)  # a slow job: the clock moves on

    monkeypatch.setattr(planner, "datetime", Clock)
    job = planner.plan(serial_label(), no_values, 0, Choices(records=[0], numbers=3, copies=2))
    seen = []

    def scene_for(record, dpi, counters):
        seen.append(f"{counters['serial'].text} {counters['day'].text}")
        return record

    assert job.scenes(scene_for, 300) == [0] * 6
    assert seen == ["7 19.12.2026", "8 19.12.2026", "9 19.12.2026"]
    assert Clock.calls == 1


def test_records_with_a_barcode_that_cannot_be_encoded_are_skipped():
    codes = ["400638133393", "bad", "400638133394", "also bad"]
    job = planner.plan(ean_label(), values(codes), 4, Choices(records=[0, 1, 2, 3]))
    assert job.skipped == [1, 3]
    assert job.printed_records() == [0, 2]
    (problem,) = job.problems(values(codes), None, None, None)
    assert "records 2 and 4" in problem.message and problem.element_id == "b"
    assert job.blocked() is None
    only_bad = planner.plan(ean_label(), values(codes), 4, Choices(records=[1, 3]))
    assert only_bad.plan() == []
    assert only_bad.blocked() == "No label can print: every record is skipped."


def test_empty_values_are_problems_in_the_chosen_records():
    document = ean_label()
    document.elements[0].data = [LiteralPart(text="4006381"), VariablePart(variable="code")]
    document.elements[0].symbology = "code128"
    job = planner.plan(document, values(["12345", " "]), 2, Choices(records=[0, 1]))
    assert [p.message for p in job.problems(values(["12345", " "]), None, None, None)] == [
        '"Code" is empty in record 2.'
    ]


def test_sheets_start_at_a_slot_and_report_labels_that_do_not_fit():
    sheet = Media(  # 2 x 3 labels on a page
        kind="sheet",
        width=80,
        height=40,
        columns=2,
        rows=3,
        page={"width": 200, "height": 160},
        margin_left=15,
        margin_top=10,
        pitch_x=90,
        pitch_y=50,
    )
    document = serial_label(media=sheet)
    job = planner.plan(document, no_values, 0, Choices(records=[0], numbers=3, start=5))
    assert job.slots() == JobSlots(start=5)
    assert job.used_slots() == [[5, 6], [1]]
    past = planner.plan(document, no_values, 0, Choices(records=[0], start=7))
    with pytest.raises(ComposeError):
        past.used_slots()
    tape = planner.plan(serial_label(), no_values, 0, Choices(records=[0], start=5))
    assert tape.slots() == JobSlots() and tape.used_slots() == [[]]


def test_submit_sends_the_scenes_with_the_job_slots():
    sent = []

    class Backend:
        def print(self, queue, scenes, media, fonts, title, profile, slots):
            sent.append((queue, scenes, media.kind, title, profile, slots))
            return "result"

    job = planner.plan(serial_label(), no_values, 0, Choices(records=[0]))
    assert planner.submit(Backend(), "q", ["s"], job, None, "Label", "profile") == "result"
    assert sent == [("q", ["s"], "tape", "Label", "profile", JobSlots())]


def test_the_planner_runs_without_nicegui():
    """Operator mode and the command line use the planner: it must not need the UI."""
    code = """
import sys

class NoNiceGUI:
    def find_spec(self, name, path=None, target=None):
        if name == "nicegui" or name.startswith("nicegui."):
            raise ImportError("NiceGUI is not available")

sys.meta_path.insert(0, NoNiceGUI())
from freepine.document.model import Counter, LabelDocument, Media, TextElement, Variable
from freepine.document.model import VariableRun
from freepine.printing import planner

serial = Variable(id="s", name="S", counter=Counter(next=3))
text = TextElement(id="t", x=1, y=1, width=20, height=5, runs=[VariableRun(variable="s")])
doc = LabelDocument(media=Media(kind="tape", width=30, height=9), variables=[serial],
                    elements=[text])
job = planner.plan(doc, lambda r: {}, 0, planner.Choices(records=[0], numbers=2))
print([job.counter_values(p)["s"].text for _, p in job.plan()], job.counter_counts())
assert "nicegui" not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['3', '4'] {'s': 2}"
