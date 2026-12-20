"""Issue #124, ADR-0027: print date and print time fields."""

from datetime import datetime, timedelta

import pytest
from nicegui.testing import User, user_simulation
from pydantic import ValidationError

from open_label import app
from open_label.data.dataset import DataSet
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import (
    Counter,
    DateFormat,
    LabelDocument,
    LiteralRun,
    Media,
    NumberFormat,
    TextElement,
    Variable,
    VariableRun,
)
from open_label.printing import planner

MOMENT = datetime(2026, 12, 18, 9, 5, 30)


def clock_label() -> LabelDocument:
    variables = [
        Variable(id="serial", name="Serial", counter=Counter(next=7)),
        Variable(
            id="day", name="Print date", clock="date", format=DateFormat(pattern="dd.mm.yyyy")
        ),
        Variable(id="time", name="Print time", clock="time"),
    ]
    runs = [
        VariableRun(variable="serial"),
        LiteralRun(text=" "),
        VariableRun(variable="day"),
        LiteralRun(text=" "),
        VariableRun(variable="time"),
    ]
    text = TextElement(id="t", x=2, y=2, width=46, height=8, runs=runs)
    return LabelDocument(
        media=Media(kind="tape", width=50, height=12), variables=variables, elements=[text]
    )


def test_values_of_print_date_and_time():
    document = clock_label()
    data = DataSet(document, None)
    values = data.values(0, MOMENT)
    assert (values["day"].text, values["time"].text) == ("18.12.2026", "09:05")
    document.variables[1].format = None
    assert data.values(0, MOMENT)["day"].text == "2026-12-18"
    assert data.values(0)["time"].text == datetime.now().strftime("%H:%M")  # the editor


@pytest.mark.parametrize(
    "changes",
    [
        {"clock": "date", "counter": Counter()},
        {"clock": "time", "source": "s", "column": "c"},
        {"clock": "time", "format": DateFormat()},
        {"clock": "date", "format": NumberFormat()},
    ],
)
def test_invalid_print_date_and_time(changes):
    with pytest.raises(ValidationError):
        Variable(name="X", **changes)


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "clock.olabel"
    container.save(DocumentPackage(clock_label()), path)
    app.set_document(path)
    yield path
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_every_label_of_a_job_gets_the_same_time(printing, saved, monkeypatch):
    class Clock:
        calls = 0

        @classmethod
        def now(cls):
            cls.calls += 1
            return MOMENT + timedelta(minutes=cls.calls)  # a slow job: the clock moves on

    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        widget(user, "print-numbers").value = 3
        monkeypatch.setattr(planner, "datetime", Clock)
        Clock.calls = 0
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels to PT-D600")
    printed = [s.find("t").text.text for s in printing.jobs[0]["scenes"]]
    # One time for the whole job, whichever clock reading it is (the checks read it too).
    assert [p.split(" ", 1)[0] for p in printed] == ["7", "8", "9"]
    times = {p.split(" ", 1)[1] for p in printed}
    assert len(times) == 1
    assert times.pop().startswith("18.12.2026 09:")


async def test_add_print_date_and_choose_a_preset():
    app.set_document(None)
    session = app._current_session()
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="tab-data").click()
            user.find(marker="add-field").click()
            user.find(marker="add-field-date").click()
            await user.should_see(marker="field-0-pattern")
            await user.should_see("Print date: the time the job is made")
            (variable,) = session.document.variables
            assert (variable.name, variable.clock, variable.format) == ("Print date", "date", None)
            assert widget(user, "field-0-pattern").value == "yyyy-mm-dd"
            widget(user, "field-0-pattern").value = "mm/dd/yyyy"
            assert session.document.variables[0].format == DateFormat(pattern="mm/dd/yyyy")
            user.find(marker="add-field").click()
            user.find(marker="add-field-time").click()
            await user.should_see(marker="field-1-name")
            assert widget(user, "field-1-name").value == "Print time"
            await user.should_not_see(marker="field-1-format")
    finally:
        app.set_document(None)
