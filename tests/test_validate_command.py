"""`freepine validate` (#243): preflight for every record, for scripts and CI."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from freepine.__main__ import main
from freepine.document import container
from freepine.document.model import (
    BarcodeElement,
    Counter,
    CsvSource,
    LabelDocument,
    LiteralPart,
    Media,
    PrintSettings,
    Prompt,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)
from freepine.printing.profiles import ProfileStore, ProfileValues, media_key, named
from freepine.validation import Report

EXAMPLES = Path(__file__).parents[1] / "examples"


@pytest.fixture(autouse=True)
def own_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(tmp_path / "appdata"))


def column(name, **more):
    return Variable(id=name.lower(), name=name, source="s", column=name, **more)


def label(folder, variables, rows=None, elements=(), **settings):
    sources = []
    if rows is not None:
        (folder / "parts.csv").write_text("Part,Bin\n" + "".join(f"{r}\n" for r in rows))
        sources = [CsvSource(id="s", name="Parts", path="parts.csv")]
    runs = [VariableRun(variable=v.id) for v in variables]
    document = LabelDocument(
        media=Media(kind="tape", width=60, height=12),
        sources=sources,
        variables=variables,
        elements=[TextElement(id="t", x=5, y=3, width=50, height=6, runs=runs), *elements],
        print=PrintSettings(**settings) if settings else None,
    )
    path = folder / "x.fpine"
    container.save(container.DocumentPackage(document), path)
    return path


def validate(capsys, path, *arguments):
    status = main(["validate", str(path), "--format", "json", *map(str, arguments)])
    report = json.loads(capsys.readouterr().out)
    assert status == {"clean": 0, "errors": 1, "warnings": 3}[report["status"]]
    return report


def test_a_clean_label(tmp_path, capsys):
    path = label(tmp_path, [column("Part")], ["P-1,A", "P-2,B"])
    assert validate(capsys, path) == {
        "file": str(path),
        "status": "clean",
        "records": 2,
        "printing": 2,
        "problems": [],
    }
    assert main(["validate", str(path)]) == 0
    assert capsys.readouterr().out == f"{path}: clean, 2 of 2 records print\n"


def test_warnings_list_every_record(tmp_path, capsys):
    path = label(tmp_path, [column("Part"), column("Bin")], ["P-1,", "P-2,B", "P-3,"])
    report = validate(capsys, path)
    assert report["status"] == "warnings"
    (problem,) = report["problems"]
    assert problem == {
        "severity": "warning",
        "code": "missing-value",
        "message": '"Bin" is empty.',
        "records": [1, 3],
        "element": None,
        "field": "bin",
    }
    assert main(["validate", str(path)]) == 3
    assert 'warning: "Bin" is empty. (records 1 and 3)' in capsys.readouterr().out


def test_records_that_do_not_print_are_errors(tmp_path, capsys):
    code = BarcodeElement(id="b", symbology="ean13", data=[VariablePart(variable="part")])
    path = label(
        tmp_path, [column("Part"), column("Bin", required=True)], ["400638133393,", "X,B"], [code]
    )
    report = validate(capsys, path)
    assert (report["status"], report["records"], report["printing"]) == ("errors", 2, 0)
    found = {(p["code"], *p["records"]) for p in report["problems"] if p["severity"] == "error"}
    assert found == {("required", 1), ("barcode", 2)}


def test_a_problem_in_a_later_record_is_found(tmp_path, capsys):
    """The Print dialog checks the drawing of the shown record; this checks them all."""
    code = BarcodeElement(
        id="b", x=5, symbology="code128", module_size=0.25, bar_height=3,
        data=[VariablePart(variable="part")],
    )  # fmt: skip
    path = label(tmp_path, [column("Part")], ["P,A", f"{'P' * 25},B"], [code])
    report = validate(capsys, path)
    edge = [p for p in report["problems"] if "goes past the label edge" in p["message"]]
    assert [(p["records"], p["element"]) for p in edge] == [([2], "b")]


def test_the_printable_area_of_a_printer(tmp_path, capsys):
    path = label(tmp_path, [column("Part")], ["P-1,A"])
    report = validate(capsys, path, "--profile", "Office")
    assert report["problems"][0]["message"] == "There is no profile of Office for tape 12 mm."
    ProfileStore().set("Office", "tape 12 mm", ProfileValues(margin_left=6))
    (problem,) = validate(capsys, path, "--profile", "Office")["problems"]
    assert "reaches past the printable area" in problem["message"]


def test_profiles_by_name():
    media = Media(kind="tape", width=60, height=24)
    profile = named("pt-d600", media)
    assert profile.known and profile.black_only and profile.media == media_key(media)
    assert named("PT-D600", Media(kind="tape", width=60, height=6)) is None
    assert named("Other", media) is None


def test_a_label_that_cannot_be_checked(tmp_path, capsys):
    path = label(tmp_path, [column("Part")], ["P-1,A"])
    (tmp_path / "parts.csv").unlink()
    (problem,) = validate(capsys, path)["problems"]
    assert (problem["code"], problem["severity"]) == ("not-checked", "error")
    assert "parts.csv was not found" in problem["message"]
    (tmp_path / "bad.fpine").write_bytes(b"nope")
    assert validate(capsys, tmp_path / "bad.fpine")["status"] == "errors"


def test_nothing_to_print_is_an_error(tmp_path, capsys):
    path = label(tmp_path, [column("Part"), column("Bin")], ["P-1,0"], quantity_field="bin")
    (problem,) = validate(capsys, path)["problems"]
    assert problem["code"] == "blocked"


def test_inputs_for_each_label_take_one_value(tmp_path, capsys):
    lot = Variable(id="lot", name="Lot", prompt=Prompt(input="text", per_label=True))
    path = label(tmp_path, [lot])
    assert "'Lot' needs a value" in validate(capsys, path)["problems"][0]["message"]
    assert validate(capsys, path, "--set", "Lot=A1")["status"] == "clean"


def test_validate_changes_nothing(tmp_path, capsys):
    path = label(tmp_path, [Variable(id="n", name="N", counter=Counter(start=1))])
    before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    report = validate(capsys, path)
    assert "No print history found" in report["problems"][0]["message"]
    assert {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == before


def test_a_long_list_of_records_stays_fast():
    report = Report("x")
    for record in range(200_000):
        report.add("warning", "missing-value", "Empty.", record)
        report.add("warning", "missing-value", "Empty.", record)
    assert len(report.findings) == 1 and len(report.findings[0].records) == 200_000


def test_the_example_labels_have_no_errors(tmp_path, capsys):
    for name in ("part-label.fpine", "part-label-24mm.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    for path in tmp_path.glob("*.fpine"):
        assert validate(capsys, path)["status"] != "errors"


def test_validate_does_not_start_the_ui(tmp_path):
    fixed = BarcodeElement(id="b", x=5, symbology="qr", data=[LiteralPart(text="A")])
    path = label(tmp_path, [column("Part")], ["P-1,A"], [fixed])
    code = (
        "import sys; from freepine.__main__ import main; main(['validate', sys.argv[1]]); "
        "assert 'nicegui' not in sys.modules, 'nicegui imported'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
