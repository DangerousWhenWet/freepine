"""The text that a cell shows in Excel: a value in its number format (ADR-0052).

`shown` gives None for a number format that Freepine does not know. The caller then uses
`plain` and tells the user.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from functools import lru_cache

CellValue = str | int | float | bool | Decimal | date | datetime | time | timedelta

# Formats that follow the region settings of the computer: the short date and the date with
# time (numbers 14 and 22; openpyxl gives them this text), and the "system" date and time.
AUTOMATIC = ("mm-dd-yy", "m/d/yy h:mm")
_SYSTEM = re.compile(r"\[\$-F[48]00\]", re.IGNORECASE)
_SYSTEM_TIME = re.compile(r"\[\$-F400\]", re.IGNORECASE)
_COLOUR = re.compile(r"(black|blue|cyan|green|magenta|red|white|yellow|color ?\d+)$", re.IGNORECASE)
_ELAPSED = re.compile(r"(h+|m+|s+)$", re.IGNORECASE)
_ENGLISH = {0x09}  # the language part of a locale number
_LITERALS = set("$-+/():!^&'~{}<>= .,")  # characters that need no quotes

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def is_automatic(number_format: str | None) -> bool:
    """A date or time whose look the file does not fix: each computer shows its own."""
    text = number_format or ""
    return text in AUTOMATIC or _SYSTEM.search(text) is not None


def plain(value: CellValue) -> str:
    """The value without a number format, the same on every computer."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        text = value.strftime("%Y-%m-%d") if value.year >= 1000 else value.date().isoformat()
        return text if value.time() == time() else f"{text} {_clock(value.time())}"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return _clock(value)
    if isinstance(value, timedelta):
        seconds = round(value.total_seconds())
        sign, seconds = ("-", -seconds) if seconds < 0 else ("", seconds)
        rest = f":{seconds % 60:02}" if seconds % 60 else ""
        return f"{sign}{seconds // 3600}:{seconds // 60 % 60:02}{rest}"
    text = f"{to_decimal(value):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _clock(value: time) -> str:
    return value.strftime("%H:%M:%S" if value.second else "%H:%M")


def to_decimal(value: int | float | Decimal) -> Decimal:
    """The number with the 15 digits that Excel keeps: 0.30000000000000004 is 0.3."""
    if isinstance(value, float):
        return Decimal(format(value, ".15g"))
    return Decimal(value)


def shown(value: CellValue, number_format: str | None) -> str | None:
    """The text of a value in a number format, or None when the format is not known."""
    text = number_format or "General"
    if isinstance(value, bool) or text == "General":
        return plain(value)
    if is_automatic(text):
        return _automatic(value, text)
    sections = _sections(text)
    if sections is None:
        return None
    if isinstance(value, str):
        return _text(value, sections)
    if isinstance(value, (datetime, date, time, timedelta)):
        return _date(value, sections[0])
    return _number(to_decimal(value), sections)


def _automatic(value: CellValue, text: str) -> str:
    if isinstance(value, datetime):
        if text == AUTOMATIC[0]:
            return plain(value.date())
        if _SYSTEM_TIME.search(text):
            return _clock(value.time())
        if text == AUTOMATIC[1]:
            return f"{plain(value.date())} {value:%H:%M}"
    return plain(value)


# ------------------------------------------------------------------- reading a format

# A token is (kind, text). Kinds: "literal", "bracket" and "code" (one character that can
# have a meaning).
Token = tuple[str, str]


@lru_cache(maxsize=1000)
def _sections(text: str) -> list[list[Token]] | None:
    """The sections of a format: positive; negative; zero; text. Colours are left out.
    None for a format with a condition or an unknown part."""
    sections: list[list[Token]] = [[]]
    i = 0
    while i < len(text):
        char = text[i]
        if char == '"':
            end = text.find('"', i + 1)
            if end < 0:
                return None
            sections[-1].append(("literal", text[i + 1 : end]))
            i = end
        elif char == "\\":
            sections[-1].append(("literal", text[i + 1 : i + 2]))
            i += 1
        elif char in "_*":  # a space as wide as the next character, or a fill to the width
            i += 1
        elif char == "[":
            end = text.find("]", i)
            if end < 0:
                return None
            inner = text[i + 1 : end]
            if inner.startswith("$"):
                symbol, _, locale = inner[1:].partition("-")
                if symbol:
                    sections[-1].append(("literal", symbol))
                elif not _english(locale):
                    sections[-1].append(("bracket", "locale"))
            elif _ELAPSED.match(inner):
                sections[-1].append(("bracket", inner.lower()))
            elif not _COLOUR.match(inner):
                return None  # a condition such as [>100]
            i = end
        elif char == ";":
            sections.append([])
        else:
            sections[-1].append(("code", char))
        i += 1
    return sections if len(sections) <= 4 else None


