# ADR-0050: Python functions, text methods, subscripts and powers in expressions

- Status: Accepted
- Source: #386
- Refines: [ADR-0040](0040-expressions.md)

## Context

Expressions look like Python, but many common Python forms are refused: `str(x)`,
`lot.upper()`, `lot[0]`, `lot.split('-')[1]`, `2 ** 8`. A user who knows Python expects them
to work. ADR-0040 refuses attributes and subscripts, and adds functions only by a later
decision. This is that decision.

The rule of ADR-0040 stays: a label file never runs code.

## Decision

A Python form gives the result that Python gives, or an error. The differences are listed
below. Existing functions and filters stay, and existing expressions keep their results.

### Text methods

| Methods | Arguments |
| --- | --- |
| `upper`, `lower`, `title` | none |
| `strip`, `lstrip`, `rstrip` | none, or the characters to remove |
| `replace` | old, new |
| `startswith`, `endswith` | the text to look for |
| `find` | the text to look for, and optionally the position to start from |
| `split` | none, or the separator, and optionally the largest number of splits |
| `zfill` | width |
| `ljust`, `rjust` | width, and optionally the character to fill with |

- Each one is also a function and a filter: `lot.zfill(5)`, `zfill(lot, 5)` and
  `lot | zfill(5)` are the same.
- A method works on every value, not only on text, as the text functions do now. The value
  becomes text first: `serial.zfill(5)` works when `serial` is a counter.
- Only the methods in this table can be called on a value. The existing functions, such as
  `pad` and `mid`, do not become methods.
- A method without its call (`lot.upper`) is an error that says to write `lot.upper()`.

### Subscripts

- `s[0]`, `s[-1]`, `s[1:3]` and `s[::-1]` take characters of a text, counted from 0. As with
  methods, the value becomes text first.
- A position that does not exist is an error for that record, as in Python. A slice never
  fails: `lot[:1]` is empty for an empty lot.
- `mid` still counts from 1. `find` counts from 0 and gives -1 when there is no match. The
  manual shows the difference.

### `split`

There is no list value. The result of `split` can only be used at once, in one of these ways:

| Use | Example |
| --- | --- |
| Take one part | `lot.split('-')[1]`, `lot.split('-')[-1]` |
| Count the parts | `len(lot.split('-'))` |
| Look for a whole part | `'EU' in markets.split(',')` |

- Every other use is an error when the expression is edited, so a list cannot be the
  result of a field.
- To take everything after the first separator, limit the splits: `lot.split('-', 1)[1]`.
- As a filter it needs parentheses: `(lot | split('-'))[1]`.
- A part that does not exist is an error for that record. The message gives the number of
  parts.

### Functions

| Function | Result |
| --- | --- |
| `str(x)` | the same as `text(x)` |
| `int(x)` | a whole number, truncated toward zero: `int(-3.7)` is -3 |
| `chr(n)`, `ord(s)` | the character with this Unicode number; the number of one character |
| `hex(n)` | as in Python: `hex(255)` is `0xff` |

- **`int` of text** needs a whole number, as in Python. `int('007')` is 7. `int('3.7')` is an
  error that says to write `int(number(x))`. A decimal point in a value that must be whole is
  often a data error, so it is not dropped silently.
- **`chr`** refuses 0, surrogates and numbers above 0x10FFFF. Other control characters are
  allowed, because barcode data can need them, for example `chr(29)`. The checks of the
  barcode still apply.
- `int` and `hex` have no argument for another base.

### Integer formats

A whole number can use the format types `d`, `x`, `X`, `o` and `b`: `f"{n:X}"` gives `FF` and
`f"{n:04X}"` gives `00FF`. A number that is not whole is an error. A text stays text, as in
Python: a field from a CSV file needs `f"{number(qty):X}"`.

### Powers

- `a ** b` works on numbers, in decimal. `0 ** 0` is 1, as in Python.
- The size of the result is estimated before the calculation. Above 10^15, the limit of
  ADR-0040, or closer to zero than 10^-30, it is an error. `9 ** 9 ** 9` ends at once.
- 0 to a negative power, and a root of a negative number, are errors.

### Differences from Python

- `round` rounds halves up (2.5 gives 3), as on paper (ADR-0040). `floor` and `ceil` exist too.
- `str(True)` is `true`, and `text` and `str` of a number have no trailing zeros (ADR-0040).
- Methods and subscripts also work on numbers, dates and true/false.
- `int`, `hex` and `chr` also accept a text that is a whole number, but not true/false.
- Methods take only the arguments in the table, without names.

### Safety

- The interpreter looks up a method in a fixed table by name. It never calls `getattr` with a
  name from an expression.
- Every other attribute is refused when the expression is read, in particular `format` and
  names with `__`.
- The limits of ADR-0040 apply to all new forms. The length of a text is checked before
  `zfill`, `ljust`, `rjust` or `replace` builds it.

## Consequences

- Renaming a field does not change a method or a function: only field names are replaced.
- There are two ways to write some things, for example `trim` and `strip`. The manual lists
  the Python form and the Freepine form side by side.
- An older Freepine refuses a label's expression that uses a new form. The format version
  stays 1 (ADR-0016).
- The manual gets a page on expressions with all functions. A test compares it with the
  function table, so that the two do not drift apart.

## Alternatives considered

- **A list as a fifth value type.** Lists could be stored in a field, joined and sliced. But
  every function, comparison and format would need a rule for them, and a label can only
  print text. It can come later without a change to the forms above.
- **`split(s, sep, n)` that gives part `n`.** No lists at all, but it is not the Python form
  that the user expects.
- **`int('3.7')` gives 3.** Friendlier, but it hides data errors, and Python refuses it.
- **Methods only on text.** Closer to Python, but `serial.zfill(5)` would fail for a counter,
  while `upper(serial)` works.
- **Base 36 for serial numbers.** Useful for short codes, but Python has no function for it.
  It belongs with the counter formats, in its own issue.
