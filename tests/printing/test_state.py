"""The label state file (ADR-0036, #236): header, events, numbers, lock and errors."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime

import pytest

from freepine.document.model import Counter, LabelDocument, Media, Variable
from freepine.printing import state as state_module
from freepine.printing.state import (
    FORMAT_VERSION,
    ForeignState,
    LabelState,
    LockBusy,
    NewerState,
    Reservation,
    StateError,
    StateFile,
    state_path,
)

DOC = "2f7c0a3e-1b2d-4c5e-8f90-123456789abc"
OTHER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
COUNTERS = {"serial": Counter(start=1001, step=1, digits=4), "box": Counter(start=1, step=5)}


@pytest.fixture
def label(tmp_path):
    return tmp_path / "part-label.fpine"


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_state_file_sits_next_to_the_label(label):
    assert state_path(label).name == "part-label.fpine-state"


def test_a_missing_file_is_an_empty_state(label):
    states = StateFile(label, DOC)
    assert not states.exists()
    assert states.read().document_id is None
    assert states.read().next_values(COUNTERS) == {"serial": 1001, "box": 1}


def test_the_first_write_makes_the_header(label):
    states = StateFile(label, DOC, clock=lambda: datetime(2026, 12, 20, 9, 0))
    states.test("PT-D600")
    header, test = lines(state_path(label))
    assert header == {
        "type": "header",
        "format": "freepine-state",
        "format_version": FORMAT_VERSION,
        "document_id": DOC,
    }
    assert test == {"type": "test", "time": "2026-12-20T09:00:00", "printer": "PT-D600"}
    assert not states.lock.exists()


def test_reservations_follow_each_other(label):
    states = StateFile(label, DOC)
    job_a, first = states.reserve(COUNTERS, {"serial": 3, "box": 2})
    assert first == [Reservation("serial", 1001, 1003, 1), Reservation("box", 1, 6, 5)]
    _, second = states.reserve(COUNTERS, {"serial": 2, "box": 0})
    assert second == [Reservation("serial", 1004, 1005, 1)]
    assert states.read().next_values(COUNTERS) == {"serial": 1006, "box": 11}
    reserve = lines(state_path(label))[1]
    assert reserve["job"] == job_a
    assert {"time", "computer", "user"} <= set(reserve)


def test_a_chosen_first_number_is_used_and_the_next_value_never_goes_down(label):
    states = StateFile(label, DOC)
    states.reserve(COUNTERS, {"serial": 5})  # 1001-1005
    _, (again,) = states.reserve(COUNTERS, {"serial": 2}, first={"serial": 1002})
    assert again == Reservation("serial", 1002, 1003, 1)  # printed before: Print anyway
    assert states.read().next_values(COUNTERS)["serial"] == 1006
    assert states.read().used("serial") == [(1001, 1005, 1), (1002, 1003, 1)]


def test_next_events_move_forward_but_not_below_reserved_numbers(label):
    states = StateFile(label, DOC)
    states.set_next("serial", 2000)
    assert states.read().next_values(COUNTERS)["serial"] == 2000
    states.reserve(COUNTERS, {"serial": 1})  # 2000
    states.set_next("serial", 1500)
    assert states.read().next_values(COUNTERS)["serial"] == 2001
    states.set_next("box", 0)
    assert states.read().next_values(COUNTERS)["box"] == 1  # never below the start


def test_jobs_have_their_outcome(label):
    states = StateFile(label, DOC)
    sent, _ = states.reserve(COUNTERS, {"serial": 1})
    states.result(sent, True)
    states.job(sent, {"printer": "PT-D600", "records": [0], "labels": [{"serial": "1001"}]})
    voided, _ = states.reserve(COUNTERS, {"serial": 1})
    states.result(voided, False, "The printer is stopped.")
    unknown, _ = states.reserve(COUNTERS, {"serial": 1})  # the app stopped before the answer
    jobs = states.read().jobs()
    assert [(j.job_id, j.outcome) for j in jobs] == [
        (sent, "submitted"),
        (voided, "voided"),
        (unknown, "unknown"),
    ]
    assert jobs[0].details["printer"] == "PT-D600"
    assert jobs[1].result["error"] == "The printer is stopped."
    assert jobs[2].reservations == [Reservation("serial", 1003, 1003, 1)]
    assert states.read().next_values(COUNTERS)["serial"] == 1004  # voided numbers stay used


def test_another_document_id_is_refused(label):
    StateFile(label, OTHER).test("p")
    with pytest.raises(ForeignState) as error:
        StateFile(label, DOC).read()
    assert error.value.found == OTHER
    assert "Start new history" in str(error.value)
    with pytest.raises(ForeignState):
        StateFile(label, DOC).test("p")  # nothing is written to it


def test_start_new_history_keeps_the_old_file(label):
    StateFile(label, OTHER).reserve(COUNTERS, {"serial": 4})
    states = StateFile(label, DOC)
    old = states.start_new_history()
    assert old.name == "part-label.fpine-state.old"
    assert states.read().next_values(COUNTERS)["serial"] == 1001
    states.test("p")
    assert lines(state_path(label))[0]["document_id"] == DOC


def test_a_newer_format_is_refused(label):
    header = {
        "type": "header",
        "format": "freepine-state",
        "format_version": 2,
        "document_id": DOC,
    }
    state_path(label).write_text(json.dumps(header) + "\n")
    with pytest.raises(NewerState, match="format 2"):
        StateFile(label, DOC).read()


def test_a_file_that_is_not_a_state_file_is_refused(label):
    state_path(label).write_text('{"type": "reserve"}\n')
    with pytest.raises(StateError, match="not a Freepine state file"):
        StateFile(label, DOC).read()


def test_an_incomplete_last_line_is_ignored_and_then_ended(label):
    states = StateFile(label, DOC)
    states.reserve(COUNTERS, {"serial": 2})
    with state_path(label).open("a") as file:
        file.write('{"type": "reserve", "job": "x", "counters": [{"variable": "serial"')
    assert states.read().next_values(COUNTERS)["serial"] == 1003
    _, (made,) = StateFile(label, DOC).reserve(COUNTERS, {"serial": 1})
    assert made.first == 1003
    reread = StateFile(label, DOC).read()
    assert (reread.skipped, reread.damaged) == (1, 0)  # the note says that it is harmless
    assert reread.next_values(COUNTERS)["serial"] == 1004


def test_unknown_event_types_are_ignored(label):
    states = StateFile(label, DOC)
    states.append({"type": "counter-reset", "variable": "serial"})
    states.reserve(COUNTERS, {"serial": 1})
    assert states.read().next_values(COUNTERS)["serial"] == 1002


def test_reads_take_only_new_lines(label):
    first = StateFile(label, DOC)
    second = StateFile(label, DOC)
    first.reserve(COUNTERS, {"serial": 1})
    assert second.read().next_values(COUNTERS)["serial"] == 1002
    first.reserve(COUNTERS, {"serial": 1})
    assert len(second.read().events) == 2
    assert second.read().next_values(COUNTERS)["serial"] == 1003


def test_a_held_lock_is_waited_for_then_refused(label, monkeypatch):
    monkeypatch.setattr(state_module, "LOCK_WAIT", 0.3)
    states = StateFile(label, DOC)
    states.lock.write_text(json.dumps({"user": "ana", "computer": "line-2"}))
    with pytest.raises(LockBusy, match=r"ana on line-2"):
        states.test("p")
    assert states.lock.exists()  # not ours to remove
    assert not state_path(label).exists()


@pytest.fixture
def quick(monkeypatch):
    """A stale lock is removed after a short look."""
    monkeypatch.setattr(state_module, "LOCK_WATCH", 0.05)


def test_a_stale_lock_is_removed_with_a_note(label, quick):
    states = StateFile(label, DOC)
    states.lock.write_text(json.dumps({"user": "ana", "computer": "line-2"}))
    old = time.time() - 120
    os.utime(states.lock, (old, old))
    states.test("p")
    kinds = [e["type"] for e in lines(state_path(label))]
    assert kinds == ["header", "note", "test"]
    assert "ana on line-2" in lines(state_path(label))[1]["text"]
    assert not states.lock.exists()


def make_old(lock, seconds=120):
    old = time.time() - seconds
    os.utime(lock, (old, old))


def test_the_clock_of_this_computer_does_not_make_a_lock_stale(label, quick, monkeypatch):
    monkeypatch.setattr(state_module, "LOCK_WAIT", 0.5)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 90)
    states = StateFile(label, DOC)
    states.lock.write_text(json.dumps({"user": "ana", "computer": "line-2"}))
    with pytest.raises(LockBusy):
        states.reserve(COUNTERS, {"serial": 1})
    assert states.lock.exists()


def test_two_writers_that_wait_for_one_stale_lock(label, quick, monkeypatch):
    """The second writer judged the old lock, but the first has made a new one since."""
    first, second = StateFile(label, DOC), StateFile(label, DOC)
    first.lock.write_text("{}")
    make_old(first.lock)
    is_stale, made = StateFile._is_stale, []

    def judge(self, stat):
        found = is_stale(self, stat)
        if self is second and found and not made:
            made.append(first.reserve(COUNTERS, {"serial": 1})[1][0].first)
        return found

    monkeypatch.setattr(StateFile, "_is_stale", judge)
    made.append(second.reserve(COUNTERS, {"serial": 1})[1][0].first)
    assert made == [1001, 1002]
    assert not list(label.parent.glob("*.lock*"))


def test_a_writer_that_lost_its_lock_starts_again(label, quick):
    """The computer slept while it had the lock, and another writer took over."""
    slow, other = StateFile(label, DOC), StateFile(label, DOC)
    made, real = [], slow._preface

    def sleeps(state):
        if not made:
            make_old(slow.lock)
            made.append(other.reserve(COUNTERS, {"serial": 1})[1][0].first)
        return real(state)

    slow._preface = sleeps
    made.append(slow.reserve(COUNTERS, {"serial": 1})[1][0].first)
    assert made == [1001, 1002]


def test_a_writer_never_deletes_the_lock_of_another(label):
    states = StateFile(label, DOC)
    states._take_lock()
    states.lock.write_text(json.dumps({"token": "another"}))
    states._release_lock()
    assert states.lock.exists()


@pytest.mark.parametrize("chosen", [None, {"serial": 1001}])
def test_a_writer_that_sleeps_in_the_last_moment(label, chosen):
    """It checked its lock, and slept before it wrote. The lock cannot help here: the
    writer finds the other reservation when it reads its own."""
    slow, other = StateFile(label, DOC), StateFile(label, DOC)
    made, real = [], slow._write

    def sleeps(events):
        if not made:
            slow.lock.unlink()
            made.append(other.reserve(COUNTERS, {"serial": 2})[1][0])
        real(events)

    slow._write = sleeps
    if chosen:
        with pytest.raises(StateError, match="just used the same numbers"):
            slow.reserve(COUNTERS, {"serial": 1}, chosen)
        return
    job, (again,) = slow.reserve(COUNTERS, {"serial": 1})
    assert (made[0].first, made[0].last) == (1001, 1002)
    assert again.first == 1003
    assert [j.job_id for j in slow.read().jobs()].count(job) == 1


def test_a_lock_is_not_left_when_it_cannot_be_written(label, monkeypatch):
    def full(*args, **options):
        raise OSError(28, "No space left on device")

    states = StateFile(label, DOC)
    monkeypatch.setattr(state_module.json, "dump", full)
    with pytest.raises(StateError, match="No space left"):
        states.test("p")
    assert not states.lock.exists()


# ---------------------------------------------------------------- damaged lines (#406)


def damage(label, number, text):
    path = state_path(label)
    found = path.read_text().splitlines()
    found[number] = text
    path.write_text("\n".join(found) + "\n")


@pytest.mark.parametrize(
    "text",
    [
        '{"type":"reserve","job":"x","coun#',
        '{"type":"reserve","job":"x","counters":[{"variable":"serial","first":1001}]}',
        '{"type":"next","variable":"serial"}',
        '{"type":"next","variable":"serial","value":"many"}',
        '{"job":"x"}',
        "[]",
    ],
)
def test_a_damaged_line_needs_print_anyway_once(label, text):
    document = counter_label()
    StateFile(label, document.document_id).reserve({"serial": Counter()}, {"serial": 10})
    damage(label, 1, text)
    state = LabelState(document, label)
    kind, message = state.problem()
    assert kind == "damaged" and kind in state_module.SOFT_PROBLEMS
    assert "a damaged line" in message and "The next number is 1001:" in message
    state.reserve({"serial": 1}, {"serial": 1011})
    assert state.problem() is None
    assert LabelState(document, label).problem() is None
    assert state.next_values() == {"serial": 1012}
    damage(label, -1, "{")  # another one, later
    assert LabelState(document, label).problem()[0] == "damaged"


def test_a_damaged_line_does_not_matter_without_counters(label):
    document = LabelDocument(document_id=DOC, media=Media(width=50, height=30))
    states = LabelState(document, label)
    states.reserve({})
    damage(label, 1, "{")
    assert states.file.read() and LabelState(document, label).problem() is None


def test_an_incomplete_line_gives_no_warning(label):
    document = counter_label()
    states = LabelState(document, label)
    states.reserve({"serial": 1})
    with state_path(label).open("a") as file:
        file.write('{"type": "reserve", "job"')
    assert states.problem() is None
    states.reserve({"serial": 1})
    assert LabelState(document, label).problem() is None


def test_a_job_without_an_answer_is_unknown(label):
    states = StateFile(label, DOC)
    job, _ = states.reserve(COUNTERS, {"serial": 1})
    states.result(job, None, "no answer")
    assert states.read().jobs()[0].outcome == "unknown"


def refuse(monkeypatch, name, times):
    """Refuse the first `times` calls of os.<name> on a lock, as Windows does while another
    process still has the file open."""
    real, calls = getattr(os, name), []

    def call(path, *args, **options):
        if str(path).endswith(".lock"):
            calls.append(path)
            if len(calls) <= times:
                raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **options)

    monkeypatch.setattr(os, name, call)
    return calls


@pytest.mark.parametrize("name", ["open", "unlink"])
def test_a_refused_lock_is_tried_again_on_windows(label, monkeypatch, name):
    monkeypatch.setattr(state_module, "RETRY_REFUSED", True)
    calls = refuse(monkeypatch, name, times=2)
    states = StateFile(label, DOC, sleep=lambda seconds: None)
    _, (made,) = states.reserve(COUNTERS, {"serial": 1})
    assert made.first == 1001
    assert len(calls) == 3
    assert not states.lock.exists()


def test_a_folder_that_stays_refused_is_not_a_busy_lock(label, monkeypatch):
    monkeypatch.setattr(state_module, "RETRY_REFUSED", True)
    monkeypatch.setattr(state_module, "LOCK_WAIT", 0.05)
    refuse(monkeypatch, "open", times=10**9)
    with pytest.raises(StateError, match="Permission denied") as caught:
        StateFile(label, DOC, sleep=lambda seconds: None).test("p")
    assert not isinstance(caught.value, LockBusy)


def test_other_systems_report_a_refused_lock_at_once(label, monkeypatch):
    monkeypatch.setattr(state_module, "RETRY_REFUSED", False)
    calls = refuse(monkeypatch, "open", times=1)
    with pytest.raises(StateError, match="Permission denied"):
        StateFile(label, DOC).test("p")
    assert len(calls) == 1


def test_two_processes_never_reserve_the_same_number(label):
    code = f"""