def _english(locale: str) -> bool:
    try:
        return not locale or int(locale, 16) & 0x3FF in _ENGLISH
    except ValueError:
        return locale.lower().startswith("en")


def _general(tokens: list[Token]) -> tuple[list[Token], list[Token]] | None:
    """The tokens before and after the word General, if it is there."""
    word = "".join(t if k == "code" else "\0" * max(len(t), 1) for k, t in tokens)
    places = [
        i for i, (k, t) in enumerate(tokens) for _ in range(1 if k == "code" else len(t) or 1)
    ]
    at = word.lower().find("general")
    if at < 0:
        return None
    return tokens[: places[at]], tokens[places[at + 6] + 1 :]


def _literal(tokens: list[Token]) -> str | None:
    """The text of tokens that must all be literal."""
    out = []
    for kind, text in tokens:
        if kind == "bracket" or (kind == "code" and not _is_literal(text)):
            return None
        out.append(text)
    return "".join(out)


def _is_literal(char: str) -> bool:
    return char in _LITERALS or not char.isascii()


# --------------------------------------------------------------------- text and numbers


def _text(value: str, sections: list[list[Token]]) -> str | None:
    tokens = sections[3] if len(sections) == 4 else sections[-1]
    if ("code", "@") not in tokens:  # only a section for text changes a text
        return value if len(sections) < 4 else _literal(tokens)
    parts = [value if t == ("code", "@") else _literal([t]) for t in tokens]
    return None if None in parts else "".join(parts)


def _number(value: Decimal, sections: list[list[Token]]) -> str | None:
    numbers = sections[:3]
    minus = value < 0
    tokens = numbers[0]
    if minus and len(numbers) > 1:
        tokens, minus = numbers[1], False  # this section has its own sign
    elif value == 0 and len(numbers) > 2:
        tokens = numbers[2]
    if tokens == [("code", "@")]:
        return plain(value)
    general = _general(tokens)
    if general is not None:
        before, after = (_literal(part) for part in general)
        if before is None or after is None:
            return None
        body = before + plain(abs(value)) + after
    else:
        found = _digits(abs(value), tokens)
        if found is None:
            return None
        body, is_zero = found
        minus = minus and not is_zero  # -0.001 with two decimals is 0.00
    return ("-" + body if minus else body).strip()


def _digits(value: Decimal, tokens: list[Token]) -> tuple[str, bool] | None:
    """A number in a section with the digits 0, # and ?, and whether it rounds to zero."""
    codes = [i for i, t in enumerate(tokens) if t[0] == "code" and t[1] in "0#?"]
    if not codes:
        words = _literal(tokens)  # a section with only text, for example "none"
        return None if words is None else (words, False)
    first, last = codes[0], codes[-1]
    point = next((i for i, t in enumerate(tokens) if t == ("code", ".")), len(tokens))
    whole = [i for i in codes if i < point]
    places = [i for i in codes if i > point]
    end = whole[-1] if whole else first
    commas = {i for i, t in enumerate(tokens) if t == ("code", ",")}
    grouped = any(whole and whole[0] < i < end for i in commas)
    # commas after the last digit divide by a thousand each
    scale, i = 0, (last if places else end) + 1
    scaling = set()
    while i in commas:
        scale += 1
        scaling.add(i)
        i += 1
    if places:
        i = end + 1
        while i in commas and i < point:
            scale += 1
            scaling.add(i)
            i += 1
    for i, (kind, char) in enumerate(tokens):
        if kind == "bracket":
            return None
        if kind == "literal" or i in codes or i == point or i in commas or char == "%":
            continue
        if char == "/" and first < i < last:
            return None  # a fraction
        if not _is_literal(char):
            return None  # an exponent, or a letter that is not known
    percent = sum(t == ("code", "%") for t in tokens)
    with localcontext() as context:
        context.prec = 400  # any float in full
        value = value.scaleb(2 * percent - 3 * scale)
        value = value.quantize(Decimal(1).scaleb(-len(places)), rounding=ROUND_HALF_UP)
        digits, _, decimals = f"{value:f}".partition(".")
    digits = "" if digits.strip("0") == "" else digits
    width = len(whole)
    # the least number of digits: from the first 0 on
    needed = next((width - n for n, i in enumerate(whole) if tokens[i][1] == "0"), 0)
    digits = digits.rjust(needed, "0") if needed else digits
    while decimals and tokens[places[len(decimals) - 1]][1] != "0" and decimals[-1] == "0":
        decimals = decimals[:-1]

    out, left = [], len(digits)  # digits that are still to place
    for i, (_, char) in enumerate(tokens):
        if i in codes and i < point:
            position = width - whole.index(i)  # 1 is the units
            take = left - position + 1 if i == whole[0] else (1 if left >= position else 0)
            for _ in range(max(take, 0)):
                out.append(digits[len(digits) - left])
                left -= 1
                if grouped and left and left % 3 == 0:
                    out.append(",")
        elif i in codes:
            index = places.index(i)
            out.append(decimals[index : index + 1])
        elif i in commas and (i in scaling or (whole and whole[0] < i < end)):
            continue
        elif i == point:
            if not whole:
                out.append(digits)
            out.append(".")
        else:
            out.append(char)
    return "".join(out), value == 0


