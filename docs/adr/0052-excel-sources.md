# ADR-0052: Excel sources

- Status: Accepted
- Date: 2026-12-23
- Source: #125
- Refines: [ADR-0027](0027-first-data-manager.md) and
  [ADR-0037](0037-driving-and-lookup-sources.md)

## Context

Part lists are often Excel files. Now the user must save them as CSV first, and again after
each change. ADR-0027 left Excel for later.

An Excel cell stores a value and a number format. A cell can store 42 and show `0042`. For
part numbers, prices and dates, the label must show what Excel shows.

We compared two libraries (MIT licence) with the same files on 2026-12-23:

| | openpyxl 3.1.5 | python-calamine 0.11.0 |
| --- | --- | --- |
| Number format of a cell | yes | no |
| A cell with an error, such as `#N/A` | `#N/A` | empty |
| 50,000 rows with 12 columns | 4.2 s | 0.4 s |
| `.xls` and `.ods` | no | yes |

## Decision

### Library and files

- Freepine reads `.xlsx` and `.xlsm` files with openpyxl. It never runs macros and never
  writes the file.
- For an `.xls` or `.ods` file, or a file with a password, the message says to save it as
  `.xlsx` without a password.

### The source

```json
{"type": "xlsx", "id": "…", "name": "Parts", "path": "parts.xlsx",
 "absolute_path": "/data/parts.xlsx", "sheet": "Parts", "has_header": true}
```

- A source is one sheet. If the file has more than one, Freepine asks which one. Hidden
  sheets are in the list and are marked.
- The path, the driving and lookup roles, **Refresh** and **Remove** work as for CSV.
- The first row with content has the column names. Empty rows are skipped, as for CSV.
- If the sheet is gone or has a new name, the source has a problem that names the sheet.

### Cells

Freepine keeps two things for each cell:

- **The shown text**, for labels, lookup keys and filters.
- **The value**, for expressions, quantities and the format of a field. A price shown as
  `$1,234.50` is the number 1234.5 there, and a date is a date in any format. A field with
  its own format formats the value, not the shown text. A number that is only digits, such
  as `0042`, stays a text in expressions, as from a CSV file. `number()` gives 42.

| Cell | Shown text |
| --- | --- |
| Text | As it is. `0042` stays `0042`. |
| Number | In its number format: leading zeros, decimals, thousands, percent, currency and fixed text such as `0" kg"`. |
| Number in the General format | The number, without `.0`. |
| Date or time | In its number format, if that format is fixed, for example `dd-mmm-yyyy`. Otherwise see [Dates](#dates). |
| True or false | `TRUE` or `FALSE` |
| Formula | The result that is saved in the file. Freepine does not calculate. |
| Error, such as `#N/A` | Missing data (ADR-0025). It needs **Print anyway**. |
| Merged cells | The first cell has the value. The others are empty. |

- **Other number formats** (such as fractions, exponents and conditions): the plain value. The
  Data panel names the columns where this happens. Colours are ignored.
- **Formulas without a saved result:** the cell is empty, and the source has a warning. Some
  programs write such files. To open and save the file in Excel corrects it.
- **Hidden and filtered rows** are records, as all others. Record selection chooses rows
  (ADR-0039).

### Dates

Excel's default short date has no fixed format. The same cell shows `12/23/2026` on one
computer and `23.12.2026` on another. So the user chooses the format in Freepine:

- When a field is added from a column with such dates, its **Date format** setting is open
  in the field, with a note that Excel does not fix the format of this column. The default is
  `yyyy-mm-dd`.
- The choices are `yyyy-mm-dd`, `dd.mm.yyyy`, `mm/dd/yyyy`, new presets `dd/mm/yyyy` and
  `dd mmm yyyy`, and **Custom**, a pattern with the codes of `format_date`, such as
  `%d %b %Y`. Month names are in English on every computer.
- The format is stored in the field, so the label prints the same on each computer.
- Every date field gets these choices, also from CSV and SQL. A field from a column with a
  fixed Excel format can use **As in Excel**, its default, or any of them.
- Times without a fixed format are `14:05`.
- A lookup key or filter that uses such a column compares `2026-12-23`.

### Limits

- 100,000 records, 1,000 columns, and 256 MB of data after decompression. A larger file is
  refused with a message. It is never cut without a message.
- The file is read in the background. The window stays usable, and the source shows that it
  is loading.

## Consequences

- The shipped program gets openpyxl and et_xmlfile, both with the MIT licence, and their
  notices.
- The table of a source holds a value beside each text. CSV and SQL sources have only text.
- Freepine has its own code for number formats, with tests against files saved by Excel and
  LibreOffice.
- `format` of a field gets more date patterns, also for other sources.
- The format version stays 1 (ADR-0051). Freepine 0.1.0 cannot open a label with an Excel
  source.

## Alternatives considered

- **Follow the region setting of the computer for dates.** It matches the screen, but the
  same label can then print `03/04/2026` on one computer and `04/03/2026` on another.
- **python-calamine.** Faster, and it reads old files. It gives no number formats, so `0042`
  prints as `42`, and an error looks like an empty cell.
- **Both libraries.** More file types, but the same data prints differently in `.xls` and
  `.xlsx`.
- **Only the stored value.** Simple, but each code with leading zeros needs a format in
  Freepine, and a missing one gives a wrong label without a warning.
- **Convert with LibreOffice or Excel.** Exact, but the program must be installed.

## Build order

1. The reader and the number formats, without UI.
2. The source in the model and the Data panel, with the background read.
3. The date formats of fields.
4. Checks on Windows with files saved by Excel, also while Excel has the file open.
