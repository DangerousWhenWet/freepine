import pytest

from open_label.data.csv_source import SourceUnavailable, detect, parse, read
from open_label.document.model import CsvSource


def source(**kwargs) -> CsvSource:
    return CsvSource(name="t", path="t.csv", **kwargs)


def test_values_stay_text():
    table = parse("PN,Qty\n00042,007\n1E5,3.10\n")
    assert table.columns == ("PN", "Qty")
    assert table.rows == (("00042", "007"), ("1E5", "3.10"))


def test_quoted_fields_with_delimiters_and_newlines():
    table = parse('Name,Note\n"Smith, J","two\nlines"\n')
    assert table.rows == (("Smith, J", "two\nlines"),)


def test_short_rows_are_padded_and_blank_lines_skipped():
    table = parse("A,B,C\n1\n\n1,2,3\n")
    assert table.rows == (("1", "", ""), ("1", "2", "3"))


def test_long_rows_add_columns():
    table = parse("A\n1,2\n")
    assert table.columns == ("A", "Column 2")


def test_missing_and_duplicate_header_names():
    assert parse("PN,,PN,PN\n").columns == ("PN", "Column 2", "PN (2)", "PN (3)")


def test_no_header():
    table = parse("1,2\n3,4\n", has_header=False)
    assert table.columns == ("Column 1", "Column 2")
    assert len(table.rows) == 2


def test_empty_file():
    table = parse("")
    assert table.columns == ()
    assert table.rows == ()


def test_utf8_byte_order_mark_is_removed(tmp_path):
    file = tmp_path / "t.csv"
    file.write_bytes("﻿PN,Größe\n1,2\n".encode())
    assert read(source(), file).columns == ("PN", "Größe")


def test_stored_encoding_is_used(tmp_path):
    file = tmp_path / "t.csv"
    file.write_bytes("Größe\n1\n".encode("cp1252"))
    assert read(source(encoding="cp1252"), file).columns == ("Größe",)
    with pytest.raises(SourceUnavailable, match="cannot be decoded as utf-8"):
        read(source(), file)


def test_unknown_encoding_is_a_problem_not_a_crash(tmp_path):
    file = tmp_path / "t.csv"
    file.write_text("A\n")
    with pytest.raises(SourceUnavailable, match="cannot be decoded"):
        read(source(encoding="no-such-codec"), file)


def test_unreadable_file(tmp_path):
    with pytest.raises(SourceUnavailable, match="cannot be read"):
        read(source(), tmp_path / "missing.csv")


@pytest.mark.parametrize(
    ("content", "encoding", "delimiter"),
    [
        (b"PN,Name\n1,A\n2,B\n", "utf-8", ","),
        ("PN;Name;Größe\n1;A;3\n2;B;4\n".encode(), "utf-8", ";"),
        (b"PN\tName\n1\tA\n2\tB\n", "utf-8", "\t"),
        ("PN;Größe\n1;2\n".encode("cp1252"), "cp1252", ";"),
        (b"PN\n1\n2\n", "utf-8", ","),
    ],
)
def test_detect(tmp_path, content, encoding, delimiter):
    file = tmp_path / "t.csv"
    file.write_bytes(content)
    assert (detect(file).encoding, detect(file).delimiter) == (encoding, delimiter)


def test_detect_accepts_a_character_cut_by_the_sample(tmp_path, monkeypatch):
    from open_label.data import csv_source

    file = tmp_path / "t.csv"
    file.write_bytes("A,B\nä,ö\n".encode())
    monkeypatch.setattr(csv_source, "SNIFF_BYTES", len("A,B\nä,".encode()) + 1)
    assert detect(file).encoding == "utf-8"


def test_detect_does_not_mistake_a_short_cp1252_file_for_utf8(tmp_path):
    file = tmp_path / "t.csv"
    file.write_bytes("A;B\n1;Gr\xf6\xdfe".encode("latin-1"))  # ends in cp1252 "öß"
    assert detect(file).encoding == "cp1252"