# ------------------------------------------------------------------------------- dates

_DATE_PART = re.compile(r"am/pm|a/p|y+|m+|d+|h+|s+(?:\.0+)?", re.IGNORECASE)


def _date(value: datetime | date | time | timedelta, tokens: list[Token]) -> str | None:
    if _general(tokens) is not None:
        return plain(value)
    parts: list[tuple[str, str]] = []  # (kind, text); kind "part" has a lower-case code
    i = 0
    while i < len(tokens):
        kind, char = tokens[i]
        if kind != "code":
            parts.append((kind, char))
            i += 1
            continue
        run = ""
        for k, c in tokens[i:]:
            if k != "code":
                break
            run += c
        found = _DATE_PART.match(run)
        if found:
            parts.append(("part", found[0].lower()))
            i += len(found[0])
        elif _is_literal(char):
            parts.append(("literal", char))
            i += 1
        else:
            return None
    codes = [(n, t) for n, (k, t) in enumerate(parts) if k in ("part", "bracket") and t != "locale"]
    minutes = set()  # m is minutes after an hour or before seconds
    for at, (n, code) in enumerate(codes):
        if code in ("m", "mm") and (
            (at and codes[at - 1][1][0] == "h")
            or (at + 1 < len(codes) and codes[at + 1][1][0] == "s")
        ):
            minutes.add(n)
    half = any(t in ("am/pm", "a/p") for _, t in codes)
    names = any(t[0] in "md" and len(t) > 2 and n not in minutes for n, t in codes)
    if names and ("bracket", "locale") in parts:
        return None  # month or day names in a language that Freepine does not have

    if isinstance(value, timedelta):
        elapsed = value
        clock = (datetime(2000, 1, 1) + value).time()
        day = None
    elif isinstance(value, time):
        elapsed = timedelta(hours=value.hour, minutes=value.minute, seconds=value.second)
        clock, day = value, None
    elif isinstance(value, datetime):
        elapsed, clock, day = None, value.time(), value.date()
    else:
        elapsed, clock, day = None, time(), value
    out = []
    for n, (kind, code) in enumerate(parts):
        if kind == "literal":
            text = code
        elif kind == "bracket":
            if code == "locale":
                continue
            if elapsed is None:
                return None
            unit = {"h": 3600, "m": 60, "s": 1}[code[0]]
            text = str(int(elapsed.total_seconds() // unit)).rjust(len(code), "0")
        elif code in ("am/pm", "a/p"):
            text = ("AM" if clock.hour < 12 else "PM")[: 2 if code == "am/pm" else 1]
        elif code[0] == "h":
            hour = (clock.hour % 12 or 12) if half else clock.hour
            text = str(hour).rjust(min(len(code), 2), "0")
        elif n in minutes:
            text = str(clock.minute).rjust(len(code), "0")
        elif code[0] == "s":
            whole, _, fraction = code.partition(".")
            text = str(clock.second).rjust(min(len(whole), 2), "0")
            if fraction:
                text += "." + f"{clock.microsecond:06}".ljust(len(fraction), "0")[: len(fraction)]
        elif day is None:
            return None  # a date format on a time
        elif code[0] == "y":
            text = f"{day.year:04}" if len(code) > 2 else f"{day.year % 100:02}"
        elif code[0] == "m":
            name = MONTHS[day.month - 1]
            text = {3: name[:3], 4: name, 5: name[0]}.get(len(code)) or str(day.month).rjust(
                min(len(code), 2), "0"
            )
        else:
            name = DAYS[day.weekday()]
            text = {3: name[:3], 4: name}.get(len(code)) or str(day.day).rjust(
                min(len(code), 2), "0"
            )
        out.append(text)
    return "".join(out).strip()
