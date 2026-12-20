# ADR-0040: Expressions, computed fields and conditional elements

- Status: Accepted
- Date: 2026-12-20
- Source: #234, format review #253
- Refines: [ADR-0027](0027-first-data-manager.md) (expressions were left out)

## Context

The maintainer wants conditional elements in v1: an element shows only when a condition is
true, for example a certification mark only for some markets. The same conditions need
expressions over fields, and computed fields come with them: a field whose value is
calculated, for example a lot code made from a date and a line number.

Label files are shared between people. Opening a label must never run code from the file.
So the expression language cannot be Python `eval`, and it cannot rely on a sandbox that
has had escapes.

The maintainer chose Python expression syntax, with filters in the style of Jinja,
evaluated by Freepine's own interpreter.

## Decision

### Syntax and evaluation

- An expression is one Python expression: `'CE' if market == 'EU' else ''`,
  `lot | upper`, `f"{line}-{lot | upper}"`.
- Freepine parses it with Python's `ast` module in `eval` mode and walks the tree itself.
  It never calls `eval`, `exec` or `compile` on it. Any node that is not in the list below
  is an error.

| Allowed | Notes |
| --- | --- |
| Literals | text, whole and decimal numbers, `True`, `False` |
| Names | fields (below) |
| `and`, `or`, `not` | |
| `+ - * / // %`, unary `-` | numbers are decimal, not binary floating point |
| `== != < <= > >=`, `in`, `not in` | `in` tests for a part of a text |
| `a if condition else b` | |
| Calls of the functions below | positional arguments only |
| `value \| function` and `value \| function(arg)` | a filter: same as `function(value)` and `function(value, arg)` |
| f-strings | with format specs such as `{n:05}` |

- Not allowed: attributes (`a.b`), subscripts (`a[0]`), lambdas, comprehensions, `*` on
  text, assignment expressions, and every other node.
- Limits: 2,000 characters, 500 nodes, depth 50, results up to 10,000 characters, numbers up
  to 10^15. An expression always ends: there are no loops.

### Values

- Four types: text, number, true/false, date.
- A field from a source, a prompt or a lookup is text. A counter is a number. A print date is
  a date.
- `+` adds two numbers or joins two texts. Text plus a number is an error that names
  `number()` and `text()`.
- The other arithmetic operators turn text into a number when it is one (`qty * 2`), and
  give an error when it is not.
- A comparison of a number with text compares as numbers when the text is a number, and as
  text otherwise.
- A computed field's value becomes text: numbers without exponent or trailing zeros, dates
  as ISO (`2026-12-20`), true/false as `true`/`false`. Then the field's value format applies
  (ADR-0027).

### Functions

| Group | Functions |
| --- | --- |
| Text | `upper`, `lower`, `trim`, `left(s, n)`, `right(s, n)`, `mid(s, start, n)` (from 1), `len`, `pad(s, n, char='0')` (on the left), `replace(s, old, new)`, `startswith`, `endswith`, `text(x)` |
| Empty values | `blank(x)` (empty after trim), `coalesce(a, b, …)` (the first one that is not blank) |
| Numbers | `number(x)`, `round(n, places)`, `floor`, `ceil`, `abs`, `min`, `max` |
| Dates | `date(x)` (from ISO), `add_days(d, n)`, `add_months(d, n)`, `format_date(d, pattern)` |

`format_date` uses the directives of D3's time format (d3-time-format), a form of the
`strftime` directives. Freepine implements them itself, so they work the same on every
system. Example: `format_date(d, '%Y-%m-%d')`, `format_date(d, '%y%j')` (a Julian lot code).

| Directive | Meaning |
| --- | --- |
| `%Y`, `%y` | year with century, year without century (00 to 99) |
| `%G`, `%V` | ISO 8601 week-based year, ISO week (01 to 53) |
| `%m`, `%d`, `%e` | month (01 to 12), day of the month (01 to 31), day with a space for padding |
| `%j` | day of the year (001 to 366) |
| `%U`, `%W` | week of the year, weeks starting on Sunday or on Monday (00 to 53) |
| `%u`, `%w` | day of the week, Monday is 1 to Sunday is 7; Sunday is 0 to Saturday is 6 |
| `%a`, `%A`, `%b`, `%B` | short and full day name, short and full month name, in English |
| `%q` | quarter of the year (1 to 4) |
| `%H`, `%I`, `%M`, `%S`, `%p` | hour (00 to 23), hour (01 to 12), minute, second, AM or PM |
| `%%` | a percent sign |

- Padding modifiers, as in D3: `%-d` has no padding (`7`), `%_d` pads with a space (` 7`),
  `%0e` pads with a zero.
- A date without a time has the time 00:00. The print time field gives the job time
  (ADR-0027).
