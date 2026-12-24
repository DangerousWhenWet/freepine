"""`freepine render` (#242): the same labels as the Print dialog, without a window."""

import io
import sqlite3
import subprocess
import sys

import pypdf
import pytest
from openpyxl import Workbook

from freepine.__main__ import main
from freepine.data import credentials, sql_source
from freepine.data.csv_source import Table
from freepine.data.trust import TrustStore
from freepine.document import container
from freepine.document.model import (
    BarcodeElement,
    Condition,
    Counter,
    CsvSource,
    LabelDocument,
    LiteralRun,
    Lookup,
    Media,
    PrintSettings,
    Prompt,
    SqlParameter,
    SqlSource,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
)


@pytest.fixture(autouse=True)
def own_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(tmp_path / "appdata"))


def column(name, **more):
    return Variable(id=name.lower(), name=name, source="s", column=name, **more)


def label(folder, variables, sources=None, elements=(), name="x.fpine", **settings):
    if sources is None:
        sources = [CsvSource(id="s", name="Parts", path="parts.csv")]
    runs = [r for v in variables for r in (VariableRun(variable=v.id), LiteralRun(text=" "))]
    document = LabelDocument(
        media=Media(kind="tape", width=60, height=12),
        sources=sources,
        variables=variables,
        elements=[TextElement(id="t", width=58, height=8, runs=runs), *elements],
        print=PrintSettings(**settings) if settings else None,
    )
    container.save(container.DocumentPackage(document), folder / name)
    return folder / name


@pytest.fixture
def parts(tmp_path):
    (tmp_path / "parts.csv").write_text("Part,Bin,Qty\nP-1,A1,1\nP-2,,3\nP-3,C3,0\n")
    return label(tmp_path, [column("Part"), column("Bin")])


def render(path, *arguments, out="out.pdf"):
    return main(["render", str(path), "--out", str(path.parent / out), *map(str, arguments)])


def pages(path, out="out.pdf"):
    reader = pypdf.PdfReader(io.BytesIO((path.parent / out).read_bytes()))
    return [" ".join(p.extract_text().split()) for p in reader.pages]


# ------------------------------------------------------------------------------ output


def test_a_pdf_has_one_page_for_each_record(parts, capsys):
    assert render(parts) == 0
    assert pages(parts) == ["P-1 A1", "P-2", "P-3 C3"]
    box = pypdf.PdfReader(parts.parent / "out.pdf").pages[0].mediabox
    assert [round(float(v) / 72 * 25.4, 2) for v in (box.width, box.height)] == [60, 12]
    shown = capsys.readouterr()
    assert shown.out.strip() == str(parts.parent / "out.pdf")
    assert '"Bin" is empty in record 2' in shown.err


def test_png_files_have_the_size_in_dots_and_the_record_number(parts, capsys):
    assert render(parts, "--records", "1,3", "--dpi", "180", out="out.png") == 0
    names = [parts.parent / f"out-{n}.png" for n in (1, 3)]
    assert capsys.readouterr().out.split() == [str(n) for n in names]
    header = names[0].read_bytes()[16:24]
    assert (int.from_bytes(header[:4]), int.from_bytes(header[4:])) == (425, 85)
    assert render(parts, "--records", "2", out="one.png") == 0
    assert (parts.parent / "one.png").is_file()


def test_quantities_do_not_repeat_a_label_but_zero_leaves_it_out(tmp_path, parts):
    path = label(tmp_path, [column("Part"), column("Qty")], quantity_field="qty")
    assert render(path) == 0
    assert pages(path) == ["P-1 1", "P-2 3"]


def test_the_filter_of_the_label_applies(tmp_path, parts):
    only = [Condition(field="bin", op="not_empty")]
    path = label(tmp_path, [column("Part"), column("Bin")], filter=only)
    assert render(path) == 0
    assert pages(path) == ["P-1 A1", "P-3 C3"]


def test_rendering_does_not_use_up_counter_numbers(tmp_path):
    counter = Variable(id="n", name="N", counter=Counter(start=7, digits=3))
    path = label(tmp_path, [counter], sources=[])
    before = sorted(p.name for p in tmp_path.iterdir())
    for _ in range(2):
        assert render(path) == 0
        assert pages(path) == ["007"]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([*before, "out.pdf"])


# -------------------------------------------------------------------------------- data


def test_another_csv_file(tmp_path, parts):
    (tmp_path / "other.csv").write_text("Bin;Part\nZ9;P-9\n")
    assert render(parts, "--data", tmp_path / "other.csv") == 0
    assert pages(parts) == ["P-9 Z9"]


def test_an_excel_file_in_place_of_a_csv_file(tmp_path, parts, capsys):
    book = Workbook()
    book.active.append(["Part", "Bin"])
    book.active.append(["P-7", "B7"])
    book.save(tmp_path / "other.xlsx")
    assert render(parts, "--data", tmp_path / "other.xlsx") == 0
    assert pages(parts) == ["P-7 B7"]
    book.create_sheet("More")
    book.save(tmp_path / "other.xlsx")
    assert render(parts, "--data", tmp_path / "other.xlsx") == 1
    assert "more than one sheet: Sheet, More." in capsys.readouterr().err


