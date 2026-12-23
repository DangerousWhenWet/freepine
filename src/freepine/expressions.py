"""Expressions for computed fields and conditions (ADR-0040, ADR-0050).

An expression is one Python expression. It is parsed with `ast` and evaluated by the
walker below, which knows only the nodes, functions and text methods that the ADRs allow.
Nothing here calls `eval`, `exec` or `compile`, or `getattr` with a name from an expression:
a label file can never run code.

Values have four types: text (`str`), number (`Decimal`), true/false (`bool`) and date
(`datetime`; a date without a time has the time 00:00). The parts that `split` gives are not
a value: the checker allows `split` only where its parts are used at once.
"""

from __future__ import annotations

import ast
import calendar
import keyword
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
)
from decimal import localcontext as decimal_context
from typing import Any

Val = str | Decimal | bool | datetime

MAX_LENGTH = 2000  # characters of an expression
MAX_NODES = 500
MAX_DEPTH = 50
MAX_TEXT = 10_000  # characters of any value
MAX_NUMBER = Decimal(10) ** 15
PRECISION = 34  # significant digits of decimal arithmetic
MIN_POWER = -30  # a power closer to zero than 10^-30 is refused


class ExpressionError(Exception):
    """The expression cannot be used: a syntax error, an unknown name or a node that is
    not allowed. `offset` is the character position in the text, when known."""

    def __init__(self, message: str, offset: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.offset = offset


class EvaluationError(Exception):
    """The expression failed for one record, for example `number('abc')`."""


# ---------------------------------------------------------------- values


NUMBER_TEXT = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)")


