"""Issue #118, ADR-0026: printing counters."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import (
    Counter,
    LabelDocument,
    LiteralRun,
    Media,
    TextElement,
    Variable,
    VariableRun,
)
from open_label.editing.commands import SetVariable
from open_label.printing.check import reprinted_problems

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def serial_label(counter: Counter) -> LabelDocument:
    serial = Variable(id="serial", name="Serial", counter=counter)
    runs = [LiteralRun(text="SN "), VariableRun(variable="serial")]
    text = TextElement(id="t", x=2, y=2, width=40, height=8, runs=runs)
    return LabelDocument(
        media=Media(kind="tape", width=50, height=12), variables=[serial], elements=[text]
    )


def test_numbers_printed_before_are_listed():
    document = serial_label(Counter(digits=4, next=1048))
    assert [p.message for p in reprinted_problems(document, {"serial": 1043}, 3)] == [
        'Numbers 1043 to 1045 of "Serial" were printed before.'
    ]
    assert [p.message for p in reprinted_problems(document, {"serial": 1043}, 10)] == [
        'Numbers 1043 to 1047 of "Serial" were printed before.'
    ]
    assert [p.message for p in reprinted_problems(document, {"serial": 1047}, 2)] == [
        'Number 1047 of "Serial" was printed before.'
    ]
    assert reprinted_problems(document, {"serial": 1048}, 5) == []
    stepped = serial_label(Counter(step=5, next=1012))
    assert [p.message for p in reprinted_problems(stepped, {"serial": 1000}, 5)] == [
        'Numbers 1000 to 1010 of "Serial" were printed before.'
    ]


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "serial.olabel"
    container.save(DocumentPackage(serial_label(Counter(start=1000, digits=6, next=1043))), path)
    app.set_document(path)
    yield path
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


def texts(user: User, marker: str) -> list[str]:
    return [e.text for e in user.find(marker=marker).elements]


async def open_print(user: User) -> None:
    await user.open("/")
    user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
    await user.should_see(marker="print")


def printed(job: dict) -> list[str]:
    return [s.find("t").text.text for s in job["scenes"]]


async def test_numbers_and_copies_use_the_counter_and_store_it(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    session = app._current_session()
    session.document.media.width = 60  # an unsaved change: it must stay unsaved
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert widget(user, "print-first-serial").value == 1043
        widget(user, "print-numbers").value = 3
        widget(user, "print-copies").value = 2
        assert not any("printed before" in p for p in texts(user, "print-problem"))
        user.find(marker="print-send").click()
        await user.should_see("Sent 6 labels to PT-D600")
    assert printed(printing.jobs[0]) == [
        "SN 001043", "SN 001043", "SN 001044", "SN 001044", "SN 001045", "SN 001045",
    ]  # fmt: skip
    assert session.document.variables[0].counter.next == 1046
    on_disk = container.load(saved).document
    assert on_disk.variables[0].counter.next == 1046
    assert on_disk.media.width == 50  # the other change was not saved


async def test_printing_numbers_again_asks_and_next_never_goes_down(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-first-serial").value = 1040
        widget(user, "print-numbers").value = 2
        assert 'Numbers 001040 to 001041 of "Serial" were printed before.' in texts(
            user, "print-problem"
        )
        assert widget(user, "print-send").text == "Print anyway"
        user.find(marker="print-send").click()
        await user.should_see("Sent 2 labels")
    assert printed(printing.jobs[0]) == ["SN 001040", "SN 001041"]
    assert app._current_session().document.variables[0].counter.next == 1043
    assert container.load(saved).document.variables[0].counter.next == 1043


async def test_a_test_print_uses_no_numbers(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-test").click()
        await user.should_see("Sent a test label")
    assert printed(printing.jobs[0]) == ["SN 001043"]
    assert container.load(saved).document.variables[0].counter.next == 1043


async def test_undo_cannot_lower_a_printed_counter(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    session = app._current_session()
    settings = {**session.document.variables[0].counter.model_dump(), "digits": 4}
    command = SetVariable.build(session.document, "serial", "Change counter", counter=settings)
    session.history.execute(command)
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
        assert session.document.variables[0].counter.next == 1044
        user.find(marker="undo").click()  # the old counter had next 1043
        await user.should_see('The next number of "Serial" stays at 1044')
    assert session.document.variables[0].counter == Counter(start=1000, digits=6, next=1044)


async def test_an_unsaved_label_keeps_the_counter_in_memory(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    app.set_document(None)
    session = app._current_session()
    session.document.variables.append(Variable(id="serial", name="Serial", counter=Counter(next=7)))
    session.document.elements.append(
        TextElement(id="t", width=20, height=6, runs=[VariableRun(variable="serial")])
    )
    try:
        async with user_simulation(root=app.root) as user:
            await open_print(user)
            assert widget(user, "print-counter-note").text == "Save the label to keep the counter."
            user.find(marker="print-send").click()
            await user.should_see("Sent 1 label")
        assert session.document.variables[0].counter.next == 8
    finally:
        app.set_document(None)


async def test_with_a_data_source_each_printed_record_gets_the_next_number(printing, tmp_path):
    printing.states = type(printing)(printers=["PT-D600"]).states
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    package = container.load(tmp_path / "part-label.olabel")
    package.document.variables.append(
        Variable(id="serial", name="Serial", counter=Counter(next=50))
    )
    package.document.elements.append(
        TextElement(id="t", x=1, y=1, width=10, height=4, runs=[VariableRun(variable="serial")])
    )
    container.save(package, tmp_path / "part-label.olabel")
    app.set_document(tmp_path / "part-label.olabel")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="next-record").click()
            user.find(marker="next-record").click()  # record 3
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            await user.should_not_see(marker="print-numbers")  # the records decide
            user.find(marker="print-send").click()
            await user.should_see("Sent 1 label")
            assert printed(printing.jobs[0]) == ["50"]  # record 3 is the first that prints
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            widget(user, "print-records").value = True
            user.find(marker="print-send").click()
            await user.should_see("Sent 4 labels")
        assert printed(printing.jobs[1]) == ["51", "52", "53", "54"]
        assert (
            container.load(tmp_path / "part-label.olabel").document.variables[-1].counter.next == 55
        )
    finally:
        app.set_document(None)


async def test_counters_advance_when_the_printer_choice_cannot_be_saved(
    printing, saved, monkeypatch
):
    """Issue #188: the preference is independent of the counters and of the report."""
    from open_label.printing.settings import PrintSettings

    def fail(self):
        raise IsADirectoryError(21, "Is a directory", str(self.path))

    printing.states = type(printing)(printers=["PT-D600"]).states
    monkeypatch.setattr(PrintSettings, "_save", fail)
    session = app._current_session()
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels to PT-D600")
        await user.should_see("The printer choice cannot be saved")
    assert printed(printing.jobs[0]) == ["SN 001043", "SN 001044", "SN 001045"]
    assert session.document.variables[0].counter.next == 1046
    assert container.load(saved).document.variables[0].counter.next == 1046