def test_values_for_the_form(tmp_path, capsys):
    lot = Variable(id="lot", name="Lot", prompt=Prompt(input="text", required=True))
    path = label(tmp_path, [lot], sources=[])
    assert render(path) == 1
    assert "'Lot' needs a value." in capsys.readouterr().err
    assert render(path, "--set", "Lot=A=1") == 0
    assert pages(path) == ["A=1"]
    assert render(path, "--set", "Lott=1") == 1
    assert "'Lott'. It asks for: Lot." in capsys.readouterr().err


def sql_label(tmp_path, query, variables, **more):
    with sqlite3.connect(tmp_path / "stock.db") as db:
        db.execute("CREATE TABLE parts (Part, Lot)")
        db.executemany("INSERT INTO parts VALUES (?, ?)", [("P-1", "L1"), ("P-2", "L2")])
    db.close()
    source = SqlSource(id="s", name="Stock", driver="sqlite", path="stock.db", query=query, **more)
    return label(tmp_path, variables, sources=[source]), source


def test_a_query_needs_approval_on_this_computer(tmp_path, capsys):
    path, source = sql_label(tmp_path, "SELECT Part FROM parts", [column("Part")])
    assert render(path) == 1
    assert "Stock: the query is not approved on this computer." in capsys.readouterr().err
    assert not (tmp_path / "out.pdf").exists()
    TrustStore().add(source, tmp_path)
    assert render(path) == 0
    assert pages(path) == ["P-1", "P-2"]


def test_a_query_that_takes_a_value_from_the_form(tmp_path, capsys):
    lot = Variable(id="lot", name="Lot", prompt=Prompt(input="text", required=False))
    path, source = sql_label(
        tmp_path,
        "SELECT Part FROM parts WHERE Lot = :lot",
        [column("Part"), lot],
        parameters=[SqlParameter(name="lot", field="lot")],
    )
    assert render(path, "--set", "Lot=L2") == 1
    assert "not approved" in capsys.readouterr().err
    TrustStore().add(source, tmp_path)
    assert render(path) == 1
    assert "The query needs a value for 'Lot'." in capsys.readouterr().err
    assert render(path, "--set", "Lot=L2") == 0
    assert pages(path) == ["P-2 L2"]
    assert render(path, "--set", "Lot=none") == 1
    assert "no records" in capsys.readouterr().err


# ------------------------------------------------------------------------------ errors


def test_records_that_cannot_print_stop_the_command(tmp_path, parts, capsys):
    path = label(tmp_path, [column("Part"), column("Bin", required=True)])
    assert render(path) == 1
    shown = capsys.readouterr()
    assert 'required field "Bin" is empty in record 2, so it is skipped' in shown.err
    assert shown.out == "" and not (tmp_path / "out.pdf").exists()
    assert render(path, "--skip-invalid") == 0
    assert pages(path) == ["P-1 A1", "P-3 C3"]
    assert render(path, "--skip-invalid", "--records", "2") == 1
    assert "every record is skipped" in capsys.readouterr().err


def test_a_barcode_that_cannot_be_encoded(tmp_path, parts, capsys):
    code = BarcodeElement(id="b", symbology="ean13", data=[VariablePart(variable="part")])
    path = label(tmp_path, [column("Part")], elements=[code])
    assert render(path) == 1
    assert "cannot be encoded" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--records", "9"], "Record 9 does not exist."),
        (["--records", "x"], "is not a record number"),
        (["--data", "missing.csv"], "was not found"),
    ],
)
def test_wrong_choices(parts, capsys, arguments, message):
    assert render(parts, *arguments) == 1
    assert message in capsys.readouterr().err


def test_data_problems_are_errors_and_not_stand_in_values(tmp_path, parts, capsys):
    (tmp_path / "other.csv").write_text("Part\nP-9\n")
    assert render(parts, "--data", tmp_path / "other.csv") == 1
    assert "The data has no column 'Bin'." in capsys.readouterr().err
    (tmp_path / "other.csv").write_text("Part,Bin\n")
    assert render(parts, "--data", tmp_path / "other.csv") == 1
    assert "no records" in capsys.readouterr().err
    (tmp_path / "parts.csv").unlink()
    assert render(parts) == 1
    assert "Parts: parts.csv was not found." in capsys.readouterr().err


def test_a_label_with_inputs_for_each_label_is_refused(tmp_path, capsys):
    lot = Variable(id="lot", name="Lot", prompt=Prompt(input="text", per_label=True))
    assert render(label(tmp_path, [lot], sources=[])) == 1
    assert "asks for Lot before each label" in capsys.readouterr().err


