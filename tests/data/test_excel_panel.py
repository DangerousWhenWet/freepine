"""#125, ADR-0052: an Excel sheet as the source of a label."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from nicegui.testing import user_simulation
from openpyxl import Workbook

from freepine import app, files
from freepine.data.dataset import DataSet
from freepine.data.formats import apply
from freepine.document.model import (
    DateFormat,
    Expression,
    LabelDocument,
    Lookup,
    Media,
    NumberFormat,
    Variable,
    XlsxSource,
)
from freepine.document.serialize import from_json, to_json
from freepine.printing.planner import _data_reasons, read_quantity

HEADER = ["Part", "Price", "Made", "Count", "Bin"]
FORMATS = {"A": "0000", "B": '"$"#,##0.00', "C": "mm-dd-yy", "D": '0" pcs"'}


def workbook(path, *extra):
    book = Workbook()
    sheet = book.active
    sheet.title = "Parts"
    sheet.append(HEADER)
    sheet.append([42, 1234.5, date(2026, 3, 5), 3, "A1"])
    sheet.append([7, 2, date(2026, 12, 23), 1, "#N/A"])
    for column, number_format in FORMATS.items():
        for row in (2, 3):
            sheet[f"{column}{row}"].number_format = number_format
    for name in extra:
        book.create_sheet(name).append(["Other"])
        book[name].append([name])
    book.save(path)
    return path


def column(name, **settings):
    return Variable(id=name.lower(), name=name, source="s", column=name, **settings)


def label(*variables, **source):
    return LabelDocument(
        media=Media(kind="tape", width=60, height=12),
        sources=[XlsxSource(id="s", name="Parts", path="p.xlsx", sheet="Parts", **source)],
        variables=list(variables) or [column(n) for n in HEADER],
    )


def dataset(tmp_path, document) -> DataSet:
    data = DataSet(document, tmp_path)
    data.refresh()
    return data


def test_the_source_is_stored():
    document = label()
    assert from_json(to_json(document)) == document


def test_a_label_shows_what_excel_shows(tmp_path):
    workbook(tmp_path / "p.xlsx")
    data = dataset(tmp_path, label())
    assert data.records() == 2
    values = data.values(0)
    texts = {k: v.text for k, v in values.items()}
    assert texts == {
        "part": "0042",
        "price": "$1,234.50",
        "made": "2026-03-05",
        "count": "3 pcs",
        "bin": "A1",
    }
    assert values["price"].typed == Decimal("1234.5")
    assert values["made"].typed == datetime(2026, 3, 5)
    assert values["part"].typed is None  # a code: a text in expressions


def test_a_field_format_applies_to_the_value(tmp_path):
    workbook(tmp_path / "p.xlsx")
    document = label(
        column("Price", format=NumberFormat(decimals=1, thousands=".")),
        column("Made", format=DateFormat(pattern="mm/dd/yyyy")),
    )
    values = dataset(tmp_path, document).values(0)
    assert (values["price"].text, values["made"].text) == ("1.234,5", "03/05/2026")


def test_expressions_and_quantities_use_the_value(tmp_path):
    workbook(tmp_path / "p.xlsx")
    total = Expression(text="price * count", refs={"price": "price", "count": "count"})
    code = Expression(text="part + '-x'", refs={"part": "part"})
    document = label(
        *(column(n) for n in HEADER),
        Variable(id="total", name="Total", expression=total),
        Variable(id="code", name="Code", expression=code),
    )
    values = dataset(tmp_path, document).values(0)
    assert (values["total"].text, values["code"].text) == ("3703.5", "0042-x")
    assert read_quantity(values["count"], column("Count")) == (3, None)


def test_an_error_is_missing_data(tmp_path):
    workbook(tmp_path / "p.xlsx")
    values = dataset(tmp_path, label()).values(1)
    (reason,) = _data_reasons(values, ["bin"], {"bin": "Bin"})
    assert reason.message == '"Bin" is empty: the cell has the error #N/A.'


def test_a_lookup_compares_the_shown_text(tmp_path):
    workbook(tmp_path / "p.xlsx")
    key = Variable(id="scan", name="Scan", provisional="0007")
    lookup = Lookup(key_column="Part", key_field="scan")
    values = dataset(tmp_path, label(key, column("Price"), lookup=lookup)).values(0)
    assert values["price"].text == "$2.00"


def test_a_new_lookup_key_does_not_read_the_file_again(tmp_path):
    path = workbook(tmp_path / "p.xlsx")
    document = label()
    data = dataset(tmp_path, document)
    path.unlink()
    document.sources[0].lookup = Lookup(key_column="Part")
    data.sync()
    assert data.record_count("s") == 2
    document.sources[0].sheet = "Other"
    data.sync()
    assert "was not found" in data.sources["s"].problem


# ---------------------------------------------------------------------- the Data panel


@pytest.fixture
def pick(tmp_path, monkeypatch):
    chosen = []

    async def ask(kind, suggested):
        assert kind == "data"
        return chosen.pop(0)

    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(ask))
    app.set_document(None)
    yield chosen
    app.set_document(None)


async def test_link_a_file_with_one_sheet(tmp_path, pick):
    pick.append(workbook(tmp_path / "p.xlsx"))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        user.find(marker="link-file").click()
        await user.should_see("2 records")
        (source,) = app._current_session().document.sources
        assert (source.name, source.sheet) == ("p", "Parts")
        user.find(marker="undo").click()
        await user.should_see("No data source.")


async def test_choose_a_sheet_and_change_it(tmp_path, pick):
    pick.append(workbook(tmp_path / "p.xlsx", "Old"))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        user.find(marker="link-file").click()
        await user.should_see(marker="sheet-dialog")
        user.find(marker="sheet-ok").click()
        await user.should_see("2 records")
        user.find(marker="source-0-sheet").click()
        await user.should_see(marker="sheet-dialog")
        (choice,) = user.find(marker="sheet-choice").elements
        assert choice.value == "Parts"
        choice.value = "Old"
        user.find(marker="sheet-ok").click()
        await user.should_see("1 record")
        assert app._current_session().document.sources[0].sheet == "Old"


async def test_a_file_that_cannot_be_read(tmp_path, pick):
    old = tmp_path / "old.xls"
    old.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 99)
    pick.append(old)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        user.find(marker="link-file").click()
        await user.should_see("old.xls is an old Excel file or has a password.")
        assert app._current_session().document.sources == []


# ------------------------------------------------------------------------- date formats


@pytest.mark.parametrize(
    ("pattern", "text"),
    [
        ("dd/mm/yyyy", "05/03/2026"),
        ("dd mmm yyyy", "05 Mar 2026"),
        ("exp %-d.%-m.%y", "exp 5.3.26"),
    ],
)
def test_date_patterns(tmp_path, pattern, text):
    workbook(tmp_path / "p.xlsx")
    document = label(column("Made", format=DateFormat(pattern=pattern)))
    assert from_json(to_json(document)) == document
    assert dataset(tmp_path, document).values(0)["made"].text == text
    assert apply(DateFormat(pattern=pattern), "2026-03-05") == text  # also from CSV and SQL


def test_a_custom_pattern_can_show_the_time():
    assert apply(DateFormat(pattern="%d.%m. %H:%M"), "2026-03-05T14:05") == "05.03. 14:05"


@pytest.mark.parametrize("pattern", ["", "yyyy", "%Q", "%d %", "%d" * 60])
def test_wrong_patterns_are_refused(pattern):
    with pytest.raises(ValueError, match="pattern"):
        DateFormat(pattern=pattern)


async def test_a_field_of_automatic_dates_asks_for_a_format(tmp_path, pick):
    pick.append(workbook(tmp_path / "p.xlsx"))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-data").click()
        user.find(marker="link-file").click()
        await user.should_see("2 records")
        panel = app._current_session()
        source = panel.document.sources[0]
        user.find(marker="add-field").click()
        user.find(marker="add-field-Made").click()
        await user.should_see(marker="field-0-pattern")
        await user.should_see("Excel shows these dates differently on each computer.")
        (choice,) = user.find(marker="field-0-pattern").elements
        assert choice.value == "yyyy-mm-dd"
        choice.value = "dd/mm/yyyy"
        await user.should_not_see(marker="field-0-custom")
        choice.value = "custom"
        await user.should_see(marker="field-0-custom")
        (custom,) = user.find(marker="field-0-custom").elements
        assert custom.value == "%d/%m/%Y"  # it starts from the preset
        user.find(marker="field-0-custom").clear().type("%b %Y").trigger("blur")
        await user.should_see(marker="field-0-custom")
        made = panel.document.variables[0]
        assert (made.format.pattern, panel.data.values(0)[made.id].text) == ("%b %Y", "Mar 2026")
        user.find(marker="field-0-custom").clear().type("%Q").trigger("blur")
        await user.should_see(marker="field-0-custom")
        assert panel.document.variables[0].format.pattern == "%b %Y"  # refused
        user.find(marker="add-field").click()
        user.find(marker="add-field-Price").click()
        await user.should_see(marker="field-1-format")
        assert panel.document.variables[1].format is None  # As in Excel
        assert source.id == panel.document.variables[1].source
