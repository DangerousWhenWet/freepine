"""`freepine print` (#244): the job, the counters and the history of the Print dialog,
without a window. The printer is always the fake one of conftest.py."""

import json
import subprocess
import sys

import pytest

from freepine.__main__ import main
from freepine.document import container
from freepine.document.model import (
    Counter,
    CsvSource,
    LabelDocument,
    LiteralRun,
    Media,
    PageSize,
    PrintSettings,
    Prompt,
    TextElement,
    Variable,
    VariableRun,
)
from freepine.printing.cups import NoAnswer
from freepine.printing.history import document_hash, reprint
from freepine.printing.state import LabelState, StateError, StateFile, state_path

AREA = {"margin_left": 1, "margin_top": 1, "margin_right": 1, "margin_bottom": 1}


@pytest.fixture(autouse=True)
def printer(tmp_path, monkeypatch, printing):
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(tmp_path / "appdata"))
    fake = type(printing)(printers=["Office", "PT-D600"], default="Office", profile=AREA)
    monkeypatch.setattr("freepine.printing.jobs.make_backend", lambda: fake)
    return fake


def column(name, **more):
    return Variable(id=name.lower(), name=name, source="s", column=name, **more)


SERIAL = Variable(id="n", name="Serial", counter=Counter(start=5, step=2, digits=3))
TAPE = Media(kind="tape", width=60, height=12)


def label(folder, variables, rows=None, media=TAPE, **settings):
    sources = []
    if rows is not None:
        (folder / "parts.csv").write_text("Part,Qty\n" + "".join(f"{r}\n" for r in rows))
        sources = [CsvSource(id="s", name="Parts", path="parts.csv")]
    runs = [r for v in variables for r in (VariableRun(variable=v.id), LiteralRun(text=" "))]
    document = LabelDocument(
        media=media,
        sources=sources,
        variables=variables,
        elements=[TextElement(id="t", x=2, y=2, width=40, height=6, runs=runs)],
        print=PrintSettings(**settings) if settings else None,
    )
    path = folder / "x.fpine"
    container.save(container.DocumentPackage(document), path)
    return path


def run(capsys, path, *arguments, printer="PT-D600"):
    status = main(
        ["print", str(path), "--printer", printer, "--format", "json", *map(str, arguments)]
    )
    result = json.loads(capsys.readouterr().out)
    assert (
        status
        == {"sent": 0, "dry-run": 0, "stopped": 3, "failed": 1, "unknown": 4}[result["status"]]
    )
    return result


def history(path):
    package = container.load(path)
    return LabelState(package.document, path, package.id_saved)


def printed(printer):
    return [[s.find("t").text.text.strip() for s in job["scenes"]] for job in printer.jobs]


def test_print_sends_every_record_and_keeps_a_history(tmp_path, capsys, printer):
    path = label(tmp_path, [column("Part")], ["P-1,1", "P-2,1"])
    result = run(capsys, path, "--copies", 2)
    assert (result["status"], result["labels"], result["pages"]) == ("sent", 4, None)
    assert (result["printer"], result["print_job"]) == ("PT-D600", "PT-D600-1")
    assert result["problems"] == [] and result["error"] is None
    assert printed(printer) == [["P-1", "P-1", "P-2", "P-2"]]
    assert printer.jobs[0]["title"] == "x"
    (job,) = history(path).jobs()
    assert (job.job_id, job.outcome) == (result["history_job"], "submitted")
    assert (job.details["printer"], job.details["label_count"]) == ("PT-D600", 4)
    assert [r for r, _ in reprint(container.load(path).document, job).labels] == [0, 0, 1, 1]


def test_no_answer_is_not_a_failure(tmp_path, capsys, printer):
    path = label(tmp_path, [column("Part")], ["P-1,1"])
    printer.fail = NoAnswer()
    result = run(capsys, path)
    assert result["status"] == "unknown" and "can still print" in result["error"]
    assert history(path).jobs()[0].outcome == "unknown"
    assert main(["print", str(path), "--printer", "Office"]) == 4
    assert "can still print" in capsys.readouterr().out


