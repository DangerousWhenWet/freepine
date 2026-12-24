"""ADR-0052: a value in an Excel number format. LibreOffice shows the same texts for these
cells (compared on 2026-12-23), except `#.##`, which follows Excel."""

from datetime import date, datetime, time, timedelta

import pytest

from freepine.data.number_formats import is_automatic, plain, shown

MOMENT = datetime(2026, 3, 5, 14, 5, 9)


@pytest.mark.parametrize(
    ("value", "number_format", "text"),
    [
        (42, "General", "42"),
        (42.0, "General", "42"),
        (0.1 + 0.2, "General", "0.3"),
        (1234567890123456, None, "1234567890123456"),
        (42, "0000", "0042"),
        (12345, "0000", "12345"),
        (3.14159, "0.00", "3.14"),
        (2.345, "0.00", "2.35"),  # a half goes up, as in Excel
        (1234567.891, "#,##0.00", "1,234,567.89"),
        (0.125, "0.0%", "12.5%"),
        (1234.5, '"$"#,##0.00', "$1,234.50"),
        (-1234.5, "$#,##0.00;[Red]-$#,##0.00", "-$1,234.50"),
        (-1234.5, "#,##0.00_);(#,##0.00)", "(1,234.50)"),
        (1234.5, '_($* #,##0.00_);_($* (#,##0.00);_($* "-"??_);_(@_)', "$1,234.50"),
        (0, '_($* #,##0.00_);_($* (#,##0.00);_($* "-"??_);_(@_)', "$-"),
        (1234.5, "[$€-407] #,##0.00", "€ 1,234.50"),
        (1234.5, "#,##0.00 [$€-1]", "1,234.50 €"),
        (5, '0" kg"', "5 kg"),
        (5, 'General" pcs"', "5 pcs"),
        (7, '"PN-"00000', "PN-00007"),
        (5551234567, "(000) 000-0000", "(555) 123-4567"),
        (1234567, "#,##0,", "1,235"),
        (1234567, '0.0,,"M"', "1.2M"),
        (0, '0;-0;"none"', "none"),
        (0, "#", ""),
        (1.5, "0.0#", "1.5"),
        (42, "#.##", "42."),
        (-0.001, "0.00", "0.00"),  # no "-0.00"
        (-5, "0", "-5"),
        (42, "@", "42"),
        ("0042", "0000", "0042"),
        ("x", '0;-0;0;"<"@">"', "<x>"),
        (True, "0", "TRUE"),
    ],
)
def test_numbers_and_texts(value, number_format, text):
    assert shown(value, number_format) == text


@pytest.mark.parametrize(
    ("number_format", "text"),
    [
        ("yyyy-mm-dd", "2026-03-05"),
        ("m/d/yyyy", "3/5/2026"),
        ("dd-mmm-yyyy", "05-Mar-2026"),
        ("[$-409]d mmmm yyyy", "5 March 2026"),
        ("dddd, d.m.yy", "Thursday, 5.3.26"),
        ("hh:mm:ss", "14:05:09"),
        ("h:mm AM/PM", "2:05 PM"),
        ("mm:ss", "05:09"),  # minutes, not months
        ('"exp "mm/yy', "exp 03/26"),
    ],
)
def test_dates(number_format, text):
    assert shown(MOMENT, number_format) == text


def test_times_and_durations():
    assert shown(time(9, 5), "h:mm") == "9:05"
    assert shown(timedelta(hours=30, minutes=7), "[h]:mm") == "30:07"
    assert shown(time(9, 5), "yyyy") is None  # it has no date
    assert plain(timedelta(hours=-1, minutes=-30)) == "-1:30"


def test_an_automatic_date_is_the_same_on_every_computer():
    assert shown(MOMENT, "mm-dd-yy") == "2026-03-05"  # Excel's short date
    assert shown(MOMENT, "m/d/yy h:mm") == "2026-03-05 14:05"
    assert shown(date(2026, 3, 5), "[$-F800]dddd, mmmm dd, yyyy") == "2026-03-05"
    assert shown(MOMENT, "[$-F400]h:mm:ss AM/PM") == "14:05:09"
    assert is_automatic("mm-dd-yy") and not is_automatic("yyyy-mm-dd")


@pytest.mark.parametrize("number_format", ["# ?/?", "0.00E+00", "[>100]0;0.0", '"open', "0 q"])
def test_unknown_formats(number_format):
    assert shown(1.5, number_format) is None


def test_month_names_in_another_language_are_unknown():
    assert shown(MOMENT, "[$-407]d. mmmm yyyy") is None
    assert shown(MOMENT, "[$-407]dd.mm.yyyy") == "05.03.2026"
