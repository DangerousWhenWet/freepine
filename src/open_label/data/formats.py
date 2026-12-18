"""Value formats of fields (ADR-0027). A value that does not fit its format is kept as
it is."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from open_label.document.model import (
    DATE_PATTERNS,
    DateFormat,
    NumberFormat,
    TextFormat,
    ValueFormat,
)


def number(text: str) -> Decimal | None:
    """The number in `text`: `1234.5`, `-12`, or `1234,5` with a decimal comma. None
    when the text is not a finite number."""
    text = text.strip().replace("\u2212", "-")
    if "," in text and "." not in text and text.count(",") == 1:
        text = text.replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def iso_date(text: str) -> date | None:
    """The date of an ISO date, optionally with a time. None for other text."""
    text = text.strip()
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def format_number(value: Decimal, decimals: int, thousands: str) -> str:
    rounded = value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    text = f"{rounded:,.{decimals}f}"  # 1,234.50
    mark = "," if thousands == "." else "."
    return text.replace(",", "\0").replace(".", mark).replace("\0", thousands)


TIME_PATTERN = "%H:%M"


def clock_text(clock: str, value_format: ValueFormat | None, now: datetime) -> str:
    """The text of a print date or print time field."""
    if clock == "time":
        return now.strftime(TIME_PATTERN)
    pattern = value_format.pattern if isinstance(value_format, DateFormat) else "yyyy-mm-dd"
    return now.strftime(DATE_PATTERNS[pattern])


def apply(value_format: ValueFormat | None, text: str) -> str:
    """The text of a value in its format."""
    if value_format is None:
        return text
    if isinstance(value_format, TextFormat):
        if value_format.case == "upper":
            return text.upper()
        if value_format.case == "lower":
            return text.lower()
        return text
    if isinstance(value_format, NumberFormat):
        found = number(text)
        if found is None:
            return text
        return format_number(found, value_format.decimals, value_format.thousands)
    if isinstance(value_format, DateFormat):
        found_date = iso_date(text)
        if found_date is None:
            return text
        return found_date.strftime(DATE_PATTERNS[value_format.pattern])
    raise TypeError(value_format)
