[Freepine user manual](README.md)

# Calculate values with expressions

An expression calculates a value from the fields of your label. You can use one in three
places:

| Place | What the expression does |
| --- | --- |
| **Data > Field > Computed field** | Gives the value of the field. |
| **Print when**, in the **Lock and print** section of an element | The element prints only when the result is true. |
| The default of an input that is asked at print time | Fills in the input. |

Expressions use the syntax of Python. You do not need to know Python to use them: start from
an example and change it.

The examples on this page use these fields:

| Name in expressions | Value |
| --- | --- |
| `lot` | the text ab-12-x |
| `qty` | the text 12, for example from a CSV file |
| `serial` | a counter with the number 7 |
| `made` | a print date, 2026-12-20 |

The Data panel shows the name of each field in expressions. "Part number" is `part_number`.
When you rename a field, Freepine changes the expressions that use it.

## Common tasks

- Join texts: `f"{lot}/{qty}"` gives `ab-12-x/12`
- Choose a text: `'BOX' if number(qty) > 10 else 'BAG'` gives `BOX`
- Take a part between dashes: `lot.split('-')[1]` gives `12`
- Take everything after the first dash: `lot.split('-', 1)[1]` gives `12-x`
- Take the first characters: `lot[:2]` gives `ab`
- Add zeros in front: `serial.zfill(5)` gives `00007`
- Round to two decimals: `round(number(qty) / 7, 2)` gives `1.71`
- Make a date code: `format_date(made, '%y%j')` gives `26354`
- Add days to a date: `add_days(made, 30)` gives `2027-01-19`
- Write a number in hexadecimal: `f"{number(qty):04X}"` gives `000C`

## Values

A value is a text, a number, true/false or a date.

- Fields from a file, a database or an input are texts, also when they look like numbers.
  Counters are numbers. Print dates are dates.
- `+` adds two numbers or joins two texts. For a text and a number, write what you want:
  `number(qty) + 1` gives `13`, and `qty + text(1)` gives `121`.
- The other operators turn a text into a number: `qty * 2` gives `24`.
- Texts are written between quotes: `'BOX'` or `"BOX"`.

## Operators

| Operator | Meaning |
| --- | --- |
| `+`, `-`, `*`, `/` | Add, subtract, multiply, divide |
| `//`, `%` | Whole division and its remainder: `17 // 5` gives `3`, `17 % 5` gives `2` |
| `**` | Power: `2 ** 8` gives `256` |
| `==`, `!=`, `<`, `<=`, `>`, `>=` | Compare |
| `in`, `not in` | Look for a part of a text: `'12' in lot` gives `true` |
| `and`, `or`, `not` | Combine conditions |
| `a if condition else b` | `a` when the condition is true, `b` otherwise |

Numbers can go up to 10^15.

## Rounding

| Function | Result |
| --- | --- |
| `round(n)`, `round(n, places)` | Rounds to the nearest number. A half goes up: `round(2.5)` gives `3`, `round(2.345, 2)` gives `2.35`, `round(1234, -2)` gives `1200` |
| `floor(n)` | Rounds down: `floor(2.7)` gives `2`, `floor(-2.1)` gives `-3` |
| `ceil(n)` | Rounds up: `ceil(2.1)` gives `3` |
| `int(n)` | Cuts off the decimals: `int(-2.7)` gives `-2` |

To round to a step, divide and multiply: `ceil(number(qty) / 5) * 5` gives `15`.

To always show the same number of decimals, use a format: `f"{number(qty):.2f}"` gives
`12.00`.

## Other number functions

| Function | Result |
| --- | --- |
| `number(x)` | The number in a text: `number('2.50')` gives `2.5` |
| `abs(n)` | The number without its sign: `abs(-4)` gives `4` |
| `min(a, b, …)` | The smallest number: `min(3, 1, 2)` gives `1` |
| `max(a, b, …)` | The largest number: `max(3, 1, 2)` gives `3` |
| `hex(n)` | Hexadecimal as in Python: `hex(255)` gives `0xff` |

`int` of a text needs a whole number: `int('007')` gives `7`, but `int('3.7')` is an error.
Write `int(number('3.7'))` to cut off the decimals.

## Text functions

| Function | Result |
| --- | --- |
| `upper(s)` | Capital letters: `upper(lot)` gives `AB-12-X` |
| `lower(s)` | Small letters: `lower('Box')` gives `box` |
| `title(s)` | A capital letter for each word: `title('hex bolt')` gives `Hex Bolt` |
| `strip(s)`, `strip(s, chars)` | Without spaces, or these characters, at both ends: `strip('--a--', '-')` gives `a` |
| `lstrip(s)`, `lstrip(s, chars)` | The same, only at the start: `lstrip('007', '0')` gives `7` |
| `rstrip(s)`, `rstrip(s, chars)` | The same, only at the end: `rstrip('a--', '-')` gives `a` |
| `trim(s)` | The same as `strip(s)`: `trim('  a ')` gives `a` |
| `replace(s, old, new)` | Replaces a part of a text: `replace(lot, '-', '')` gives `ab12x` |
| `left(s, n)` | The first characters: `left(lot, 2)` gives `ab` |
| `right(s, n)` | The last characters: `right(lot, 4)` gives `12-x` |
| `mid(s, start, n)` | Characters from the middle, counted from 1: `mid(lot, 4, 2)` gives `12` |
| `find(s, part)`, `find(s, part, start)` | The position of a part, counted from 0, or -1: `find(lot, '12')` gives `3` |
| `split(s, separator)`, `split(s, separator, n)` | The parts of a text, see below |
| `len(s)` | The number of characters: `len(lot)` gives `7` |
| `startswith(s, part)` | True when the text starts with the part: `startswith(lot, 'ab')` gives `true` |
| `endswith(s, part)` | True when the text ends with the part: `endswith(lot, 'y')` gives `false` |
| `pad(s, n)`, `pad(s, n, char)` | Adds zeros, or another character, in front: `pad(qty, 4)` gives `0012` |
| `zfill(s, n)` | Adds zeros in front, after a minus sign: `zfill(-5, 4)` gives `-005` |
| `rjust(s, n)`, `rjust(s, n, char)` | Adds spaces, or another character, in front: `rjust(qty, 4, '.')` gives `..12` |
| `ljust(s, n)`, `ljust(s, n, char)` | Adds spaces, or another character, at the end: `ljust(qty, 4, '.')` gives `12..` |
| `text(x)` | Any value as text: `text(2.50)` gives `2.5` |
| `str(x)` | The same as `text(x)`: `str(serial)` gives `7` |
| `chr(n)` | The character with this Unicode number: `chr(65)` gives `A` |
| `ord(s)` | The Unicode number of one character: `ord('A')` gives `65` |