def to_text(value: Val) -> str:
    """A value as text: numbers without exponent or trailing zeros, dates as ISO,
    true/false as `true`/`false`."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            text = format(value.quantize(Decimal(1)), "f")
        else:
            text = format(value.normalize(), "f")
        return "0" if text in ("-0", "+0") else text
    if isinstance(value, datetime):
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.date().isoformat()
        return value.isoformat(timespec="seconds")
    return value


def truthy(value: Val) -> bool:
    """Text is true when it is not blank, a number when it is not 0, a date always."""
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return value != 0
    if isinstance(value, datetime):
        return True
    return bool(value.strip())


def _as_number(value: Val, what: str = "") -> Decimal:
    if isinstance(value, bool):
        raise EvaluationError(f"{what}true/false is not a number.")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, datetime):
        raise EvaluationError(f"{what}a date is not a number. Use add_days or format_date.")
    number = _parse_number(value)
    if number is None:
        raise EvaluationError(f"{what}{_quote(value)} is not a number.")
    return number


def _parse_number(text: str) -> Decimal | None:
    stripped = text.strip()
    if not NUMBER_TEXT.fullmatch(stripped):
        return None
    return _checked_number(Decimal(stripped))


def _checked_number(number: Decimal) -> Decimal:
    if not number.is_finite() or abs(number) > MAX_NUMBER:
        raise EvaluationError("The number is too large: the limit is 10^15.")
    return number


def _checked(value: Val) -> Val:
    if isinstance(value, str) and len(value) > MAX_TEXT:
        raise EvaluationError(f"The text is too long: the limit is {MAX_TEXT:,} characters.")
    if isinstance(value, Decimal):
        _checked_number(value)
    return value


def _quote(text: str, limit: int = 40) -> str:
    shown = text if len(text) <= limit else text[: limit - 1] + "…"
    return '"' + shown + '"'


def _type_name(value: Val) -> str:
    if isinstance(value, bool):
        return "true/false"
    if isinstance(value, Decimal):
        return "a number"
    if isinstance(value, datetime):
        return "a date"
    return "text"


# ---------------------------------------------------------------- functions


def _int(value: Val, what: str, minimum: int = 0) -> int:
    number = _as_number(value, f"{what}: ")
    if number != number.to_integral_value() or number < minimum:
        raise EvaluationError(f"{what} needs a whole number of at least {minimum}.")
    return int(number)


def _whole(value: Val, what: str) -> int:
    """A whole number that can be negative."""
    number = _as_number(value, f"{what}: ")
    if number != number.to_integral_value():
        raise EvaluationError(f"{what} needs a whole number.")
    return int(number)


def _to_int(value: Val) -> Decimal:
    """Truncates a number toward zero. A text must be a whole number, as in Python."""
    if (
        isinstance(value, str)
        and _parse_number(value) is not None
        and not re.fullmatch(r"[+-]?\d+", value.strip())
    ):
        raise EvaluationError(
            f"int: {_quote(value)} is not a whole number. Use int(number(…)) to cut it off."
        )
    return _as_number(value, "int: ").to_integral_value(rounding=ROUND_DOWN)


def _chr(value: Val) -> str:
    code = _whole(value, "chr")
    if not 1 <= code <= 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        raise EvaluationError(f"chr: there is no character with the number {code}.")
    return chr(code)


def _ord(value: Val) -> Decimal:
    text = to_text(value)
    if len(text) != 1:
        raise EvaluationError(f"ord needs one character, not {_quote(text)}.")
    return Decimal(ord(text))


def _find(value: Val, part: Val, start: Val = Decimal(0)) -> Decimal:
    return Decimal(to_text(value).find(to_text(part), _whole(start, "find")))


def _strip(strip: Callable[..., str]) -> Callable[..., str]:
    def function(value: Val, *chars: Val) -> str:
        return strip(to_text(value), *(to_text(c) for c in chars))

    return function


def _fill(name: str, fill: Callable[..., str]) -> Callable[..., str]:
    """`zfill`, `ljust` and `rjust`: the width is checked before the text is built."""

    def function(value: Val, width: Val, *char: Val) -> str:
        size = _whole(width, name)
        if size > MAX_TEXT:
            raise EvaluationError(f"The text is too long: the limit is {MAX_TEXT:,} characters.")
        chars = [to_text(c) for c in char]
        if any(len(c) != 1 for c in chars):
            raise EvaluationError(f"{name} needs one character to fill with.")
        return fill(to_text(value), size, *chars)

    return function


def _split(value: Val, *args: Val) -> list[str]:
    if not args:
        return to_text(value).split()
    separator = to_text(args[0])
    if not separator:
        raise EvaluationError("split needs a separator that is not empty.")
    return to_text(value).split(separator, _whole(args[1], "split") if len(args) > 1 else -1)


def _date(value: Val, what: str = "date") -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            parsed = None
        if parsed is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}([T ].*)?", text):
            return parsed.replace(tzinfo=None)
        raise EvaluationError(f"{what}: {_quote(value)} is not a date (YYYY-MM-DD).")
    raise EvaluationError(f"{what}: {_type_name(value)} is not a date.")


def _round(value: Val, places: Val = Decimal(0)) -> Decimal:
    digits = _int(places, "round", minimum=-15)
    number = _as_number(value, "round: ")
    with decimal_context(prec=PRECISION):
        return number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def _integral(value: Val, rounding: str, name: str) -> Decimal:
    return _as_number(value, f"{name}: ").to_integral_value(rounding=rounding)


def _pad(value: Val, width: Val, char: Val = "0") -> str:
    text = to_text(value)
    size = _int(width, "pad")
    fill = to_text(char)
    if len(fill) != 1:
        raise EvaluationError("pad needs one character to pad with.")
    if size > MAX_TEXT:
        raise EvaluationError(f"The text is too long: the limit is {MAX_TEXT:,} characters.")
    return text.rjust(size, fill)


def _mid(value: Val, start: Val, count: Val) -> str:
    text = to_text(value)
    first = _int(start, "mid", minimum=1)
    return text[first - 1 : first - 1 + _int(count, "mid")]


def _coalesce(*values: Val) -> Val:
    """The first value that is not blank text."""
    for value in values:
        if not (isinstance(value, str) and not value.strip()):
            return value
    return ""


def _replace(value: Val, old: Val, new: Val) -> str:
    text, before, after = to_text(value), to_text(old), to_text(new)
    count = text.count(before) if before else len(text) + 1
    if len(text) + count * (len(after) - len(before)) > MAX_TEXT:  # before it is built
        raise EvaluationError(f"The text is too long: the limit is {MAX_TEXT:,} characters.")
    return text.replace(before, after)


def _right(value: Val, count: Val) -> str:
    text, size = to_text(value), _int(count, "right")
    return text[len(text) - size :] if size else ""


def _add_months(value: Val, months: Val) -> datetime:
    moment = _date(value, "add_months")
    count = _as_number(months, "add_months: ")
    if count != count.to_integral_value():
        raise EvaluationError("add_months needs a whole number of months.")
    index = moment.year * 12 + moment.month - 1 + int(count)
    year, month = divmod(index, 12)
    if not 1 <= year <= 9999:
        raise EvaluationError("add_months: the date is out of range.")
    day = min(moment.day, calendar.monthrange(year, month + 1)[1])
    return moment.replace(year=year, month=month + 1, day=day)


def _add_days(value: Val, days: Val) -> datetime:
    moment = _date(value, "add_days")
    count = _as_number(days, "add_days: ")
    try:
        return moment + timedelta(days=float(count))
    except OverflowError as error:
        raise EvaluationError("add_days: the date is out of range.") from error


def _min_max(name: str, pick: Callable) -> Callable[..., Decimal]:
    def function(*values: Val) -> Decimal:
        if not values:
            raise EvaluationError(f"{name} needs at least one value.")
        return pick(_as_number(v, f"{name}: ") for v in values)

    return function


@dataclass(frozen=True)
class Function:
    call: Callable[..., Any]  # gives a Val; `split` gives its parts
    least: int  # arguments
    most: int | None  # None: any number


FUNCTIONS: dict[str, Function] = {
    # text
    "upper": Function(lambda s: to_text(s).upper(), 1, 1),
    "lower": Function(lambda s: to_text(s).lower(), 1, 1),
    "trim": Function(lambda s: to_text(s).strip(), 1, 1),
    "left": Function(lambda s, n: to_text(s)[: _int(n, "left")], 2, 2),
    "right": Function(_right, 2, 2),
    "mid": Function(_mid, 3, 3),
    "len": Function(lambda s: Decimal(len(to_text(s))), 1, 1),
    "pad": Function(_pad, 2, 3),
    "replace": Function(_replace, 3, 3),
    "startswith": Function(lambda s, p: to_text(s).startswith(to_text(p)), 2, 2),
    "endswith": Function(lambda s, p: to_text(s).endswith(to_text(p)), 2, 2),
    "text": Function(to_text, 1, 1),
    "str": Function(to_text, 1, 1),
    "title": Function(lambda s: to_text(s).title(), 1, 1),
    "strip": Function(_strip(str.strip), 1, 2),
    "lstrip": Function(_strip(str.lstrip), 1, 2),
    "rstrip": Function(_strip(str.rstrip), 1, 2),
    "find": Function(_find, 2, 3),
    "split": Function(_split, 1, 3),
    "zfill": Function(_fill("zfill", str.zfill), 2, 2),
    "ljust": Function(_fill("ljust", str.ljust), 2, 3),
    "rjust": Function(_fill("rjust", str.rjust), 2, 3),
    "chr": Function(_chr, 1, 1),
    "ord": Function(_ord, 1, 1),
    # empty values
    "blank": Function(lambda x: isinstance(x, str) and not x.strip(), 1, 1),
    "coalesce": Function(_coalesce, 1, None),
    # numbers
    "number": Function(lambda x: _as_number(x), 1, 1),
    "int": Function(_to_int, 1, 1),
    "hex": Function(lambda n: hex(_whole(n, "hex")), 1, 1),
    "round": Function(_round, 1, 2),
    "floor": Function(lambda n: _integral(n, ROUND_FLOOR, "floor"), 1, 1),
    "ceil": Function(lambda n: _integral(n, ROUND_CEILING, "ceil"), 1, 1),
    "abs": Function(lambda n: abs(_as_number(n, "abs: ")), 1, 1),
    "min": Function(_min_max("min", min), 1, None),
    "max": Function(_min_max("max", max), 1, None),
    # dates
    "date": Function(lambda x: _date(x), 1, 1),
    "add_days": Function(_add_days, 2, 2),
    "add_months": Function(_add_months, 2, 2),
    "format_date": Function(lambda d, p: format_date(_date(d, "format_date"), to_text(p)), 2, 2),
}

# The functions that can also be called on a value: lot.upper() is upper(lot) (ADR-0050).
METHODS = frozenset(
    {
        "upper", "lower", "title", "strip", "lstrip", "rstrip", "replace", "startswith",
        "endswith", "find", "split", "zfill", "ljust", "rjust",
    }
)  # fmt: skip


# ---------------------------------------------------------------- format_date

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def format_date(moment: datetime, pattern: str) -> str:
    """Format with the directives of d3-time-format (ADR-0040), in English. Padding
    modifiers: `-` none, `_` space, `0` zero."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char != "%":
            out.append(char)
            index += 1
            continue
        index += 1
        pad: str | None = None
        if index < len(pattern) and pattern[index] in "-_0":
            pad = pattern[index]
            index += 1
        if index >= len(pattern):
            raise EvaluationError("format_date: the pattern ends with %.")
        directive = pattern[index]
        index += 1
        out.append(_directive(moment, directive, pad))
    return "".join(out)