def test_the_text_output(tmp_path, capsys):
    path = label(tmp_path, [column("Part")], ["P-1,1"])
    assert main(["print", str(path), "--printer", "Office"]) == 0
    assert capsys.readouterr().out == "Sent 1 label to Office (job Office-1).\n"


def test_counters_continue_and_are_in_the_result(tmp_path, capsys, printer):
    path = label(tmp_path, [SERIAL])
    stopped = run(capsys, path)  # the first print: no history yet, as in the dialog
    assert stopped["status"] == "stopped"
    assert "No print history found" in stopped["problems"][0]["message"]
    assert run(capsys, path, "--anyway", "--numbers", 3)["numbers"] == {
        "Serial": {"first": "005", "last": "009"}
    }
    assert run(capsys, path)["numbers"] == {"Serial": {"first": "011", "last": "011"}}
    assert printed(printer) == [["005", "007", "009"], ["011"]]
    assert history(path).next_values() == {"n": 13}


def test_a_dry_run_changes_nothing(tmp_path, capsys, printer):
    path = label(tmp_path, [SERIAL])
    result = run(capsys, path, "--anyway", "--dry-run", "--numbers", 2)
    assert (result["status"], result["labels"]) == ("dry-run", 2)
    assert result["numbers"] == {"Serial": {"first": "005", "last": "007"}}
    assert result["print_job"] is None and result["history_job"] is None
    assert printer.jobs == [] and not state_path(path).exists()


def test_warnings_stop_the_job_until_anyway(tmp_path, capsys, printer):
    path = label(tmp_path, [column("Part"), column("Qty")], ["P-1,1", "P-2,"])
    result = run(capsys, path)
    assert (result["status"], result["problems"][0]["records"]) == ("stopped", [2])
    assert printer.jobs == [] and history(path).jobs() == []
    assert main(["print", str(path), "--printer", "Office"]) == 3
    shown = capsys.readouterr()
    assert "Use --anyway" in shown.out and '"Qty" is empty.' in shown.err
    assert run(capsys, path, "--anyway")["status"] == "sent"


def test_a_dry_run_reports_warnings_too(tmp_path, capsys):
    path = label(tmp_path, [column("Part"), column("Qty")], ["P-2,"])
    assert run(capsys, path, "--dry-run")["status"] == "stopped"


def test_an_unknown_printable_area_is_a_warning(tmp_path, capsys, printer):
    printer._profile = None
    result = run(capsys, label(tmp_path, [column("Part")], ["P-1,1"]))
    assert result["status"] == "stopped"
    assert "printable area" in result["problems"][0]["message"]


def test_records_that_cannot_print_are_left_out_with_anyway(tmp_path, capsys, printer):
    path = label(
        tmp_path, [column("Part"), column("Qty")], ["P-1,2", "P-2,x"], quantity_field="qty"
    )
    assert run(capsys, path)["status"] == "stopped"
    result = run(capsys, path, "--anyway")
    assert (result["records"], result["printing"], result["labels"]) == (2, 1, 2)
    assert run(capsys, path, "--anyway", "--records", "2")["status"] == "failed"
    assert len(printer.jobs) == 1
    assert "'Qty' gives the number of copies" in run(capsys, path, "--copies", 2)["error"]


def test_a_printer_that_refuses_the_job(tmp_path, capsys, printer):
    printer.fail = "The printer is on fire."
    path = label(tmp_path, [SERIAL])
    result = run(capsys, path, "--anyway")
    assert (result["status"], result["error"]) == ("failed", "The printer is on fire.")
    (job,) = history(path).jobs()
    assert job.outcome == "voided"
    assert history(path).next_values() == {"n": 7}  # a reserved number stays used


def test_another_computer_prints_between_the_check_and_the_job(
    tmp_path, capsys, printer, monkeypatch
):
    path = label(tmp_path, [SERIAL])
    run(capsys, path, "--anyway")
    reserve = StateFile.reserve

    def late(self, counters, counts, *args, **kwargs):
        monkeypatch.setattr(StateFile, "reserve", reserve)
        reserve(self, counters, counts)  # the other computer takes 007
        return reserve(self, counters, counts, *args, **kwargs)

    monkeypatch.setattr(StateFile, "reserve", late)
    assert run(capsys, path)["numbers"]["Serial"]["first"] == "009"
    assert printed(printer)[-1] == ["009"]