`chr(29)` makes the control character that separates values in some barcode data. It works in
QR Code, Data Matrix and Code 128. The GS1 barcode types refuse control characters.

These can also be written after a value: `upper`, `lower`, `title`, `strip`, `lstrip`,
`rstrip`, `replace`, `startswith`, `endswith`, `find`, `split`, `zfill`, `ljust` and `rjust`.

There are three ways to write the same thing:

- `lot.replace('-', '/')` gives `ab/12/x`
- `replace(lot, '-', '/')` gives `ab/12/x`
- `lot | replace('-', '/')` gives `ab/12/x`

The last form, with `|`, works with every function.

### Characters by position

Positions in `[ ]` count from 0, as in Python. Negative positions count from the end.

- `lot[0]` gives `a`
- `lot[-1]` gives `x`
- `lot[3:5]` gives `12`: from position 3 up to, but not including, position 5
- `lot[3:]` gives `12-x`

`mid` counts from 1: `mid(lot, 1, 2)` and `lot[0:2]` both take the first two characters.

A single position that does not exist is an error. `lot[:1]` also works for an empty text.

### Parts of a text

`split` cuts a text at a separator. Use its parts at once, in one of these ways:

- Take one part, counted from 0: `lot.split('-')[0]` gives `ab`
- Take the last part: `lot.split('-')[-1]` gives `x`
- Count the parts: `len(lot.split('-'))` gives `3`
- Look for a whole part: `'12' in lot.split('-')` gives `true`

Without a separator, `split` cuts at spaces: `'M6 hex bolt'.split()[1]` gives `hex`

## Empty values

| Function | Result |
| --- | --- |
| `blank(x)` | True when a text is empty or has only spaces: `blank(' ')` gives `true` |
| `coalesce(a, b, …)` | The first value that is not blank: `coalesce('', lot)` gives `ab-12-x` |

## Dates

| Function | Result |
| --- | --- |
| `date(x)` | A date from a text such as 2026-12-20: `date('2026-12-20') == made` gives `true` |
| `add_days(d, n)` | A later date, or an earlier one: `add_days(made, -20)` gives `2026-11-30` |
| `add_months(d, n)` | The same day in another month: `add_months(made, 2)` gives `2027-02-20` |
| `format_date(d, pattern)` | A date in your own format: `format_date(made, '%d %b %Y')` gives `20 Dec 2026` |

A pattern uses these codes. Other text in the pattern stays as it is.

| Code | Meaning |
| --- | --- |
| `%Y`, `%y` | Year with four or two digits |
| `%m`, `%d` | Month and day with two digits |
| `%e` | Day of the month, with a space in front of one digit |
| `%b`, `%B` | Short and full name of the month, in English |
| `%a`, `%A` | Short and full name of the day, in English |
| `%j` | Day of the year, 001 to 366 |
| `%G`, `%V`, `%u` | ISO year, ISO week, and day of the week from Monday (1) to Sunday (7) |
| `%U`, `%W`, `%w` | Week from Sunday, week from Monday, and day of the week from Sunday (0) |
| `%q` | Quarter of the year |
| `%H`, `%I`, `%M`, `%S`, `%p` | Hour to 23, hour to 12, minute, second, AM or PM |
| `%%` | A percent sign |

`%-d` leaves out the zero in front: `format_date(date('2026-03-05'), '%-d.%-m.')` gives `5.3.`

## Formats inside a text

In `f"…"`, write a field between `{` and `}`. A format can follow after `:`.

- Zeros in front: `f"{serial:05}"` gives `00007`
- Decimals: `f"{number(qty):.1f}"` gives `12.0`
- Thousands: `f"{1234567:,}"` gives `1,234,567`
- Hexadecimal, with capital or small letters: `f"{255:X}"` gives `FF`, `f"{255:x}"` gives `ff`
- Octal and binary: `f"{8:o}"` gives `10`, `f"{5:b}"` gives `101`
- Dates: `f"{made:%d/%m/%Y}"` gives `20/12/2026`

These number formats need a number. For a field from a file, write `number(qty)`.

## When something is wrong

- A mistake in the expression itself, such as an unknown name, shows below the input with
  its position. The label does not print until you correct it.
- An expression can also fail for one record, for example `number('abc')`. Then the field is
  empty for that record. The print dialog lists the record and the reason, and you can still
  print with **Print anyway**.