- Other directives, and locale-dependent ones such as `%c` and `%x`, are errors. Names of
  days and months in other languages come with translations of the program.

Functions are added only by a later decision. There are no user-defined functions.

### Field names in expressions

- Each field has an expression name: its name in lower case, with every character that
  is not a letter, a digit or `_` replaced by `_`. "Part number" is `part_number`. The Data
  panel shows the name, and keeps it unique.
- The file stores the expression text and a map from the names that it uses to field IDs:

  ```json
  {"text": "'CE' if market == 'EU' else ''", "refs": {"market": "f-market"}}
  ```

- When a field is renamed, Freepine rewrites the names in the text, using the positions
  from `ast`. When it loads a file, the IDs decide, so a stale name cannot point to another
  field.

### Computed fields

- A field can have an `expression` in place of a source column, a counter or a clock.
- It can use any field, also other computed fields and looked-up values. Cycles are
  refused when the expression is saved.
- A lookup can use a computed field as its key (ADR-0037). The planner resolves fields in
  dependency order.

### Conditional elements

- Every element can have `visible_when`, an expression. The element prints when it is true.
  Text is true when it is not blank, a number when it is not 0, a date always.
- A hidden group hides its children.
- In the editor, an element that is hidden for the current record has a dashed outline and
  is faded, so that it can still be selected. **Show hidden elements** turns that off.
  Preview and printing leave it out.
- The layers panel (#69) marks conditional elements.

### Errors

- A syntax error, an unknown name or an unknown function is shown where the expression is
  edited, with its position. The label has a problem and does not print until it is fixed.
- An error for one record, for example `number('abc')`, makes the field empty, or hides the
  element. Preflight lists the record and the message. Printing needs **Print anyway**, as
  for missing data (ADR-0025).

### Details settled in the interpreter (#338)

- `and` and `or` give an operand, as in Python: `lot or 'none'` gives `none` for a blank
  lot. `not` gives true or false.
- `round` rounds halves up (2.5 gives 3), as on paper, not to the even number.
- In an f-string, a date's format spec is a `format_date` pattern: `{d:%d/%m}`. A number or
  text uses Python's format specs (`{n:05}`, `{s:>8}`). Widths and precisions above 10,000
  are refused.
- A date with a time becomes `2026-12-20T08:30:00` as text; a date without one stays
  `2026-12-20`.
- An expression name that would start with a digit, or be a Python keyword or
  `true`/`false`, gets `_` in front: "2nd line" is `_2nd_line`.
- Expressions use a field's value before its format: a price `2.50` shown as `2,50` is
  still `2.50` in `price * 3`. A computed field's own format applies to its result.
- A failed computed field is empty for the fields that use it: they are calculated with
  the empty text, and do not fail themselves.
- Missing or empty values in a computed field are not "missing data": the fields it uses
  are checked on their own. A hidden element's fields, and the fields of its condition,
  are not checked in that record.
- In the Data panel, **Field > Computed field** adds a computed field. Each field card
  shows "In expressions: <name>". A field that an expression uses cannot be removed.
- The inspector has a **Lock and print** section with a **Print when** input for every
  element. Empty means always.
- Both inputs show the text with the current field names, and the error with its
  position, for example "Unknown name 'x' (character 11)."
- **Show hidden elements** is a toolbar button. It is on when the program starts, and the
  label does not store it.
- The layers panel (#69) does not exist yet. It marks conditional elements when it comes.
- The source module is `freepine.expressions`: `compile_expression`, `evaluate`,
  `to_text`, `truthy`, `expression_name`, `unique_names`, `name_positions` and `rename`.

## Consequences

- One small interpreter (about 300 lines) and its tests. It is easy to check: everything
  that is not allowed is refused.
- Formulas look like Python, which many users know, and filters read like Jinja.
- Expressions are stored with IDs, so renaming a field does not break them.
- The same expressions serve computed fields, conditions, prompt defaults (#233) and
  filters later.

## Alternatives considered

- **Python `eval`, even with restricted globals.** Code from a shared file would run. Known
  ways out of restricted globals exist.
- **Jinja2 in its sandbox.** Less code, but the sandbox has had escapes (for example
  CVE-2019-10906 and CVE-2024-56326). Each would mean code execution from opening a label.
  Jinja also has loops and macros that labels do not need.
- **RestrictedPython.** It compiles restricted Python and runs the bytecode with guards. It
  allows statements and loops, its documentation says it is not a sandbox, and it has had
  escapes (for example CVE-2023-37271). It suits trusted authors, not shared files.
- **simpleeval.** A small library that also walks the `ast`. Our own walker keeps the types,
  the text and number rules and the error messages exactly as this decision describes.
- **Spreadsheet syntax (`IF(…)`).** Familiar to spreadsheet users, but needs its own parser.
  The maintainer chose Python syntax.
