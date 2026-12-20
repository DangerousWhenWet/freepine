"""ADR-0040, #338: the expression interpreter."""

from datetime import datetime
from decimal import Decimal

import pytest

from freepine import expressions
from freepine.expressions import (
    EvaluationError,
    ExpressionError,
    compile_expression,
    evaluate,
    expression_name,
    format_date,
    name_positions,
    rebind,
    rename,
    to_text,
    truthy,
    unique_names,
)

FIELDS = {
    "market": "EU",
    "lot": "ab12",
    "line": "3",
    "qty": "12",
    "price": "2.50",
    "name": "  Hex bolt ",
    "empty": "  ",
    "n": Decimal(7),
    "today": datetime(2026, 12, 20),
    "now": datetime(2026, 3, 5, 14, 7, 9),
    "flag": True,
}


def run(text: str, **values):
    compiled = compile_expression(text, known=set(FIELDS) | set(values))
    return evaluate(compiled, {**FIELDS, **values})


def text(expression: str, **values) -> str:
    return to_text(run(expression, **values))


# ---------------------------------------------------------------- the ADR's examples


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("'CE' if market == 'EU' else ''", "CE"),
        ("'CE' if market == 'US' else ''", ""),
        ("lot | upper", "AB12"),
        ('f"{line}-{lot | upper}"', "3-AB12"),
        ('f"{n:05}"', "00007"),
        ("qty * 2", "24"),
        ("format_date(today, '%Y-%m-%d')", "2026-12-20"),
        ("format_date(today, '%y%j')", "26354"),
        ("number(qty) + 1", "13"),
        ("text(n) + 'x'", "7x"),
    ],
)
def test_examples(expression, expected):
    assert text(expression) == expected


# ---------------------------------------------------------------- values and operators


def test_numbers_are_decimal():
    assert run("0.1 + 0.2") == Decimal("0.3")
    assert text("price * 3") == "7.5"
    assert text("10 / 4") == "2.5"
    assert text("1 / 3")[:6] == "0.3333"
    assert text("7 // 2") == "3" and text("-7 // 2") == "-4"
    assert text("7 % 3") == "1" and text("-7 % 3") == "2"
    assert text("2.50 * 2") == "5" and text("-0 * 1") == "0"
    assert text("1_000 + 1") == "1001"


def test_plus_adds_numbers_or_joins_texts():
    assert text("lot + line") == "ab123"
    assert text("n + 1") == "8"
    with pytest.raises(EvaluationError, match=r"Text and a number cannot be added.*number\(…\)"):
        run("qty + 1")
    with pytest.raises(EvaluationError, match="cannot be added"):
        run("today + 'x'")


def test_other_operators_turn_text_into_numbers():
    assert text("qty - 2") == "10" and text("-qty") == "-12"
    with pytest.raises(EvaluationError, match='"ab12" is not a number'):
        run("lot * 2")
    with pytest.raises(EvaluationError, match="Division by zero"):
        run("qty / 0")


def test_comparisons():
    assert run("qty == 12") is True  # text that is a number compares as a number
    assert run("qty > 9") is True  # as numbers, not as text ('12' < '9')
    assert run("qty > '9'") is False  # two texts compare as text
    assert run("lot == 12") is False  # text that is not a number compares as text
    assert run("'0012' == 12") is True
    assert run("1 < n < 10") is True and run("1 < n < 5") is False
    assert run("today > date('2026-01-01')") is True
    assert run("'bolt' in name") is True and run("'nut' not in name") is True
    assert run("flag == True") is True


def test_truth_and_logic():
    assert [truthy(v) for v in ("x", "  ", Decimal(0), Decimal(2), datetime(2026, 1, 1))] == [
        True,
        False,
        False,
        True,
        True,
    ]
    assert text("empty or 'default'") == "default"  # like Python: the operand
    assert text("lot and 'yes'") == "yes"
    assert run("not empty") is True
    assert text("'a' if 0 else 'b'") == "b"


