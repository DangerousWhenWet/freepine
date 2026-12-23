"""#125, ADR-0052: read a sheet of an Excel file."""

import zipfile
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference

from freepine.data import excel_source
from freepine.data.csv_source import SourceUnavailable
from freepine.data.excel_source import Sheet, read, sheets


def save(path, rows, formats=None, title="Parts"):
    book = Workbook()
    sheet = book.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    for cell, number_format in (formats or {}).items():
        sheet[cell].number_format = number_format
    book.save(path)
    return path


def rewrite(path, change, name="xl/worksheets/sheet1.xml"):
    """Change the XML of the file, for what openpyxl cannot write."""
    with zipfile.ZipFile(path) as archive:
        parts = {n: archive.read(n) for n in archive.namelist()}
    before = parts[name].decode()
    parts[name] = change(before).encode()
    assert parts[name] != before.encode()
    with zipfile.ZipFile(path, "w") as archive:
        for n, data in parts.items():
            archive.writestr(n, data)


def test_a_cell_gives_its_text_and_its_value(tmp_path):
    rows = [["Part", "Price", "Made", "Code"], [42, 1234.5, date(2026, 3, 5), "0042"]]
    formats = {"A2": "0000", "B2": '"$"#,##0.00', "C2": "dd/mm/yyyy"}
    result = read(save(tmp_path / "p.xlsx", rows, formats), "Parts")
    assert result.table.columns == ("Part", "Price", "Made", "Code")
    assert result.table.rows == (("0042", "$1,234.50", "05/03/2026", "0042"),)
    assert result.table.typed == {
        (0, 0): Decimal(42),
        (0, 1): Decimal("1234.5"),
        (0, 2): datetime(2026, 3, 5),
    }
    assert result.warnings == () and result.automatic_dates == ()


def test_an_automatic_date_is_reported(tmp_path):
    rows = [["Made"], [date(2026, 3, 5)]]
    result = read(save(tmp_path / "p.xlsx", rows, {"A2": "mm-dd-yy"}), "Parts")
    assert result.table.rows == (("2026-03-05",),)
    assert result.automatic_dates == ("Made",)


def test_an_error_is_not_an_empty_cell(tmp_path):
    table = read(save(tmp_path / "p.xlsx", [["A", "B"], ["x", "#N/A"], ["#REF!", None]]), "Parts")
    assert table.table.rows == (("x", ""), ("", ""))
    assert table.table.errors == {(0, 1): "#N/A", (1, 0): "#REF!"}


def test_empty_rows_and_columns_around_the_table(tmp_path):
    rows = [[], [None, None, "A", "B"], [], [None, None, 1, None], [None, None, None, 2.5]]
    path = save(tmp_path / "p.xlsx", rows, {"D5": "0.00"})
    table = read(path, "Parts").table
    assert table.columns == ("A", "B")
    assert table.rows == (("1", ""), ("", "2.50"))
    assert table.typed == {(1, 1): Decimal("2.5")}
    assert read(path, "Parts", has_header=False).table.rows[0] == ("A", "B")


def test_an_unknown_format_gives_the_plain_value_and_a_warning(tmp_path):
    result = read(save(tmp_path / "p.xlsx", [["Size"], [0.5]], {"A2": "# ?/?"}), "Parts")
    assert result.table.rows == (("0.5",),)
    assert "'Size' has the number format # ?/?" in result.warnings[0]


def test_formulas(tmp_path):
    path = save(tmp_path / "p.xlsx", [["A", "B"], [2, "=A2*2"]])
    result = read(path, "Parts")
    assert result.table.rows == (("2", ""),)
    assert "B2 has a formula without a saved result" in result.warnings[0]
    rewrite(path, lambda xml: xml.replace("<f>A2*2</f><v />", "<f>A2*2</f><v>4</v>"))
    result = read(path, "Parts")
    assert result.table.rows == (("2", "4"),) and result.warnings == ()


def test_a_wrong_size_in_the_file_does_not_hide_rows(tmp_path):
    path = save(tmp_path / "p.xlsx", [["A", "B"], [1, 2], [3, 4]])
    rewrite(path, lambda xml: xml.replace('<dimension ref="A1:B3" />', '<dimension ref="A1" />'))
    assert read(path, "Parts").table.rows == (("1", "2"), ("3", "4"))


def test_sheets(tmp_path):
    book = Workbook()
    book.active.title = "Parts"
    book.create_sheet("Old").sheet_state = "hidden"
    chart = BarChart()
    chart.add_data(Reference(book.active, min_col=1, min_row=1))
    book.create_chartsheet("Chart").add_chart(chart)
    book.save(tmp_path / "p.xlsx")
    assert sheets(tmp_path / "p.xlsx") == [Sheet("Parts"), Sheet("Old", hidden=True)]
    assert read(tmp_path / "p.xlsx", "Parts").table.rows == ()
    with pytest.raises(SourceUnavailable, match="has no sheet 'New'"):
        read(tmp_path / "p.xlsx", "New")


def test_files_that_are_not_xlsx(tmp_path):
    for name, data, message in [
        ("a.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 99, "or has a password"),
        ("b.xlsx", b"PK\x03\x04 no", "not a valid Excel file"),
        ("c.xlsx", b"", "not a valid Excel file"),
    ]:
        (tmp_path / name).write_bytes(data)
        with pytest.raises(SourceUnavailable, match=message):
            sheets(tmp_path / name)
    with zipfile.ZipFile(tmp_path / "d.ods", "w") as archive:
        archive.writestr("content.xml", "<x/>")
    with pytest.raises(SourceUnavailable, match=r"Save it as \.xlsx"):
        sheets(tmp_path / "d.ods")
    with pytest.raises(SourceUnavailable, match="cannot be read"):
        sheets(tmp_path / "missing.xlsx")


def test_damaged_and_hostile_xml(tmp_path):
    path = save(tmp_path / "p.xlsx", [["A"], ["x"]])
    rewrite(path, lambda xml: xml.replace("</sheetData>", ""))
    with pytest.raises(SourceUnavailable, match=r"p\.xlsx"):
        read(path, "Parts")
    path = save(tmp_path / "q.xlsx", [["A"], ["x"]])
    levels = "".join(f'<!ENTITY e{n} "{f"&e{n - 1};" * 10}">' for n in range(1, 10))
    doctype = f'<!DOCTYPE x [<!ENTITY e0 "aaaaaaaaaa">{levels}]>'
    rewrite(path, lambda xml: doctype + xml.replace("<sheetData>", "<sheetData><!-- -->&e9;"))
    with pytest.raises(SourceUnavailable, match=r"q\.xlsx"):
        read(path, "Parts")


def test_limits_refuse_the_file_and_never_cut_it(tmp_path, monkeypatch):
    path = save(tmp_path / "p.xlsx", [["A", "B"], [1, 2], [3, 4]])
    monkeypatch.setattr(excel_source, "MAX_ROWS", 2)
    assert len(read(path, "Parts").table.rows) == 2
    with pytest.raises(SourceUnavailable, match="more than 2 records"):
        read(path, "Parts", has_header=False)
    monkeypatch.setattr(excel_source, "MAX_COLUMNS", 1)
    with pytest.raises(SourceUnavailable, match="more than 1 columns"):
        read(path, "Parts")
    monkeypatch.setattr(excel_source, "MAX_BYTES", path.stat().st_size + 1)
    with pytest.raises(SourceUnavailable, match="too large"):
        read(path, "Parts")