def test_a_history_that_cannot_be_written_after_the_job(tmp_path, capsys, printer, monkeypatch):
    path = label(tmp_path, [column("Part")], ["P-1,1"])

    def finish(*_args, **_kwargs):
        raise StateError("The disk is full.")

    monkeypatch.setattr(LabelState, "finish", finish)
    assert main(["print", str(path), "--printer", "Office"]) == 0  # the label is printed
    assert "The disk is full." in capsys.readouterr().err


def test_nothing_is_sent_when_the_numbers_cannot_be_reserved(
    tmp_path, capsys, printer, monkeypatch
):
    def reserve(*_args, **_kwargs):
        raise StateError("The file is locked.")

    monkeypatch.setattr(StateFile, "reserve", reserve)
    result = run(capsys, label(tmp_path, [SERIAL]), "--anyway")
    assert result["error"] == "Nothing was printed. The file is locked."
    assert printer.jobs == []


def test_slots_on_a_sheet(tmp_path, capsys, printer):
    sheet = Media(
        kind="sheet", width=60, height=20, columns=2, rows=3, page=PageSize(width=130, height=70)
    )
    path = label(tmp_path, [column("Part")], ["P-1,1", "P-2,1", "P-3,1"], media=sheet)
    result = run(capsys, path, "--start", 5, "--anyway")
    assert (result["status"], result["pages"]) == ("sent", 2)
    assert printer.jobs[0]["slots"].start == 5
    assert run(capsys, path, "--start", 7)["status"] == "failed"
    assert len(printer.jobs) == 1


def test_values_for_the_form_and_other_data(tmp_path, capsys, printer):
    lot = Variable(id="lot", name="Lot", prompt=Prompt(input="text"))
    path = label(tmp_path, [column("Part"), lot], ["P-1,1"])
    before = document_hash(container.load(path).document)
    (tmp_path / "other.csv").write_text("Part\nP-9\n")
    run(capsys, path, "--set", "Lot=L7", "--data", tmp_path / "other.csv")
    assert printed(printer) == [["P-9 L7"]]
    (job,) = history(path).jobs()
    assert job.details["document_hash"] == before  # other data is not another design


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda p: setattr(p, "unavailable", "CUPS is not installed."), "CUPS is not installed."),
        (lambda p: p.states.clear(), "Printers of this computer: none."),
    ],
)
def test_no_printer(tmp_path, capsys, printer, change, message):
    change(printer)
    result = run(capsys, label(tmp_path, [column("Part")], ["P-1,1"]))
    assert message in result["error"]


def test_printers_that_are_not_ready(tmp_path, capsys, printer):
    path = label(tmp_path, [column("Part")], ["P-1,1"])
    assert "Office, PT-D600" in run(capsys, path, printer="Offise")["error"]
    state = type(printer.states[0])
    printer.states = [state("PT-D600", "stopped", True, "Cover open.")]
    result = run(capsys, path)
    assert result["status"] == "stopped" and "Cover open." in result["problems"][0]["message"]
    printer.states = [state("PT-D600", "idle", False)]
    assert run(capsys, path, "--anyway")["status"] == "failed"
    assert printer.jobs == []


def test_numbers_only_for_a_counter_without_data(tmp_path, capsys):
    path = label(tmp_path, [column("Part")], ["P-1,1"])
    assert "--numbers is only for" in run(capsys, path, "--numbers", 2)["error"]


@pytest.mark.parametrize("arguments", [[], ["--printer", "x", "--copies", "0"]], ids=str)
def test_wrong_arguments(tmp_path, arguments):
    with pytest.raises(SystemExit) as stopped:
        main(["print", str(tmp_path / "x.fpine"), *arguments])
    assert stopped.value.code == 2


def test_print_does_not_import_the_ui():
    code = "import sys, freepine.send; assert 'nicegui' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
