"""Read a sheet of an Excel file (ADR-0052). A cell gives the text that Excel shows, and
the value behind it for expressions, quantities and the format of a field."""

from __future__ import annotations

import io
import os
import re
import warnings
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from freepine.data import number_formats
from freepine.data.csv_source import SourceUnavailable, Table, column_names
from freepine.expressions import Val

MAX_BYTES = 256 * 1024**2  # of the file, and of its content after decompression
MAX_ROWS = 100_000
MAX_COLUMNS = 1_000
SUFFIXES = (".xlsx", ".xlsm")
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # an .xls file, or any Excel file with a password


@dataclass(frozen=True)
class Sheet:
    name: str
    hidden: bool = False


@dataclass(frozen=True)
class Result:
    table: Table
    warnings: tuple[str, ...] = ()
    automatic_dates: tuple[str, ...] = ()  # columns whose dates have no fixed format


def sheets(file: str | os.PathLike) -> list[Sheet]:
    """The sheets of a workbook, in order. Sheets with only a chart are left out."""
    with _Workbook(file) as book:
        return [Sheet(s.title, s.sheet_state != "visible") for s in book.worksheets]


def read(file: str | os.PathLike, sheet: str, has_header: bool = True) -> Result:
    """Read one sheet. Empty rows are left out, as for CSV."""
    name = Path(file).name
    with _Workbook(file) as book:
        found = next((s for s in book.worksheets if s.title == sheet), None)
        if found is None:
            raise SourceUnavailable(f"{name} has no sheet {sheet!r}.")
        found.reset_dimensions()  # some programs write a wrong size of the sheet
        reader = _Reader(name)
        for row in found.iter_rows():
            reader.add(row)
    result = reader.result(has_header)
    if reader.blank:  # a formula without a saved result looks like an empty cell
        cell = _uncalculated(file, sheet, reader.blank)
        if cell:
            note = (
                f"{cell} has a formula without a saved result, so it is empty here. Open and "
                "save the file in Excel to correct it. Other cells can have the same problem."
            )
            result = Result(result.table, (*result.warnings, note), result.automatic_dates)
    return result


class _Workbook:
    """A workbook open for reading. The file itself is closed at once, so that Excel can
    save it."""

    def __init__(self, file: str | os.PathLike, formulas: bool = False) -> None:
        self.path = Path(file)
        self.formulas = formulas

    def __enter__(self):
        from openpyxl import load_workbook

        name = self.path.name
        data = self._bytes()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                size = sum(i.file_size for i in entries)
                names = {i.filename for i in entries}
        except (zipfile.BadZipFile, ValueError) as error:
            raise SourceUnavailable(f"{name} is not a valid Excel file.") from error
        if "xl/workbook.xml" not in names and "content.xml" in names:
            raise SourceUnavailable(f"{name} is not an Excel file. Save it as .xlsx.")
        if size > MAX_BYTES:
            raise SourceUnavailable(
                f"{name} is too large: it has more than {MAX_BYTES // 1024**2} MB of data."
            )
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # parts that openpyxl does not keep
                self.book = load_workbook(
                    io.BytesIO(data), read_only=True, data_only=not self.formulas
                )
        except Exception as error:  # openpyxl has no error class of its own
            raise SourceUnavailable(f"{name} is not a valid Excel file.") from error
        return self.book

    def __exit__(self, kind, error, trace) -> None:
        self.book.close()
        if error is not None and isinstance(error, Exception):
            if isinstance(error, SourceUnavailable):
                return
            raise SourceUnavailable(f"{self.path.name} cannot be read: it is damaged.") from error

    def _bytes(self) -> bytes:
        name = self.path.name
        try:
            size = os.path.getsize(self.path)
            if size > MAX_BYTES:
                raise SourceUnavailable(f"{name} is too large ({size} bytes).")
            data = self.path.read_bytes()
        except OSError as error:
            raise SourceUnavailable(f"{name} cannot be read: {error.strerror}") from error
        if data.startswith(_OLE):
            raise SourceUnavailable(
                f"{name} is an old Excel file or has a password. Save it as .xlsx without a "
                "password."
            )
        return data