import sys
from freepine.document.model import Counter
from freepine.printing.state import StateFile
states = StateFile(sys.argv[1], "{DOC}")
for _ in range(25):
    states.reserve({{"serial": Counter(start=1)}}, {{"serial": 2}})
"""
    runs = [
        subprocess.Popen([sys.executable, "-c", code, str(label)], stderr=subprocess.PIPE)
        for _ in range(3)
    ]
    for run in runs:
        assert run.wait(timeout=120) == 0, run.stderr.read().decode()
    numbers = []
    for event in StateFile(label, DOC).read().events:
        (item,) = event["counters"]
        numbers += range(item["first"], item["last"] + 1)
    assert sorted(numbers) == list(range(1, 151))


# ---------------------------------------------------------------- LabelState


def counter_label(**counter) -> LabelDocument:
    serial = Variable(id="serial", name="Serial", counter=Counter(start=1001, **counter))
    return LabelDocument(document_id=DOC, media=Media(width=50, height=12), variables=[serial])


def test_an_unsaved_label_counts_in_memory():
    state = LabelState(counter_label())
    assert state.problem() is None
    assert state.reserve({"serial": 3}) == (None, [Reservation("serial", 1001, 1003, 1)])
    assert state.next_values() == {"serial": 1004}
    assert state.used("serial") == [(1001, 1003, 1)]
    state.set_next("serial", 1500)
    assert state.next_values() == {"serial": 1500}


def test_saving_keeps_the_memory_as_the_first_next_event(label):
    document = counter_label()
    state = LabelState(document)
    state.reserve({"serial": 4})  # printed before the first save
    state.moved(label)
    assert state.problem()[0] == "missing"
    assert "Numbers start at 1005." in state.problem()[1]
    job, (made,) = state.reserve({"serial": 1})
    assert made.first == 1005
    events = state.read().events
    assert [e["type"] for e in events] == ["next", "reserve"]
    assert state.problem() is None
    state.finish(job, True, details={"printer": "p"})
    assert [j.outcome for j in state.read().jobs()] == ["submitted"]


def test_an_old_next_value_seeds_the_state_file_and_then_leaves_the_label(label):
    document = counter_label(next=1200)
    state = LabelState(document, label)
    state.forget_legacy()  # no state file yet: the label keeps it
    assert document.variables[0].counter.next == 1200
    assert state.next_values() == {"serial": 1200}
    state.reserve({"serial": 2})
    assert state.next_values() == {"serial": 1202}
    state.forget_legacy()
    assert document.variables[0].counter.next is None
    assert state.next_values() == {"serial": 1202}


def test_problems_name_what_to_do(label):
    document = counter_label()
    assert LabelState(document, label, id_saved=False).problem()[0] == "save"
    StateFile(label, OTHER).test("p")
    kind, message = LabelState(document, label).problem()
    assert kind == "foreign" and OTHER in message and DOC in message
    with pytest.raises(ForeignState):
        LabelState(document, label).reserve({"serial": 1})


def test_a_test_print_does_not_make_the_state_file(label):
    state = LabelState(counter_label(next=1200), label)
    state.test("p")
    assert not state_path(label).exists()
    state.reserve({"serial": 1})
    state.test("p")
    assert [e["type"] for e in state.read().events] == ["next", "reserve", "test"]
