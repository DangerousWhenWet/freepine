# ADR-0039: Print jobs: record selection, quantity per record and operator mode

- Status: Accepted
- Date: 2026-12-20
- Source: #250, format review #253
- Refines: [ADR-0026](0026-counters.md), [ADR-0027](0027-first-data-manager.md),
  [ADR-0036](0036-label-state-file.md)

## Context

The print dialog prints "This record" or "All N records", with one global number of
copies. Production use needs more (decided with the maintainer on 2026-12-20):

- choose the records: ranges, checked rows, or a filter;
- take the number of copies of each record from a field, such as a Qty column;
- an operator mode: a window that only prints, for people who must not change the label.

The print dialog, operator mode and the command line (#242 to #245) must behave the same.
So the job logic leaves the dialog and goes into a print job planner (#235).

## Decision

### The planner

- A print job planner makes a job from the label, its data and the user's choices. It
  selects the records, works out the copies, reserves counter numbers (ADR-0036), resolves
  the values with one job time (ADR-0027), runs preflight, composes the pages and submits
  them.
- It does not import NiceGUI. The print dialog, operator mode and the command line call
  it.

### Records

The records are the rows of the driving source (ADR-0037). A label without a driving
source has one record.

A job has one selection mode:

| Mode | Meaning |
| --- | --- |
| All | every record |
| This record | the record that the editor shows |
| Ranges | record numbers, for example `3-7, 12`. Numbers are those of the record selector, from 1. |
| Checked | rows checked in a list in the dialog. The list can be searched. |

- A **filter** can narrow any mode: one or more conditions, all of which must be true.
  A condition compares a field with a value: equals, does not equal, contains, is empty,
  is not empty. Filters use fields, not columns, so a filter can test a value from a
  lookup source.
- The label can store a default filter (below), for example "Status equals Open". The
  dialog shows it and the user can change it for one job. Ranges and checked rows are
  never stored.
- Record numbers do not change with the filter. Record 12 stays record 12, also when the
  filter hides records 1 to 11.
- The preview steps through the selected records only. The dialog shows the totals:
  "12 records, 48 labels".

### Quantity per record

- The label can name a **quantity field**. Then each record prints as many copies as its
  value, and the dialog shows the field's name in place of the Copies box.
- A quantity must be a whole number from 0 to 10,000. 0 skips the record.
- A blank value, a value that is not a whole number, or a value out of range is a problem.
  The dialog lists those records. **Print anyway** skips them.
- Copies of one record have the same counter numbers (ADR-0026).
- A job with more than 10,000 labels asks before it starts.

### What the file stores

`document.json` gets a `print` object. Both keys are optional.

```json
"print": {
  "quantity_field": "f-qty",
  "filter": [{"field": "f-status", "op": "equals", "value": "Open"}]
}
```

`op` is one of `equals`, `not_equals`, `contains`, `empty`, `not_empty`. Comparisons use
the field's value as text after its format (ADR-0027), without letter case.

### Operator mode

- `open-label run FILE` opens the label in a print-only window. The window can also be
  opened from the editor's File menu.
- The window has the prompted fields' form (#233), the record choice (modes and filter),
  the copies or quantity, the preview, **Print** and **Test print**, the printer choice,
  and the label's print history with **Reprint** (ADR-0036).
- It has no editing, no Data panel changes and no Save. The data sources can be read
  again.
- Operator mode is a convenience, not access control. A user who can start OpenLabel can
  also open the editor. The documentation says so.

### Command line

The command line uses the same selection and filter syntax, for example
`--records "3-7,12"` and `--filter "Status=Open"`. Its details are in #242 to #245.

## Consequences

- The print dialog becomes a view on the planner. Its logic tests move to the planner.
- Operator mode, the dialog and the command line print the same labels for the same
  choices.
- Filters on fields depend on the lookups being resolved first. The planner resolves
  values before it filters.
- The `print` object is a format change, made before the format freezes (ADR-0016).

## Alternatives considered

- **Quantity times copies.** The maintainer chose that the quantity field replaces the
  Copies box: one number per record is easier to check.
- **Filters on source columns.** Simpler, but a filter could not use a looked-up value.
- **A separate operator program.** More code to package and test. One program with two
  windows is enough.
- **Store the last selection in the label.** It would change the label at each print,
  which ADR-0036 avoids.
