"""Issue #118, ADR-0026, ADR-0036: printing counters and the label state file."""

import asyncio
import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import (
    Counter,
    LabelDocument,
    LiteralRun,
    Media,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.printing.check import reprinted_problems
from freepine.printing.cups import NoAnswer
from freepine.printing.history import document_hash
from freepine.printing.history import history as history_view
from freepine.printing.state import LabelState, StateFile, state_path

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def serial_label(counter: Counter) -> LabelDocument:
    serial = Variable(id="serial", name="Serial", counter=counter)
    runs = [LiteralRun(text="SN "), VariableRun(variable="serial")]
    text = TextElement(id="t", x=2, y=2, width=40, height=8, runs=runs)
    return LabelDocument(
        media=Media(kind="tape", width=50, height=12), variables=[serial], elements=[text]
    )


def test_numbers_printed_before_are_listed():
    document = serial_label(Counter(digits=4))
    used = {"serial": [(1001, 1047, 1)]}.get
    assert [p.message for p in reprinted_problems(document, {"serial": 1043}, 3, used)] == [
        'Numbers 1043 to 1045 of "Serial" were printed before.'
    ]
    assert [p.message for p in reprinted_problems(document, {"serial": 1043}, 10, used)] == [
        'Numbers 1043 to 1047 of "Serial" were printed before.'
    ]
    assert [p.message for p in reprinted_problems(document, {"serial": 1047}, 2, used)] == [
        'Number 1047 of "Serial" was printed before.'
    ]
    assert reprinted_problems(document, {"serial": 1048}, 5, used) == []
    stepped = serial_label(Counter(step=5))
    used = {"serial": [(1000, 1005, 5), (1020, 1030, 5)]}.get
    assert [p.message for p in reprinted_problems(stepped, {"serial": 1000}, 4, used)] == [
        'Numbers 1000 to 1005 of "Serial" were printed before.'
    ]
    assert [p.message for p in reprinted_problems(stepped, {"serial": 1000}, 6, used)] == [
        '4 numbers from 1000 to 1025 of "Serial" were printed before.'
    ]


@pytest.fixture
def saved(tmp_path):
    """A label from before ADR-0036: its file keeps the next value 1043."""
    path = tmp_path / "serial.fpine"
    container.save(DocumentPackage(serial_label(Counter(start=1000, digits=6, next=1043))), path)
    app.set_document(path)
    yield path
    app.set_document(None)


def history(path: Path) -> list[dict]:
    states = StateFile(path, container.load(path).document.document_id)
    return states.read().events


def next_value(path: Path) -> int:
    document = container.load(path).document
    counters = {v.id: v.counter for v in document.variables if v.counter is not None}
    return StateFile(path, document.document_id).read().next_values(counters)["serial"]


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


async def test_the_first_print_asks_then_makes_the_state_file(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    session = app._current_session()
    session.document.media.width = 60  # an unsaved change: it must stay unsaved
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert widget(user, "print-first-serial").value == 1043  # the old next value
        assert (
            "No print history found for this label (serial.fpine-state). Numbers start at 1043."
            in texts(user, "print-problem")
        )
        assert widget(user, "print-send").text == "Print anyway"
        widget(user, "print-numbers").value = 3
        widget(user, "print-copies").value = 2
        assert not any("printed before" in p for p in texts(user, "print-problem"))
        user.find(marker="print-send").click()
        await user.should_see("Sent 6 labels to PT-D600")
    assert printed(printing.jobs[0]) == [
        "SN 001043", "SN 001043", "SN 001044", "SN 001044", "SN 001045", "SN 001045",
    ]  # fmt: skip
    events = history(saved)
    assert [e["type"] for e in events] == ["next", "reserve", "result", "job"]
    assert events[0]["value"] == 1043  # the label's old next value
    assert events[1]["counters"] == [{"variable": "serial", "first": 1043, "last": 1045, "step": 1}]
    assert events[2]["outcome"] == "submitted"
    assert events[3]["printer"] == "PT-D600" and events[3]["label_count"] == 6
    assert events[3]["labels"] == [
        {"record": 1, "copies": 2, "values": {}, "serials": {"serial": f"00{n}"}}
        for n in (1043, 1044, 1045)
    ]
    assert events[3]["document_hash"] == document_hash(session.document)  # as it printed
    assert next_value(saved) == 1046
    on_disk = container.load(saved).document
    assert on_disk.variables[0].counter.next == 1043  # the label file is not written
    assert on_disk.media.width == 50  # the other change was not saved
    assert session.data.values(0)["serial"].text == "001046"  # the editor shows the next


async def test_a_damaged_history_needs_print_anyway(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    document = container.load(saved).document
    StateFile(saved, document.document_id).reserve(
        {"serial": document.variables[0].counter}, {"serial": 3}, first={"serial": 1050}
    )
    path = state_path(saved)
    path.write_text(path.read_text().replace('"first"', '"fir#t"'))
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert any("has a damaged line" in p for p in texts(user, "print-problem"))
        assert widget(user, "print-send").text == "Print anyway"
        widget(user, "print-first-serial").value = 1053
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
    assert printed(printing.jobs[0]) == ["SN 001053"]
    assert LabelState(document, saved).problem() is None


async def test_a_job_without_an_answer_is_unknown(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.fail = NoAnswer()
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-send").click()
        await user.should_see("The job can still print")
        for _ in range(100):
            if history(saved)[-1]["type"] == "result":
                break
            await asyncio.sleep(0.01)
    (entry,) = history_view(LabelState(container.load(saved).document, saved).jobs())
    assert (entry.outcome_text, entry.can_reprint) == ("Unknown", False)
    assert "check the printer" in entry.error
    assert next_value(saved) == 1044  # the number stays used


async def test_a_label_without_counters_starts_its_history_without_a_question(printing, tmp_path):
    printing.states = type(printing)(printers=["PT-D600"]).states
    path = tmp_path / "plain.fpine"
    text = TextElement(id="t", x=2, y=2, width=40, height=8, runs=[LiteralRun(text="Hello")])
    container.save(
        DocumentPackage(LabelDocument(media=Media(width=50, height=12), elements=[text])), path
    )
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await open_print(user)
            assert not any("history" in p for p in texts(user, "print-problem"))
            user.find(marker="print-send").click()
            await user.should_see("Sent 1 label")
        assert [e["type"] for e in history(path)] == ["reserve", "result", "job"]
    finally:
        app.set_document(None)


async def test_printing_numbers_again_asks_and_next_never_goes_down(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    document = container.load(saved).document
    StateFile(saved, document.document_id).reserve(
        {"serial": document.variables[0].counter}, {"serial": 3}, first={"serial": 1040}
    )  # 1040 to 1042 were printed
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert widget(user, "print-first-serial").value == 1043
        widget(user, "print-first-serial").value = 1041
        widget(user, "print-numbers").value = 3
        assert 'Numbers 001041 to 001042 of "Serial" were printed before.' in texts(
            user, "print-problem"
        )
        assert widget(user, "print-send").text == "Print anyway"
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels")
    assert printed(printing.jobs[0]) == ["SN 001041", "SN 001042", "SN 001043"]
    assert next_value(saved) == 1044


async def test_a_test_print_uses_no_numbers(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-test").click()
        await user.should_see("Sent a test label")
        assert not state_path(saved).exists()  # the first job makes it, with the old next
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        user.find(marker="print-test").click()
        for _ in range(200):  # the first notice is still shown
            if len(printing.jobs) == 3 and history(saved)[-1]["type"] == "test":
                break
            await asyncio.sleep(0.01)
    assert [printed(job) for job in printing.jobs] == [["SN 001043"], ["SN 001043"], ["SN 001044"]]
    assert [e["type"] for e in history(saved)] == ["next", "reserve", "result", "job", "test"]
    assert history(saved)[-1]["printer"] == "PT-D600"
    assert next_value(saved) == 1044


async def test_the_data_panel_sets_the_next_number_in_the_state_file(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        await user.should_see(marker="field-0-next")
        assert widget(user, "field-0-next").value == 1043
        widget(user, "field-0-next").value = 1100
        user.find(marker="field-0-next").trigger("blur")
        assert next_value(saved) == 1100
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        assert widget(user, "print-first-serial").value == 1100
        assert not any("history" in p for p in texts(user, "print-problem"))  # it exists
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
    assert printed(printing.jobs[0]) == ["SN 001100"]


async def test_save_leaves_out_the_old_next_value_and_save_as_starts_again(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    session = app._current_session()
    first_id = session.document.document_id
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
    session.save()
    stored = container.load(saved).document
    assert stored.document_id == first_id
    assert stored.variables[0].counter.next is None  # the state file keeps it now
    assert next_value(saved) == 1044

    copy = saved.with_name("copy.fpine")
    session.save(copy)
    assert session.document.document_id != first_id
    assert container.load(copy).document.document_id == session.document.document_id
    assert not state_path(copy).exists()
    assert session.state.next_values() == {"serial": 1000}  # a new label: its start value
    assert session.data.values(0)["serial"].text == "001000"


async def test_an_unsaved_label_keeps_the_counter_in_memory(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    app.set_document(None)
    session = app._current_session()
    session.document.variables.append(
        Variable(id="serial", name="Serial", counter=Counter(start=7))
    )
    session.document.elements.append(
        TextElement(id="t", width=20, height=6, runs=[VariableRun(variable="serial")])
    )
    try:
        async with user_simulation(root=app.root) as user:
            await open_print(user)
            assert widget(user, "print-counter-note").text == "Save the label to keep the counter."
            user.find(marker="print-send").click()
            await user.should_see("Sent 1 label")
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            assert widget(user, "print-first-serial").value == 8
        assert session.state.next_values() == {"serial": 8}
        assert session.document.variables[0].counter.next is None
    finally:
        app.set_document(None)


async def test_a_state_file_of_another_label_blocks_until_a_new_history(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    StateFile(saved, "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee").test("PT-D600")
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        (blocked,) = texts(user, "print-blocked")
        assert "belongs to another label" in blocked
        assert "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee" in blocked
        assert not widget(user, "print-send").enabled
        user.find(marker="print-new-history").click()
        await user.should_see("The old print history is now serial.fpine-state.old.")
        await user.should_not_see(marker="print-blocked")
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label")
    assert saved.with_name("serial.fpine-state.old").exists()
    assert printed(printing.jobs[0]) == ["SN 001043"]


async def test_a_label_without_a_document_id_is_saved_before_it_prints(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    app._current_session().state.id_saved = False  # as if the file had no ID
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert texts(user, "print-blocked") == [
            "Save the label before you print it: it gets an ID for its print history."
        ]
    app._current_session().save()
    assert app._current_session().state.id_saved
    assert container.from_bytes(saved.read_bytes()).id_saved


def test_a_file_without_a_document_id_gets_one_when_it_is_opened():
    package = container.load(EXAMPLES / "part-label.fpine")
    assert not package.id_saved
    assert len(package.document.document_id) == 36


async def test_with_a_data_source_each_printed_record_gets_the_next_number(printing, tmp_path):
    printing.states = type(printing)(printers=["PT-D600"]).states
    for name in ("part-label.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    package = container.load(tmp_path / "part-label.fpine")
    package.document.variables.append(
        Variable(id="serial", name="Serial", counter=Counter(next=50))
    )
    package.document.elements.append(
        TextElement(id="t", x=1, y=1, width=10, height=4, runs=[VariableRun(variable="serial")])
    )
    container.save(package, tmp_path / "part-label.fpine")
    app.set_document(tmp_path / "part-label.fpine")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="next-record").click()
            user.find(marker="next-record").click()  # record 3
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            await user.should_not_see(marker="print-numbers")  # the records decide
            user.find(marker="print-send").click()  # Print anyway: no history yet
            await user.should_see("Sent 1 label")
            assert printed(printing.jobs[0]) == ["50"]  # record 3 is the first that prints
            user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
            await user.should_see(marker="print")
            widget(user, "print-records").value = True
            user.find(marker="print-send").click()
            await user.should_see("Sent 4 labels")
        assert printed(printing.jobs[1]) == ["51", "52", "53", "54"]
        assert next_value(tmp_path / "part-label.fpine") == 55
    finally:
        app.set_document(None)


async def test_counters_advance_when_the_printer_choice_cannot_be_saved(
    printing, saved, monkeypatch
):
    """Issue #188: the preference is independent of the counters and of the report."""
    from freepine.printing.settings import PrintSettings

    def fail(self):
        raise IsADirectoryError(21, "Is a directory", str(self.path))

    printing.states = type(printing)(printers=["PT-D600"]).states
    monkeypatch.setattr(PrintSettings, "_save", fail)
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels to PT-D600")
        await user.should_see("The printer choice cannot be saved")
    assert printed(printing.jobs[0]) == ["SN 001043", "SN 001044", "SN 001045"]
    assert next_value(saved) == 1046


async def test_a_failed_job_keeps_its_numbers_used(printing, saved):
    """ADR-0036: the numbers are reserved before the job is sent. A failed job voids
    them; they are not used again."""
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.fail = "The printer is offline."
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        user.find(marker="print-send").click()
        await user.should_see("The printer is offline.")
        for _ in range(200):  # the result is written after the dialog works again
            if history(saved)[-1]["type"] == "result":
                break
            await asyncio.sleep(0.01)
    result = history(saved)[-1]
    assert (result["type"], result["outcome"]) == ("result", "voided")
    assert result["error"] == "The printer is offline."
    assert next_value(saved) == 1046


async def test_a_state_file_that_cannot_be_written_prints_nothing(printing, saved, monkeypatch):
    def full(self, events):
        raise OSError(28, "No space left on device")

    printing.states = type(printing)(printers=["PT-D600"]).states
    monkeypatch.setattr(StateFile, "_write", full)
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        user.find(marker="print-send").click()
        await user.should_see(
            "Nothing was printed. Cannot write serial.fpine-state: No space left on device."
        )
    assert printing.jobs == []


async def test_a_state_file_that_cannot_be_read_blocks_printing(printing, saved):
    printing.states = type(printing)(printers=["PT-D600"]).states
    state_path(saved).mkdir()  # a folder where the file must be
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        (blocked,) = texts(user, "print-blocked")
        assert blocked.startswith("Cannot read serial.fpine-state:")


async def test_large_copy_job_prepares_off_the_ui_thread(printing, saved, monkeypatch):
    import threading

    from freepine.printing.planner import Job

    printing.states = type(printing)(printers=["PT-D600"]).states
    ui_thread = threading.get_ident()
    prepare = Job.scenes
    started = threading.Event()
    release = threading.Event()

    def paused(job, scene_for, dpi):
        assert threading.get_ident() != ui_thread
        started.set()
        assert release.wait(10)
        return prepare(job, scene_for, dpi)

    monkeypatch.setattr(Job, "scenes", paused)
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 100
        widget(user, "print-copies").value = 100
        user.find(marker="print-send").click()
        try:
            assert await asyncio.to_thread(started.wait, 5)
            assert not widget(user, "print-send").enabled
            assert not widget(user, "print-test").enabled
            assert not printing.jobs
        finally:
            release.set()
        await user.should_see("Sent 10000 labels", retries=60)
    (job,) = printing.jobs
    assert printed(job) == [f"SN {1043 + i // 100:06}" for i in range(10000)]
    assert len({id(scene) for scene in job["scenes"]}) == 100
    assert next_value(saved) == 1143
    labels = history(saved)[-1]["labels"]
    assert [entry["copies"] for entry in labels] == [100] * 100


async def test_the_submitted_numbers_count_when_the_dialog_changes_during_the_job(printing, saved):
    """Issue #189: the numbers are those of the submitted labels, not of the controls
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
        assert next_value(saved) == 1046
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        assert widget(user, "print-first-serial").value == 1046  # the next job


@pytest.fixture
def stepped(printing, tmp_path):
    """The example with a per-label input and a counter: operator mode prints one label
    at a time (#251)."""
    from freepine.document.model import Prompt

    printing.states = type(printing)(printers=["PT-D600"]).states
    shutil.copy(EXAMPLES / "parts.csv", tmp_path)
    package = container.load(EXAMPLES / "part-label.fpine")
    document = package.document
    field = next(v for v in document.variables if v.id == "part-number")
    field.source = field.column = None
    field.prompt = Prompt(input="text", per_label=True, caption="Reference")
    document.variables.append(Variable(id="serial", name="Serial", counter=Counter(start=1043)))
    document.elements.append(
        TextElement(id="t", x=1, y=1, width=10, height=4, runs=[VariableRun(variable="serial")])
    )
    path = tmp_path / "part-label.fpine"
    container.save(package, path)
    app.set_document(path)
    yield path
    app.set_document(None)


async def open_operator(user: User) -> None:
    await user.open("/")
    user.find(marker="file-menu").click()
    user.find(marker="open-operator").click()
    widget(user, "print-records").value = True


async def test_each_label_step_reserves_its_own_number(printing, stepped):
    async with user_simulation(root=app.root) as user:
        await open_operator(user)
        assert widget(user, "step-title").text.startswith("Label 1 of 4")
        widget(user, "live-1-input").value = "A"
        user.find(marker="print-send").click()  # Print anyway: no history yet
        await user.should_see("Label 2 of 4")
        widget(user, "live-1-input").value = "B"
        user.find(marker="print-send").click()
        await user.should_see("Label 3 of 4")
        user.find(marker="print-stop").click()
    assert [printed(job) for job in printing.jobs] == [["1043"], ["1044"]]
    reserves = [e for e in history(stepped) if e["type"] == "reserve"]
    assert [r["counters"][0]["first"] for r in reserves] == [1043, 1044]
    jobs = [e for e in history(stepped) if e["type"] == "job"]
    assert [e["records"] for e in jobs] == [[1], [2]]
    assert [e["labels"][0]["values"]["part-number"] for e in jobs] == ["A", "B"]  # the entries
    assert [e["labels"][0]["serials"] for e in jobs] == [{"serial": "1043"}, {"serial": "1044"}]
    assert next_value(stepped) == 1045


async def test_copies_ask_once_and_share_their_number(printing, stepped):
    async with user_simulation(root=app.root) as user:
        await open_operator(user)
        widget(user, "print-copies").value = 2
        for index, value in enumerate("ABCD", 1):
            title = widget(user, "step-title").text
            assert title == f"Label {index} of 4 · Record {index} · 2 copies"
            widget(user, "live-1-input").value = value
            user.find(marker="print-send").click()
            await user.should_see(f"(job PT-D600-{index})")
        widget(user, "print-view").value = "history"
        widget(user, "history-series").value = True
        await user.should_see("Label 1 · ")
        await user.should_not_see("Copy 1")
        first = min(user.find(marker="history-reprint").elements, key=lambda b: b.id)
        first.mark("first-attempt")
        user.find(marker="first-attempt").click()
        await user.should_see("Send 2 labels to PT-D600?")
        user.find(marker="confirm-reprint").click()
        await user.should_see("(job PT-D600-5)")
    assert [printed(job) for job in printing.jobs] == [
        [number] * 2 for number in ("1043", "1044", "1045", "1046", "1043")
    ]
    jobs = [e for e in history(stepped) if e["type"] == "job"]
    assert [(e["copies"], e["label_count"], e["labels"][0]["copies"]) for e in jobs[:4]] == [
        (2, 2, 2)
    ] * 4
    assert next_value(stepped) == 1047


async def test_each_number_of_a_label_without_data_is_reserved(printing, saved):
    from freepine.document.model import Prompt

    printing.states = type(printing)(printers=["PT-D600"]).states
    document = app._current_session().document
    document.variables.append(
        Variable(id="ref", name="Ref", prompt=Prompt(input="text", per_label=True))
    )
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 3
        for index in range(1, 4):
            assert widget(user, "step-title").text.startswith(f"Label {index} of 3")
            widget(user, "live-1-input").value = "x"
            user.find(marker="print-send").click()
            await user.should_see(f"(job PT-D600-{index})")
    reserves = [e for e in history(saved) if e["type"] == "reserve"]
    assert [r["counters"][0]["first"] for r in reserves] == [1043, 1044, 1045]
    assert next_value(saved) == 1046


async def test_a_step_whose_number_was_taken_meanwhile_prints_nothing(printing, stepped):
    async with user_simulation(root=app.root) as user:
        await open_operator(user)
        widget(user, "live-1-input").value = "A"
        user.find(marker="print-send").click()
        await user.should_see("Label 2 of 4")
        document = container.load(stepped).document
        StateFile(stepped, document.document_id).reserve(
            {"serial": document.variables[-1].counter}, {"serial": 1}
        )  # another computer takes 1044
        widget(user, "live-1-input").value = "B"
        user.find(marker="print-send").click()
        await user.should_see("another computer printed numbers of this label")
    assert [printed(job) for job in printing.jobs] == [["1043"]]
    result = history(stepped)[-1]
    assert (result["type"], result["outcome"]) == ("result", "voided")


# ---------------------------------------------------------------- history and reprint


async def test_the_history_lists_jobs_and_a_reprint_uses_the_stored_numbers(
    printing, saved, monkeypatch
):
    from freepine.print_dialog import PrintDialog

    opened = []
    original = PrintDialog.open

    def open_dialog(self, **options):
        opened.append(self)
        original(self, **options)

    monkeypatch.setattr(PrintDialog, "open", open_dialog)
    printing.states = type(printing)(printers=["PT-D600"]).states
    session = app._current_session()
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-numbers").value = 2
        widget(user, "print-copies").value = 2
        user.find(marker="print-send").click()
        await user.should_see("Sent 4 labels")
        (first,) = history_view(session.state.jobs())
        assert (first.outcome_text, first.printer, first.records, first.label_count) == (
            "Sent", "PT-D600", [1], 4,
        )  # fmt: skip
        assert [(r.first, r.last) for r in first.numbers] == [(1043, 1044)]
        assert first.can_reprint and first.reprint_of is None

        session.document.elements[0].runs[0].text = "No "  # the design changes
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        with opened[-1].dialog:  # as from a button in the dialog
            await opened[-1].reprint(first.job_id)
        await user.should_see("Sent 4 labels to PT-D600")
    assert printed(printing.jobs[1]) == ["No 001043"] * 2 + ["No 001044"] * 2
    assert len({id(s) for s in printing.jobs[1]["scenes"]}) == 2
    newest, _ = history_view(session.state.jobs())
    assert newest.reprint_of == first.job_id and newest.numbers == []
    assert newest.can_reprint  # its labels are stored too
    assert next_value(saved) == 1045  # no new numbers


def test_a_reprint_warns_when_the_design_changed_and_refuses_failed_jobs(saved):
    from freepine.printing.history import CHANGED, ReprintError, reprint
    from freepine.printing.state import JobRecord

    document = container.load(saved).document
    labels = [{"record": 2, "copies": 3, "values": {"x": "A"}, "serials": {"serial": "7"}}]
    details = {"labels": labels, "document_hash": document_hash(document), "start": 4}
    done = JobRecord("j", {"counters": []}, {"outcome": "submitted"}, details)
    again = reprint(document, done)
    assert again.warning is None
    assert len(again.labels) == 3 and again.labels[0][0] == 1
    assert {k: v.text for k, v in again.labels[0][1].items()} == {"x": "A", "serial": "7"}
    assert again.job(document).choices.start == 4
    document.media.width += 1
    assert reprint(document, done).warning == CHANGED
    with pytest.raises(ReprintError, match="Only a job that was sent"):
        reprint(document, JobRecord("v", {}, {"outcome": "voided"}, details))
    with pytest.raises(ReprintError, match="no stored labels"):
        reprint(document, JobRecord("o", {}, {"outcome": "submitted"}, {"printer": "p"}))


async def test_history_groups_a_stopped_series_and_reprints_one_step(printing, stepped):
    async with user_simulation(root=app.root) as user:
        await open_operator(user)
        for index, value in enumerate(("First", "Second"), 1):
            widget(user, "live-1-input").value = value
            user.find(marker="print-send").click()
            await user.should_see(f"Label {index + 1} of 4")
        user.find(marker="print-stop").click()

    app.set_document(stepped)
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="print-view")
        widget(user, "print-view").value = "history"
        series = widget(user, "history-series")
        assert "2 of 4 sent" in series.props["label"]
        series.value = True
        await user.should_see("Label 2 · Copy 1")
        buttons = list(user.find(marker="history-reprint").elements)
        assert len(buttons) == 2
        first = min(buttons, key=lambda button: button.id)
        first.mark("first-attempt")
        user.find(marker="first-attempt").click()
        await user.should_see("Label 1 of 4 · Record 1 · Copy 1")
        user.find(marker="confirm-reprint").click()
        await user.should_see("Sent 1 label")
    assert printed(printing.jobs[-1]) == ["1043"]
    assert next_value(stepped) == 1045
    events = [e for e in history(stepped) if e["type"] == "reserve"]
    assert events[0]["series"]["id"] == events[1]["series"]["id"]
    assert "series" not in events[2]
    assert events[2]["reprint_of"] == events[0]["job"]


def test_interleaved_series_with_failed_unknown_and_legacy_jobs():
    from freepine.printing.history import history_groups, series_title
    from freepine.printing.state import JobRecord

    def job(key, number, outcome):
        step = dict(id=key, number=number, total=4, record=1, copy=number, printer="Office")
        return JobRecord(
            f"{key}-{number}", {"series": step}, {"outcome": outcome} if outcome else None
        )

    groups = history_groups(
        [
            job("a", 1, "submitted"),
            job("b", 1, "submitted"),
            JobRecord("legacy", {}),
            job("a", 2, "voided"),
            job("a", 3, None),
        ]
    )
    assert [[entry.job_id for entry in group] for group in groups] == [
        ["a-1", "a-2", "a-3"],
        ["legacy"],
        ["b-1"],
    ]
    assert series_title(groups[0]) == "Series · 1 of 4 sent · 1 failed · 1 unknown · Office"
    assert groups[1][0].series is None
    assert not any(entry.can_reprint for entry in groups[0])