def test_values_as_text():
    assert to_text(Decimal("2.500")) == "2.5"
    assert to_text(Decimal("1E+3")) == "1000"
    assert to_text(Decimal("-0.0")) == "0"
    assert to_text(datetime(2026, 12, 20)) == "2026-12-20"
    assert to_text(datetime(2026, 12, 20, 8, 30)) == "2026-12-20T08:30:00"
    assert to_text(True) == "true" and to_text(False) == "false"


def test_f_strings():
    assert text('f"{price:>8}"') == "    2.50"  # text keeps its spec
    assert text('f"{n:.2f}"') == "7.00"
    assert text('f"{today:%d/%m}"') == "20/12"  # a date's spec is a format_date pattern
    assert text('f"{flag}"') == "true"
    with pytest.raises(EvaluationError, match="does not suit a number"):
        run('f"{n:%Y}"')


# ---------------------------------------------------------------- functions


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("upper(lot)", "AB12"),
        ("lower('AbC')", "abc"),
        ("trim(name)", "Hex bolt"),
        ("left(lot, 2)", "ab"),
        ("right(lot, 2)", "12"),
        ("right(lot, 0)", ""),
        ("mid('ABCDEF', 2, 3)", "BCD"),
        ("len(lot)", "4"),
        ("pad(line, 4)", "0003"),
        ("pad(line, 4, ' ')", "   3"),
        ("pad(lot, 2)", "ab12"),
        ("replace(lot, 'ab', 'X')", "X12"),
        ("startswith(lot, 'ab')", "true"),
        ("endswith(lot, 'x')", "false"),
        ("text(2.50)", "2.5"),
        ("blank(empty)", "true"),
        ("blank(n)", "false"),
        ("coalesce(empty, '', lot)", "ab12"),
        ("coalesce(empty, n)", "7"),
        ("number(' 3.5 ')", "3.5"),
        ("round(2.345, 2)", "2.35"),
        ("round(2.5)", "3"),
        ("round(1234, -2)", "1200"),
        ("floor(-2.5)", "-3"),
        ("ceil(2.1)", "3"),
        ("abs(-4)", "4"),
        ("min(qty, 3, n)", "3"),
        ("max(qty, 3, n)", "12"),
        ("date('2026-02-28') | add_days(1)", "2026-03-01"),
        ("add_months(date('2026-01-31'), 1)", "2026-02-28"),
        ("add_months(date('2024-01-31'), 1)", "2024-02-29"),
        ("add_months(today, -12)", "2025-12-20"),
        ("lot | left(2) | upper", "AB"),
        ("line | pad(3)", "003"),
    ],
)
def test_functions(expression, expected):
    assert text(expression) == expected


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("number('1e3')", '"1e3" is not a number'),
        ("left(lot, -1)", "left needs a whole number of at least 0"),
        ("mid(lot, 0, 1)", "mid needs a whole number of at least 1"),
        ("pad(line, 3, 'ab')", "one character"),
        ("date('20.12.2026')", "is not a date"),
        ("add_days(lot, 1)", "is not a date"),
        ("format_date(today, '%c')", "%c is not a known directive"),
        ("format_date(today, 'x%')", "ends with %"),
        ("number(flag)", "true/false is not a number"),
    ],
)
def test_function_errors(expression, message):
    with pytest.raises(EvaluationError, match=message):
        run(expression)


def test_arity_and_unknown_functions_are_found_when_checking():
    with pytest.raises(ExpressionError, match="left takes 2 values"):
        compile_expression("left(lot)", FIELDS)
    with pytest.raises(ExpressionError, match="pad takes 2 to 3 values"):
        compile_expression("lot | pad", FIELDS)
    with pytest.raises(ExpressionError, match="Unknown function 'shout'"):
        compile_expression("shout(lot)", FIELDS)
    with pytest.raises(ExpressionError, match="without names"):
        compile_expression("pad(lot, 4, char='x')", FIELDS)
    with pytest.raises(ExpressionError, match="upper is a function"):
        compile_expression("upper", FIELDS)


# ---------------------------------------------------------------- format_date