def _directive(moment: datetime, directive: str, pad: str | None) -> str:
    def number(value: int, width: int, fill: str = "0") -> str:
        fill = {"-": "", "_": " ", "0": "0"}.get(pad, fill) if pad else fill
        return str(value) if not fill else str(value).rjust(width, fill)

    year_day = moment.timetuple().tm_yday
    if directive == "Y":
        return number(moment.year, 4)
    if directive == "y":
        return number(moment.year % 100, 2)
    if directive == "G":
        return number(moment.isocalendar()[0], 4)
    if directive == "V":
        return number(moment.isocalendar()[1], 2)
    if directive == "m":
        return number(moment.month, 2)
    if directive == "d":
        return number(moment.day, 2)
    if directive == "e":
        return number(moment.day, 2, " ")
    if directive == "j":
        return number(year_day, 3)
    if directive == "U":  # weeks starting on Sunday; days before the first Sunday: week 0
        sunday0 = (moment.weekday() + 1) % 7
        return number((year_day - 1 + 7 - sunday0) // 7, 2)
    if directive == "W":
        return number((year_day - 1 + 7 - moment.weekday()) // 7, 2)
    if directive == "u":
        return number(moment.isoweekday(), 1)
    if directive == "w":
        return number(moment.isoweekday() % 7, 1)
    if directive == "a":
        return DAYS[moment.weekday()][:3]
    if directive == "A":
        return DAYS[moment.weekday()]
    if directive == "b":
        return MONTHS[moment.month - 1][:3]
    if directive == "B":
        return MONTHS[moment.month - 1]
    if directive == "q":
        return number((moment.month - 1) // 3 + 1, 1)
    if directive == "H":
        return number(moment.hour, 2)
    if directive == "I":
        return number((moment.hour - 1) % 12 + 1, 2)
    if directive == "M":
        return number(moment.minute, 2)
    if directive == "S":
        return number(moment.second, 2)
    if directive == "p":
        return "AM" if moment.hour < 12 else "PM"
    if directive == "%":
        return "%"
    raise EvaluationError(f"format_date: %{directive} is not a known directive.")


# ---------------------------------------------------------------- names


def expression_name(name: str) -> str:
    """A field's name in expressions: lower case, every character that is not a letter,
    a digit or `_` replaced by `_`. "Part number" is `part_number`. A name that would
    start with a digit or be a Python keyword gets a `_` in front."""
    text = "".join(c if c.isalnum() or c == "_" else "_" for c in name.strip().lower())
    text = text or "_"
    if not text.isidentifier() or keyword.iskeyword(text) or text in ("true", "false"):
        text = "_" + text
    if not text.isidentifier():
        text = "_" + "".join(c if c.isascii() and (c.isalnum() or c == "_") else "_" for c in text)
    return text


def unique_names(names: Sequence[str]) -> list[str]:
    """The expression names of fields in order, unique: a repeated name gets `_2`, `_3`."""
    taken: set[str] = set()
    result = []
    for name in names:
        base = expression_name(name)
        candidate, count = base, 1
        while candidate in taken:
            count += 1
            candidate = f"{base}_{count}"
        taken.add(candidate)
        result.append(candidate)
    return result


# ---------------------------------------------------------------- parsing

COMPARE = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.In: "in",
    ast.NotIn: "not in",
}
# the width and precision of a format spec: [[fill]align][sign][z][#][0][width][,_][.precision]
SPEC_SIZES = re.compile(r"(?:.?[<>=^])?[+\- ]?z?#?0?(\d*)[,_]?(?:\.(\d+))?")
INTEGER_TYPES = tuple("dxXob")  # the format types of whole numbers
ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
NOT_ALLOWED = {
    ast.Attribute: "attributes (a.b)",
    ast.Lambda: "lambda",
    ast.ListComp: "comprehensions",
    ast.SetComp: "comprehensions",
    ast.DictComp: "comprehensions",
    ast.GeneratorExp: "comprehensions",
    ast.NamedExpr: "assignment (:=)",
    ast.List: "lists",
    ast.Tuple: "tuples",
    ast.Set: "sets",
    ast.Dict: "dictionaries",
    ast.Starred: "*",
    ast.Await: "await",
    ast.Yield: "yield",
    ast.YieldFrom: "yield",
}


@dataclass(frozen=True)
class Compiled:
    """A checked expression, ready to evaluate."""

    text: str
    tree: ast.Expression
    names: frozenset[str]  # the field names it uses


def compile_expression(text: str, known: Collection[str] | None = None) -> Compiled:
    """Parse and check an expression. With `known`, every name must be one of these field
    names. Raise ExpressionError with the position."""
    if not text.strip():
        raise ExpressionError("Write an expression.", 0)
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"The expression is too long: the limit is {MAX_LENGTH:,}.")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as error:
        message = (error.msg or "invalid syntax").rstrip(".")
        offset = _offset(text, error.lineno or 1, (error.offset or 1) - 1, chars=True)
        raise ExpressionError(f"Syntax error: {message}.", offset) from None
    except (ValueError, RecursionError, MemoryError) as error:
        raise ExpressionError(f"The expression cannot be read: {error}.") from None
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise ExpressionError(f"The expression is too complex: the limit is {MAX_NODES} parts.")
    if _depth(tree.body) > MAX_DEPTH:
        raise ExpressionError(f"The expression is nested too deeply: the limit is {MAX_DEPTH}.")
    checker = _Checker(text, known)
    checker.check(tree.body)
    return Compiled(text, tree, frozenset(checker.names))


def _depth(node: ast.AST) -> int:
    children = list(ast.iter_child_nodes(node))
    return 1 + max((_depth(c) for c in children), default=0)


def _offset(text: str, lineno: int, column: int, chars: bool = False) -> int:
    """A character offset from an `ast` line (from 1) and column (UTF-8 bytes, or
    characters with `chars`)."""
    lines = text.splitlines(keepends=True) or [""]
    lineno = min(max(lineno, 1), len(lines))
    line = lines[lineno - 1]
    before = sum(len(x) for x in lines[: lineno - 1])
    if chars:
        return before + min(max(column, 0), len(line))
    return before + len(line.encode("utf-8")[:column].decode("utf-8", errors="ignore"))


def _function_name(node: ast.AST) -> ast.expr | None:
    """The name of what a call or a filter calls: a Name, or the Attribute of a method."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        node = node.right
    elif not isinstance(node, ast.Call):
        return None
    return node.func if isinstance(node, ast.Call) else node


def _gives_parts(node: ast.AST) -> bool:
    """The node is a call of `split`, as a function, a method or a filter."""
    target = _function_name(node)
    if isinstance(target, ast.Attribute):
        return target.attr == "split"
    return isinstance(target, ast.Name) and target.id == "split"


SPLIT_USE = "Use the parts of split at once: split(…)[0], len(split(…)) or x in split(…)."


class _Checker:
    def __init__(self, text: str, known: Collection[str] | None) -> None:
        self.text = text
        self.known = known
        self.names: set[str] = set()

    def fail(self, message: str, node: ast.AST) -> ExpressionError:
        lineno, column = getattr(node, "lineno", 1), getattr(node, "col_offset", 0)
        return ExpressionError(message, _offset(self.text, lineno, column))

    def check(self, node: ast.AST, parts: bool = False) -> None:
        """Refuse what is not allowed. `parts`: the parts of `split` can be used here."""
        if not parts and _gives_parts(node):
            raise self.fail(SPLIT_USE, node)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool | str):
                return
            if isinstance(node.value, int | float) and not isinstance(node.value, complex):
                return
            raise self.fail(
                f"{node.value!r} is not allowed: use text, numbers or True/False.", node
            )
        if isinstance(node, ast.Name):
            if self.known is not None and node.id not in self.known:
                if node.id in FUNCTIONS:
                    raise self.fail(f"{node.id} is a function: write {node.id}(…).", node)
                raise self.fail(f"Unknown name {node.id!r}.", node)
            self.names.add(node.id)
            return
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                self.check(value)
            return
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, ast.USub | ast.UAdd | ast.Not):
                raise self.fail("This operator is not allowed.", node)
            self.check(node.operand)
            return
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.BitOr):  # a filter: value | function(args)
                self.check(node.left, parts=_calls_len(node.right))
                self._function(node.right, filtered=True)
                return
            if not isinstance(node.op, ARITHMETIC):
                raise self.fail("This operator is not allowed.", node)
            self.check(node.left)
            self.check(node.right)
            return
        if isinstance(node, ast.Compare):
            for op in node.ops:
                if type(op) not in COMPARE:
                    raise self.fail("Use ==, !=, <, <=, >, >=, in or not in.", node)
            self.check(node.left)
            last = len(node.ops) - 1
            for index, (op, comparator) in enumerate(zip(node.ops, node.comparators, strict=True)):
                self.check(comparator, index == last and isinstance(op, ast.In | ast.NotIn))
            return
        if isinstance(node, ast.Subscript):
            self.check(node.value, parts=True)
            if not isinstance(node.slice, ast.Slice):
                self.check(node.slice)
                return
            if _gives_parts(node.value):
                raise self.fail("Take one part of split: split(…)[0], not a slice.", node)
            for bound in (node.slice.lower, node.slice.upper, node.slice.step):
                if bound is not None:
                    self.check(bound)
            return
        if isinstance(node, ast.Attribute):
            raise self._attribute(node, called=False)
        if isinstance(node, ast.IfExp):
            self.check(node.test)
            self.check(node.body)
            self.check(node.orelse)
            return
        if isinstance(node, ast.Call):
            self._function(node, filtered=False)
            return
        if isinstance(node, ast.JoinedStr):
            for value in node.values:
                if isinstance(value, ast.FormattedValue):
                    self._formatted(value)
                else:
                    self.check(value)
            return
        if isinstance(node, ast.Slice):  # in a[1:2, 3]
            raise self.fail("Write one position or one slice in [ ].", node)
        what = NOT_ALLOWED.get(type(node), type(node).__name__)
        raise self.fail(f"Not allowed in an expression: {what}.", node)

    def _attribute(self, node: ast.Attribute, called: bool) -> ExpressionError:
        end = _offset(self.text, node.end_lineno or node.lineno, node.end_col_offset or 0)
        offset = end - len(node.attr)  # the name after the dot
        if node.attr in METHODS and not called:
            return ExpressionError(f"{node.attr} is a text method: write .{node.attr}(…).", offset)
        if called:
            return ExpressionError(f"Unknown text method {node.attr!r}.", offset)
        return ExpressionError(
            f"Not allowed in an expression: {NOT_ALLOWED[ast.Attribute]}.", offset
        )

    def _function(self, node: ast.AST, filtered: bool) -> None:
        call = node if isinstance(node, ast.Call) else None
        target = call.func if call is not None else node
        method = isinstance(target, ast.Attribute) and not filtered
        if method:
            if target.attr not in METHODS:
                raise self._attribute(target, called=True)
            self.check(target.value)
        elif not isinstance(target, ast.Name):
            if filtered and isinstance(node, ast.Subscript):
                raise self.fail("Put the filter in parentheses: (value | function)[0].", node)
            if not filtered:
                self.check(target)  # refuses an attribute, a lambda, …
                raise self.fail("Only functions can be called.", target)
            raise self.fail("After | write a function, for example | upper.", node)
        name = target.attr if method else target.id
        if name not in FUNCTIONS:
            raise self.fail(f"Unknown function {name!r}.", target)
        args = list(call.args) if call is not None else []
        if call is not None and call.keywords:
            raise self.fail(f"{name}: write the arguments without names.", call)
        for arg in args:
            if isinstance(arg, ast.Starred):
                raise self.fail("Not allowed in an expression: *.", arg)
            self.check(arg, parts=name == "len")
        before = 1 if method else 0  # the value in front of the dot is the first argument
        count = len(args) + (1 if filtered or method else 0)
        function = FUNCTIONS[name]
        if count < function.least or (function.most is not None and count > function.most):
            raise self.fail(f"{name} takes {_arity(function, before)}.", node)

    def _formatted(self, node: ast.FormattedValue) -> None:
        if node.conversion != -1:
            raise self.fail("Not allowed in an expression: !r, !s and !a.", node)
        self.check(node.value)
        spec = node.format_spec
        if spec is not None and not all(
            isinstance(v, ast.Constant) and isinstance(v.value, str) for v in spec.values
        ):
            raise self.fail("A format spec cannot contain {…}.", node)


def _calls_len(node: ast.AST) -> bool:
    target = node.func if isinstance(node, ast.Call) else node
    return isinstance(target, ast.Name) and target.id == "len"


def _arity(function: Function, before: int = 0) -> str:
    """How many values it takes in parentheses, without the `before` first ones."""
    least = function.least - before
    if function.most is None:
        return f"{least} or more values"
    most = function.most - before
    if least == most:
        return "no value" if least == 0 else "1 value" if least == 1 else f"{least} values"
    return f"{least} to {most} values"


# ---------------------------------------------------------------- evaluation


def evaluate(compiled: Compiled, values: Mapping[str, Val]) -> Val:
    """The value of a checked expression for one record. `values` maps the field names
    to their values. Raise EvaluationError."""
    with decimal_context(prec=PRECISION):
        try:
            return _checked(_Evaluator(compiled.text, values).run(compiled.tree.body))
        except (InvalidOperation, OverflowError, ValueError) as error:
            raise EvaluationError(f"The calculation failed: {error}.") from None


class _Evaluator:
    def __init__(self, text: str, values: Mapping[str, Val]) -> None:
        self.text = text
        self.values = values

    def run(self, node: ast.AST) -> Val:
        return _checked(self._node(node))

    def _node(self, node: ast.AST) -> Val:
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, bool | str):
                return value
            source = ast.get_source_segment(self.text, node) or str(value)
            try:
                return _checked_number(Decimal(source.replace("_", "")))
            except InvalidOperation:
                return _checked_number(Decimal(str(value)))
        if isinstance(node, ast.Name):
            if node.id not in self.values:
                raise EvaluationError(f"{node.id} has no value.")
            return self.values[node.id]
        if isinstance(node, ast.BoolOp):
            result: Val = False
            for operand in node.values:
                result = self.run(operand)
                if isinstance(node.op, ast.And) and not truthy(result):
                    return result
                if isinstance(node.op, ast.Or) and truthy(result):
                    return result
            return result
        if isinstance(node, ast.UnaryOp):
            operand = self.run(node.operand)
            if isinstance(node.op, ast.Not):
                return not truthy(operand)
            number = _as_number(operand)
            return -number if isinstance(node.op, ast.USub) else +number
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.BitOr):
                if _gives_parts(node.left):  # | len
                    return Decimal(len(self._parts(node.left)))
                return self._call(node.right, [self.run(node.left)])
            return self._arithmetic(node.op, self.run(node.left), self.run(node.right))
        if isinstance(node, ast.Compare):
            left = self.run(node.left)
            for op, comparator in zip(node.ops, node.comparators, strict=True):
                if _gives_parts(comparator):  # the last one: is `left` a whole part?
                    found = to_text(left) in self._parts(comparator)
                    return found if isinstance(op, ast.In) else not found
                right = self.run(comparator)
                if not _compare(op, left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self.run(node.body) if truthy(self.run(node.test)) else self.run(node.orelse)
        if isinstance(node, ast.Call):
            return self._call(node, [])
        if isinstance(node, ast.Subscript):
            return self._subscript(node)
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value in node.values:
                if isinstance(value, ast.FormattedValue):
                    parts.append(self._format(value))
                else:
                    parts.append(to_text(self.run(value)))
            return "".join(parts)
        raise EvaluationError("The expression was not checked.")  # compile_expression refuses it

    def _call(self, node: ast.AST, before: list[Val]) -> Val:
        call = node if isinstance(node, ast.Call) else None
        if call is not None and call.args and _gives_parts(call.args[0]):  # len(split(…))
            return Decimal(len(self._parts(call.args[0])))
        name, args = self._arguments(node, before)
        return _checked(FUNCTIONS[name].call(*args))

    def _arguments(self, node: ast.AST, before: list[Val]) -> tuple[str, list[Val]]:
        """The function that a call, a method call or a filter names, and its arguments."""
        call = node if isinstance(node, ast.Call) else None
        target = call.func if call is not None else node
        if isinstance(target, ast.Attribute):
            name, before = target.attr, [self.run(target.value)]
        else:
            name = target.id  # type: ignore[attr-defined]
        return name, before + [self.run(a) for a in (call.args if call is not None else [])]

    def _parts(self, node: ast.AST) -> list[str]:
        """The parts that a `split` gives. They are never a value of the expression."""
        if isinstance(node, ast.BinOp):
            _, args = self._arguments(node.right, [self.run(node.left)])
        else:
            _, args = self._arguments(node, [])
        return _split(*args)

    def _subscript(self, node: ast.Subscript) -> str:
        if _gives_parts(node.value):
            parts, index = self._parts(node.value), _whole(self.run(node.slice), "[ ]")
            if not -len(parts) <= index < len(parts):
                raise EvaluationError(f"split: there is no part [{index}] in {len(parts)}.")
            return parts[index]
        text = to_text(self.run(node.value))
        if isinstance(node.slice, ast.Slice):
            lower, upper, step = (
                None if bound is None else _whole(self.run(bound), "[ ]")
                for bound in (node.slice.lower, node.slice.upper, node.slice.step)
            )
            if step == 0:
                raise EvaluationError("[ ]: the step cannot be 0.")
            return text[lower:upper:step]
        index = _whole(self.run(node.slice), "[ ]")
        if not -len(text) <= index < len(text):
            raise EvaluationError(f"{_quote(text)} has no character [{index}].")
        return text[index]

    def _arithmetic(self, op: ast.operator, left: Val, right: Val) -> Val:
        if isinstance(op, ast.Add):  # adds two numbers or joins two texts
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            if isinstance(left, str) or isinstance(right, str):
                raise EvaluationError(
                    f"{_type_name(left).capitalize()} and {_type_name(right)} cannot be added. "
                    "Use number(…) to add numbers, or text(…) to join texts."
                )
            return _checked_number(_as_number(left) + _as_number(right))
        a, b = _as_number(left), _as_number(right)
        if isinstance(op, ast.Sub):
            return _checked_number(a - b)
        if isinstance(op, ast.Mult):
            return _checked_number(a * b)
        if isinstance(op, ast.Pow):
            return _power(a, b)
        if b == 0:
            raise EvaluationError("Division by zero.")
        if isinstance(op, ast.Div):
            return _checked_number(a / b)
        if isinstance(op, ast.FloorDiv):
            return _checked_number((a / b).to_integral_value(rounding=ROUND_FLOOR))
        return _checked_number(a - b * (a / b).to_integral_value(rounding=ROUND_FLOOR))

    def _format(self, node: ast.FormattedValue) -> str:
        value = self.run(node.value)
        spec = "".join(v.value for v in node.format_spec.values) if node.format_spec else ""
        if not spec:
            return to_text(value)
        if isinstance(value, datetime):
            return format_date(value, spec)
        sizes = SPEC_SIZES.match(spec)
        if sizes and any(int(s) > MAX_TEXT for s in sizes.groups() if s):  # before it is built
            raise EvaluationError(f"The format {spec!r} is too wide.")
        integer = spec.endswith(INTEGER_TYPES)
        if isinstance(value, Decimal):
            if integer and value != value.to_integral_value():
                raise EvaluationError(f"The format {spec!r} needs a whole number.")
            try:
                return format(int(value) if integer else value, spec)
            except ValueError as error:
                raise EvaluationError(f"The format {spec!r} does not suit a number.") from error
        try:
            return format(to_text(value), spec)
        except ValueError as error:
            hint = " Use number(…) first." if integer else ""
            raise EvaluationError(f"The format {spec!r} does not suit text.{hint}") from error


def _power(base: Decimal, exponent: Decimal) -> Decimal:
    """`base ** exponent`. The size is estimated first: 9 ** 9 ** 9 is never calculated."""
    if exponent == 0:
        return Decimal(1)
    if base == 0:
        if exponent < 0:
            raise EvaluationError("0 cannot have a negative power.")
        return Decimal(0)
    if base < 0 and exponent != exponent.to_integral_value():
        raise EvaluationError("A negative number needs a whole number as its power.")
    digits = exponent * abs(base).log10()
    if digits > 16:  # near the limit, the result itself is checked
        _checked_number(MAX_NUMBER * 10)
    if digits < MIN_POWER:
        raise EvaluationError(f"The power is too close to 0: the limit is 10^{MIN_POWER}.")
    return _checked_number(base**exponent)


def _compare(op: ast.cmpop, left: Val, right: Val) -> bool:
    if isinstance(op, ast.In | ast.NotIn):
        found = to_text(left) in to_text(right)
        return found if isinstance(op, ast.In) else not found
    a, b = _comparable(left, right)
    symbol = COMPARE[type(op)]
    if symbol == "==":
        return a == b
    if symbol == "!=":
        return a != b
    if symbol == "<":
        return a < b
    if symbol == "<=":
        return a <= b
    if symbol == ">":
        return a > b
    return a >= b


def _comparable(left: Val, right: Val) -> tuple:
    """Numbers with numbers, and text that is a number as a number; dates with dates;
    everything else as text."""
    if isinstance(left, bool) and isinstance(right, bool):
        return left, right
    if isinstance(left, datetime) and isinstance(right, datetime):
        return left, right
    if not isinstance(left, bool | datetime) and not isinstance(right, bool | datetime):
        a = left if isinstance(left, Decimal) else _parse_number(left)
        b = right if isinstance(right, Decimal) else _parse_number(right)
        if (
            a is not None
            and b is not None
            and (isinstance(left, Decimal) or isinstance(right, Decimal))
        ):
            return a, b
    return to_text(left), to_text(right)


# ---------------------------------------------------------------- renaming


def name_positions(text: str) -> list[tuple[str, int, int]]:
    """The field names in an expression with their character spans (start, end). Function
    names are left out."""
    try:
        tree = ast.parse(text, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    functions: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            functions.add(id(node.func))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            functions.add(id(node.right))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) not in functions:
            start = _offset(text, node.lineno, node.col_offset)
            end = _offset(text, node.end_lineno or node.lineno, node.end_col_offset or 0)
            found.append((node.id, start, end))
    return sorted(found, key=lambda f: f[1])


def rebind(text: str, names: Mapping[str, str]) -> str:
    """The expression with each field name in `names` replaced by its new name, all at
    once, at the positions that `ast` gives: text literals and function names do not
    change, and two names can swap."""
    result = text
    for name, start, end in reversed(name_positions(text)):
        if name in names and result[start:end] == name:
            result = result[:start] + names[name] + result[end:]
    return result


def rename(text: str, old: str, new: str) -> str:
    """The expression with the field name `old` replaced by `new`."""
    return rebind(text, {old: new})


__all__ = [
    "FUNCTIONS",
    "METHODS",
    "Compiled",
    "EvaluationError",
    "ExpressionError",
    "Val",
    "compile_expression",
    "evaluate",
    "expression_name",
    "format_date",
    "name_positions",
    "rebind",
    "rename",
    "to_text",
    "truthy",
    "unique_names",
]