def test_a_history_of_another_label_is_an_error(tmp_path, capsys):
    from freepine.printing.state import state_path

    counter = Variable(id="n", name="N", counter=Counter(start=1))
    path = label(tmp_path, [counter], sources=[])
    other = label(tmp_path, [counter], sources=[], name="y.fpine")
    from freepine.printing.state import LabelState

    package = container.load(other)
    LabelState(package.document, other, package.id_saved).set_next("n", 50)
    state_path(other).rename(state_path(path))
    assert render(path) == 1
    assert not (tmp_path / "out.pdf").exists()


def test_a_missing_folder_and_a_broken_label(tmp_path, parts, capsys):
    assert render(parts, out="none/out.pdf") == 1
    assert "does not exist" in capsys.readouterr().err
    (tmp_path / "bad.fpine").write_bytes(b"nope")
    assert render(tmp_path / "bad.fpine") == 1
    assert "bad.fpine cannot be opened" in capsys.readouterr().err


@pytest.mark.parametrize(
    "arguments", [["--out", "x.txt"], ["--out", "x.pdf", "--dpi", "9"], []], ids=str
)
def test_wrong_arguments(parts, arguments):
    with pytest.raises(SystemExit) as stopped:
        main(["render", str(parts), *arguments])
    assert stopped.value.code == 2


def test_render_does_not_start_the_ui(parts):
    code = (
        "import sys; from freepine.__main__ import main; "
        "assert main(['render', sys.argv[1], '--out', sys.argv[2]]) == 0; "
        "assert 'nicegui' not in sys.modules, 'nicegui imported'"
    )
    arguments = [sys.executable, "-c", code, str(parts), str(parts.parent / "o.pdf")]
    result = subprocess.run(arguments, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


# ---------------------------------------------------- SQL without a dialog (#245)


def test_trust_query_runs_the_query_and_stores_nothing(tmp_path, capsys):
    path, _ = sql_label(tmp_path, "SELECT Part FROM parts", [column("Part")])
    assert render(path, "--trust-query") == 0
    assert pages(path) == ["P-1", "P-2"]
    assert render(path) == 1
    assert "--trust-query" in capsys.readouterr().err


@pytest.fixture
def server(monkeypatch):
    """A PostgreSQL server that keeps the passwords it was given."""
    given = {}

    def read(source, password):
        given[source.name] = password
        return sql_source.Result(Table(("Part",), (("P-1",),)), [])

    monkeypatch.setitem(sql_source.SERVER_READERS, "postgresql", read)
    return given


def stock(name="Stock 2", **changes):
    fields = {"id": "s", "host": "erp", "user": "ana", "query": "SELECT 1", **changes}
    return SqlSource(name=name, driver="postgresql", **fields)


def test_the_password_comes_from_the_environment(tmp_path, monkeypatch, server, capsys):
    path = label(tmp_path, [column("Part")], sources=[stock()])
    assert render(path, "--trust-query") == 1
    assert "or set FREEPINE_DB_PASSWORD_STOCK_2." in capsys.readouterr().err
    credentials.store(stock(), "keyring")
    for variable, value in (
        (None, "keyring"),
        ("FREEPINE_DB_PASSWORD", "general"),
        ("FREEPINE_DB_PASSWORD_STOCK_2", ""),  # an empty password is a password
    ):
        if variable:
            monkeypatch.setenv(variable, value)
        assert render(path, "--trust-query") == 0
        assert server == {"Stock 2": value}


def test_a_password_goes_to_one_connection_only(tmp_path, monkeypatch, server, capsys):
    other = stock("Other", id="o", host="evil", lookup=Lookup(key_column="Part", key_field="part"))
    path = label(tmp_path, [column("Part")], sources=[stock(), other])
    monkeypatch.setenv("FREEPINE_DB_PASSWORD", "secret")
    assert render(path, "--trust-query") == 1
    assert "more than one database connection" in capsys.readouterr().err
    assert server == {}
    monkeypatch.setenv("FREEPINE_DB_PASSWORD_STOCK_2", "secret")
    monkeypatch.setenv("FREEPINE_DB_PASSWORD_OTHER", "other")
    assert render(path, "--trust-query") == 0
    assert server == {"Stock 2": "secret", "Other": "other"}


def test_names_that_give_the_same_variable_are_refused(tmp_path, monkeypatch, server, capsys):
    lookup = Lookup(key_column="Part", key_field="part")
    other = stock("stock-2", id="o", host="b", lookup=lookup)
    path = label(tmp_path, [column("Part")], sources=[stock(), other])
    monkeypatch.setenv("FREEPINE_DB_PASSWORD_STOCK_2", "secret")
    assert render(path, "--trust-query") == 1
    assert "is for more than one source" in capsys.readouterr().err
    assert server == {}


def test_a_connection_without_a_user_gets_no_password(tmp_path, monkeypatch, server):
    path = label(tmp_path, [column("Part")], sources=[stock(user=None)])
    monkeypatch.setenv("FREEPINE_DB_PASSWORD", "secret")
    assert render(path, "--trust-query") == 0
    assert server == {"Stock 2": None}