MOMENT = datetime(2026, 1, 4, 9, 5, 3)  # a Sunday


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("%Y %y %m %d", "2026 26 01 04"),
        ("%e|%-d|%_d|%0e", " 4|4| 4|04"),
        ("%j %-j", "004 4"),
        ("%G-W%V-%u", "2026-W01-7"),  # ISO: 2026-01-04 is in week 1, day 7
        ("%U %W", "01 00"),  # the first Sunday starts week 1; no Monday yet
        ("%w %a %A", "0 Sun Sunday"),
        ("%b %B %q", "Jan January 1"),
        ("%H:%M:%S %I %p", "09:05:03 09 AM"),
        ("100%%", "100%"),
    ],
)
def test_format_date(pattern, expected):
    assert format_date(MOMENT, pattern) == expected


def test_format_date_edges():
    assert format_date(datetime(2027, 1, 1), "%G-%V") == "2026-53"
    assert format_date(datetime(2026, 12, 31, 23), "%j %q %I %p") == "365 4 11 PM"
    assert format_date(datetime(2026, 6, 1, 0), "%I %p") == "12 AM"


# ---------------------------------------------------------------- safety


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("lot.upper()", "attributes"),
        ("lot[0]", "subscripts"),
        ("(lambda: 1)()", "After | write a function|lambda|function"),
        ("[x for x in lot]", "comprehensions"),
        ("(x := 1)", "assignment"),
        ("(1, 2)", "tuples"),
        ("[1]", "lists"),
        ("{'a': 1}", "dictionaries"),
        ("lot * 2 if True else ''.__class__", "attributes"),
        ("__import__('os')", "Unknown function '__import__'"),
        ("open('x')", "Unknown function 'open'"),
        ("eval('1')", "Unknown function 'eval'"),
        ("().__class__.__bases__", "attributes|tuples"),
        ("f'{lot!r}'", "!r"),
        ("f'{n:{lot}}'", "format spec"),
        ("1j", "not allowed"),
        ("None", "not allowed"),
        ("b'x'", "not allowed"),
        ("lot @ lot", "operator"),
        ("lot is lot", "Use =="),
        ("2 ** 1000", "operator"),
        ("~n", "operator"),
        ("lot ^ lot", "operator"),
    ],
)
def test_refused_nodes(expression, message):
    with pytest.raises(ExpressionError, match=message):
        compile_expression(expression, FIELDS)


def test_unknown_names_and_positions():
    with pytest.raises(ExpressionError) as error:
        compile_expression("lot + nope", FIELDS)
    assert error.value.message == "Unknown name 'nope'." and error.value.offset == 6
    with pytest.raises(ExpressionError) as error:
        compile_expression("'ü' + nope", FIELDS)  # UTF-8 columns become characters
    assert error.value.offset == 6
    with pytest.raises(ExpressionError) as error:
        compile_expression("lot +", FIELDS)
    assert error.value.message.startswith("Syntax error") and error.value.offset is not None
    with pytest.raises(ExpressionError, match="Write an expression"):
        compile_expression("  ", FIELDS)
    assert compile_expression("lot + line").names == {"lot", "line"}  # names unchecked


def test_limits():
    with pytest.raises(ExpressionError, match="too long"):
        compile_expression("'" + "x" * 2000 + "'")
    with pytest.raises(ExpressionError, match="too complex"):
        compile_expression(" + ".join(["n"] * 300), {"n"})
    with pytest.raises(ExpressionError, match=r"nested too deeply|too complex|Syntax error"):
        compile_expression("-" * 60 + "n", {"n"})
    with pytest.raises(EvaluationError, match="too long"):
        run("pad(lot, 10001)")
    with pytest.raises(EvaluationError, match="too long"):
        run("x + x", x="y" * 6000)
    with pytest.raises(EvaluationError, match="too large"):
        run("1000000000000000 * 10")
    with pytest.raises(EvaluationError, match="too large"):
        run("10000000000000000")
    assert text("999999999999999 + 1") == "1000000000000000"
    with pytest.raises(EvaluationError, match="too long"):
        run("replace(x, '', y)", x="a" * 200, y="b" * 100)  # refused before it is built
    with pytest.raises(EvaluationError, match="too wide"):
        run('f"{n:>100000000}"')
    with pytest.raises(EvaluationError, match="too wide"):
        run('f"{n:.99999}"')
    assert text('f"{n:*^9,.1f}"') == "***7.0***"