class _Reader:
    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: list[list[str]] = []
        self.typed: dict[tuple[int, int], Val] = {}
        self.errors: dict[tuple[int, int], str] = {}
        self.unknown: dict[int, str] = {}  # column: a number format that is not known
        self.automatic: set[int] = set()
        self.blank: set[tuple[int, int]] = set()  # cells in the file without a value
        self.width = 0

    def add(self, cells) -> None:
        at = len(self.rows)
        texts: list[str] = []
        for column, cell in enumerate(cells):
            value = cell.value
            if value is None:
                texts.append("")
                if getattr(cell, "row", None):  # not a gap between cells
                    self.blank.add((cell.row, cell.column))
                continue
            if column >= MAX_COLUMNS:
                raise SourceUnavailable(f"{self.name} has more than {MAX_COLUMNS:,} columns.")
            if cell.data_type == "e":
                self.errors[at, column] = str(value)
                texts.append("")
                continue
            texts.append(self._text(at, column, value, cell.number_format))
        if not any(texts) and not any((at, c) in self.errors for c in range(len(texts))):
            return
        if at > MAX_ROWS:  # one more than the records, for the header
            raise SourceUnavailable(f"{self.name} has more than {MAX_ROWS:,} records.")
        while texts and not texts[-1] and (at, len(texts) - 1) not in self.errors:
            texts.pop()
        self.width = max(self.width, len(texts))
        self.rows.append(texts)

    def _text(self, row: int, column: int, value, number_format: str) -> str:
        text = number_formats.shown(value, number_format)
        if text is None:
            self.unknown.setdefault(column, number_format)
            text = number_formats.plain(value)
        if isinstance(value, (date, time)) and number_formats.is_automatic(number_format):
            self.automatic.add(column)
        typed = _typed(value)
        # "0042" stays a text in expressions, as from a CSV file: number() gives 42
        if typed is not None and not (isinstance(typed, Decimal) and _same(text, typed)):
            self.typed[row, column] = typed
        return text

    def _first_column(self) -> int:
        """The empty columns to the left of the table are not part of it."""
        used = [next((c for c, text in enumerate(row) if text), self.width) for row in self.rows]
        return min([*used, *(c for _, c in self.errors)], default=0)

    def result(self, has_header: bool) -> Result:
        header = self.rows[0] if has_header and self.rows else None
        skip = 1 if header is not None else 0
        if len(self.rows) - skip > MAX_ROWS:
            raise SourceUnavailable(f"{self.name} has more than {MAX_ROWS:,} records.")
        left = self._first_column()
        columns = column_names(header[left:] if header else None, self.width - left)
        rows = tuple(tuple(r[left:] + [""] * (self.width - len(r))) for r in self.rows[skip:])
        table = Table(
            columns,
            rows,
            {(r - skip, c - left): v for (r, c), v in self.typed.items() if r >= skip},
            {(r - skip, c - left): v for (r, c), v in self.errors.items() if r >= skip},
        )
        notes = tuple(
            f"{columns[c - left]!r} has the number format {f}, which Freepine does not know. "
            "The plain value is used."
            for c, f in sorted(self.unknown.items())
        )
        return Result(table, notes, tuple(columns[c - left] for c in sorted(self.automatic)))


def _same(text: str, number: Decimal) -> bool:
    return re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", text) is not None and Decimal(text) == number


def _typed(value) -> Val | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return number_formats.to_decimal(value)
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return None  # a text, or a time or duration, which expressions use as text


def _uncalculated(file: str | os.PathLike, sheet: str, blank: set[tuple[int, int]]) -> str | None:
    """The first of the empty cells that has a formula, for example "B12"."""
    with _Workbook(file, formulas=True) as book:
        found = book[sheet]
        found.reset_dimensions()
        for row in found.iter_rows():
            for cell in row:
                if cell.data_type == "f" and (cell.row, cell.column) in blank:
                    return cell.coordinate
    return None
