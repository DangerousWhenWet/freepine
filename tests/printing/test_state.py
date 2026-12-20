"""The label state file (ADR-0036, #236): header, events, numbers, lock and errors."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime

import pytest

from open_label.document.model import Counter
from open_label.printing import state as state_module
from open_label.printing.state import (
    FORMAT_VERSION,
    ForeignState,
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
    return tmp_path / "part-label.olabel"


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_state_file_sits_next_to_the_label(label):
    assert state_path(label).name == "part-label.olabel-state"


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
        "format": "open-label-state",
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
    assert old.name == "part-label.olabel-state.old"
    assert states.read().next_values(COUNTERS)["serial"] == 1001
    states.test("p")
    assert lines(state_path(label))[0]["document_id"] == DOC


def test_a_newer_format_is_refused(label):
    header = {
        "type": "header",
        "format": "open-label-state",
        "format_version": 2,
        "document_id": DOC,
    }
    state_path(label).write_text(json.dumps(header) + "\n")
    with pytest.raises(NewerState, match="format 2"):
        StateFile(label, DOC).read()


def test_a_file_that_is_not_a_state_file_is_refused(label):
    state_path(label).write_text('{"type": "reserve"}\n')
    with pytest.raises(StateError, match="not an OpenLabel state file"):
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
    assert reread.skipped == 1  # the broken line, now complete but not JSON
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


def test_a_stale_lock_is_removed_with_a_note(label):
    states = StateFile(label, DOC)
    states.lock.write_text(json.dumps({"user": "ana", "computer": "line-2"}))
    old = time.time() - 120
    os.utime(states.lock, (old, old))
    states.test("p")
    kinds = [e["type"] for e in lines(state_path(label))]
    assert kinds == ["header", "note", "test"]
    assert "ana on line-2" in lines(state_path(label))[1]["text"]
    assert not states.lock.exists()


def test_two_processes_never_reserve_the_same_number(label):
    code = f"""
import sys
from open_label.document.model import Counter
from open_label.printing.state import StateFile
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