def test_the_module_never_runs_code():
    """The interpreter only walks the tree: no eval, exec, compile or __import__."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(expressions))
    called = {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert not called & {"eval", "exec", "compile", "__import__", "open"}


# ---------------------------------------------------------------- names


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Part number", "part_number"),
        ("PartNumber", "partnumber"),
        ("Gewicht (kg)", "gewicht__kg_"),
        ("Größe", "größe"),
        ("2nd line", "_2nd_line"),
        ("if", "_if"),
        ("True", "_true"),
        ("", "_"),
    ],
)
def test_expression_names(name, expected):
    assert expression_name(name) == expected
    assert expected.isidentifier()


def test_unique_names():
    assert unique_names(["Lot", "lot", "LOT", "Part no"]) == ["lot", "lot_2", "lot_3", "part_no"]


def test_rename_uses_positions():
    source = "'lot ' + lot | upper + f\"{lot}-{lotx}\" + lower(lot)"
    assert rename(source, "lot", "batch") == (
        "'lot ' + batch | upper + f\"{batch}-{lotx}\" + lower(batch)"
    )
    assert rename("upper + upper(upper)", "upper", "u") == "u + upper(u)"
    assert rename("'ü' + lot", "lot", "größe") == "'ü' + größe"
    assert [n for n, _, _ in name_positions("a + b | pad(c)")] == ["a", "b", "c"]
    assert rename("lot +", "lot", "x") == "lot +"  # a syntax error: unchanged
    assert rebind("a + b | pad(a)", {"a": "b", "b": "a"}) == "b + a | pad(b)"  # a swap


def test_functions_are_the_adrs():
    assert set(expressions.FUNCTIONS) == {
        "upper", "lower", "trim", "left", "right", "mid", "len", "pad", "replace",
        "startswith", "endswith", "text", "blank", "coalesce", "number", "round", "floor",
        "ceil", "abs", "min", "max", "date", "add_days", "add_months", "format_date",
    }  # fmt: skip


def test_random_expressions_fail_only_with_our_errors():
    """Any text gives a value, an ExpressionError or an EvaluationError: never another
    exception, such as a TypeError from mixing types."""
    import random

    atoms = [
        "lot", "qty", "n", "today", "flag", "empty", "price", "'x'", "'12'", "0", "2.5",
        "True", "date('2026-01-31')", "number(qty)", "text(n)", "-n", "len(lot)",
    ]  # fmt: skip
    binary = ["+", "-", "*", "/", "//", "%", "==", "!=", "<", ">=", "in", "and", "or"]
    calls = [
        "upper({})", "left({}, {})", "pad({}, 3)", "round({}, 1)", "min({}, {})",
        "add_days({}, {})", "add_months({}, {})", "format_date({}, '%Y %V %j')",
        "coalesce({}, {})", "blank({})", "{} | trim", "f'{{{}}}'", "f'{{{}:>4}}'",
        "{} if {} else {}", "not {}", "abs({})", "mid({}, 1, {})", "date({})",
    ]  # fmt: skip
    rng = random.Random(238)

    def expression(depth: int) -> str:
        if depth == 0 or rng.random() < 0.3:
            return rng.choice(atoms)
        if rng.random() < 0.5:
            return f"({expression(depth - 1)} {rng.choice(binary)} {expression(depth - 1)})"
        template = rng.choice(calls)
        return template.format(*(expression(depth - 1) for _ in range(template.count("{}"))))

    outcomes = {"value": 0, "check": 0, "record": 0}
    for _ in range(3000):
        source = expression(4)
        try:
            compiled = compile_expression(source, FIELDS)
        except ExpressionError:
            outcomes["check"] += 1
            continue
        try:
            evaluate(compiled, FIELDS)
            outcomes["value"] += 1
        except EvaluationError:
            outcomes["record"] += 1
    assert outcomes["value"] > 500 and outcomes["record"] > 100