async def test_a_failed_job_uses_no_numbers(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.fail = "The printer is offline."
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        user.find(marker="print-send").click()
        await user.should_see("The printer is offline.")
    assert app._current_session().document.variables[0].counter.next == 1043
    assert container.load(saved).document.variables[0].counter.next == 1043


async def test_the_submitted_numbers_count_when_the_dialog_changes_during_the_job(printing, saved):
    """Issue #189: the advances are those of the submitted labels, not of the controls
    when the printer answers."""
    import asyncio
    import threading

    printing.states = type(printing)(printers=["PT-D600"]).states
    release = threading.Event()
    accept = printing.print

    def slow_print(*args, **kwargs):
        result = accept(*args, **kwargs)  # records the scenes
        assert release.wait(10)
        return result

    printing.print = slow_print
    session = app._current_session()
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        user.find(marker="print-send").click()
        for _ in range(200):
            if printing.jobs:
                break
            await asyncio.sleep(0.01)
        assert printed(printing.jobs[0]) == ["SN 001043", "SN 001044", "SN 001045"]
        widget(user, "print-numbers").value = 1  # while the job is pending
        release.set()
        await user.should_see("Sent 3 labels to PT-D600")
        assert session.document.variables[0].counter.next == 1046
        assert container.load(saved).document.variables[0].counter.next == 1046
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        assert widget(user, "print-first-serial").value == 1046  # the next job
