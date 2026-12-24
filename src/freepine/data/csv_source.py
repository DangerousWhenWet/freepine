"""Read CSV sources. Every value is text: leading zeros and codes stay as they are."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from freepine.document.model import CsvSource
from freepine.expressions import Val

MAX_BYTES = 256 * 1024**2
SNIFF_BYTES = 64 * 1024
DELIMITERS = ",;\t|"
ENCODINGS = ("utf-8", "cp1252", "latin-1")


class SourceUnavailable(Exception):
    """The source cannot be read now. The message is for the user."""


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]  # every row has len(columns) cells
    # Excel cells (ADR-0052), by row and column number. `typed`: the value behind a text
    # that shows it in another form, for example 1234.5 behind "$1,234.50". `errors`: cells
    # with an error such as "#N/A"; their text is empty.
    typed: Mapping[tuple[int, int], Val] = field(default_factory=dict)
    errors: Mapping[tuple[int, int], str] = field(default_factory=dict)

    def value(self, row: int, column: str) -> str:
        return self.rows[row][self.columns.index(column)]


def column_names(header: list[str] | None, width: int) -> tuple[str, ...]:
    names: list[str] = []
    for index in range(width):
        name = header[index].strip() if header and index < len(header) else ""
        name = name or f"Column {index + 1}"
        base, n = name, 2
        while name in names:
            name, n = f"{base} ({n})", n + 1
        names.append(name)
    return tuple(names)


def _decode(data: bytes, encoding: str) -> str:
    if encoding.lower().replace("_", "-") in {"utf-8", "utf8"}:
        encoding = "utf-8-sig"  # Excel writes a byte order mark
    return data.decode(encoding)


def parse(text: str, delimiter: str = ",", has_header: bool = True) -> Table:
    """Parse CSV text into a table. Short rows are padded with empty cells."""
    try:
        records = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if r]
    except csv.Error as error:
        raise SourceUnavailable(f"The CSV data is not valid: {error}") from error
    header = records.pop(0) if has_header and records else None
    width = max([len(header or [])] + [len(r) for r in records])
    columns = column_names(header, width)
    rows = tuple(tuple(r + [""] * (width - len(r))) for r in records)
    return Table(columns, rows)


def read(source: CsvSource, file: str | os.PathLike) -> Table:
    """Read the file of a CSV source with its stored settings."""
    try:
        size = os.path.getsize(file)
        if size > MAX_BYTES:
            raise SourceUnavailable(f"{Path(file).name} is too large ({size} bytes).")
        data = Path(file).read_bytes()
    except OSError as error:
        raise SourceUnavailable(f"{Path(file).name} cannot be read: {error.strerror}") from error
    try:
        text = _decode(data, source.encoding)
    except (UnicodeDecodeError, LookupError) as error:
        raise SourceUnavailable(
            f"{Path(file).name} cannot be decoded as {source.encoding}."
        ) from error
    return parse(text, source.delimiter, source.has_header)


@dataclass(frozen=True)
class Settings:
    encoding: str
    delimiter: str


def detect(file: str | os.PathLike) -> Settings:
    """Guess the encoding and delimiter of a new CSV file."""
    with open(file, "rb") as stream:
        data = stream.read(SNIFF_BYTES + 1)
    cut = len(data) > SNIFF_BYTES
    data = data[:SNIFF_BYTES]
    for encoding in ENCODINGS:
        try:
            text = data.decode("utf-8-sig" if encoding == "utf-8" else encoding)
            break
        except UnicodeDecodeError as error:
            # The sample can end inside a multi-byte character.
            if encoding == "utf-8" and cut and error.reason == "unexpected end of data":
                text = data[: error.start].decode("utf-8-sig")
                break
    try:
        delimiter = csv.Sniffer().sniff(text, delimiters=DELIMITERS).delimiter
    except csv.Error:
        delimiter = ","
    return Settings(encoding, delimiter)
