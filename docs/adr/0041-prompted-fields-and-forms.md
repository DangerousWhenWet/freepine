# ADR-0041: Prompted fields and operator input forms

- Status: Proposed
- Date: 2026-12-20
- Source: #233, format review #253
- Refines: [ADR-0028](0028-sql-sources.md) (parameters asked at print time),
  [ADR-0037](0037-driving-and-lookup-sources.md), [ADR-0039](0039-print-job-model.md)

## Context

Production labels often need values that are known only at the printer: a lot number, a
work order, a weight, an operator's initials. Other label programs ask for them in a
form before they print. The maintainer decided on 2026-12-20 that v1 has such forms:

- typed inputs with checks, and a scanner-friendly flow;
- default values, and optionally the last value entered;
- lookup fill: a key entered in the form fills other fields from a lookup source;
- a form layout edited in the Data panel;
- a value for the whole job, and an option to ask for each label;
- an option to print when the form is complete.

The visual design of the form, in the print dialog, in operator mode and in the Data
panel, is part of the dialog study (#225).

## Decision

### A prompted field

A field can have a `prompt` in place of a source column, a counter, a clock or an
expression. Its value is entered when the label prints.

| Key | Meaning |
| --- | --- |
| `input` | `text`, `number`, `date`, `choice` or `checkbox` |
| `caption`, `help` | the text beside the input and a short help line. The caption defaults to the field name. |
| `group` | an optional group name: inputs with the same group are shown together |
| `required` | default true |
| `min`, `max` | for `number` and `date` |
| `decimals` | for `number`: the most decimal places allowed |
| `max_length` | for `text`: default 200, at most 1,000 |
| `pattern` | for `text`: a regular expression that the whole value must match, at most 200 characters |
| `choices` | for `choice`: a list of values, each with an optional caption |
| `on_value`, `off_value` | for `checkbox`: the field's value when checked and when not, default `true` and `false` |
| `default` | an expression (ADR-0040). It can use other fields, also looked-up values. |
| `remember` | use the last value entered on this computer as the default |
| `per_label` | ask before each label, not once for the job |

- A `date` value is ISO (`2026-12-20`). A `number` value is plain decimal text. The field's
  value format (ADR-0027) applies when it prints.
- Remembered values are kept on the computer, in the app data folder, by document ID and
  field ID. They are not in the label file. The print history has the values of each job
  (ADR-0036).

### The form

- The label's `print` object (ADR-0039) gets `form`, the order of the prompted fields, and
  `print_when_complete`:

  ```json
  "print": {"form": ["f-workorder", "f-lot", "f-weight"], "print_when_complete": false}
  ```

- The print dialog and operator mode show the form first. The Data panel edits the order,
  the captions, the help lines and the groups.
- Each input is checked while the operator types. The message is next to the input. Print is
  not possible until every required input has a valid value.
- **Scanners:** Enter moves to the next input. A scanner that sends Enter after each code
  fills the form one input after the other. Enter in the last input moves to **Print**. If
  `print_when_complete` is on and all inputs are valid, Enter in the last input prints.
- A field that is not prompted, but changes because of the form (a looked-up value or an
  expression), is shown read-only below the inputs, so that the operator sees what will
  print.

### Lookup fill

- A lookup source can use a prompted field as its key (ADR-0037). When the key input loses
  focus, or gets Enter, the lookup runs and the read-only values update.
- A prompted field whose default uses a looked-up value gets the new default, unless the
  operator has already typed in it. So a scanned part number can fill an editable
  description.
- A key without a match shows "no match" at the input. It is missing data (ADR-0025).
- A SQL parameter can take a prompted field's value (ADR-0037). Then a scanned work order
  can select the records of the job.

### Per-label prompts

- A field with `per_label` is asked before each label: for example, weigh each box.
- Such a job prints one label at a time. Before each label, the dialog shows the per-label
  inputs, the label number ("Label 3 of 10") and a preview. The operator can stop the job;
  labels that are not printed use no numbers.
- Each label reserves its counter numbers just before it is sent (ADR-0036). The history
  shows the labels of one series together.

### Elsewhere

- **Editor and preview:** a prompted field shows its default, or its provisional value
  (ADR-0025) when the default is empty.
- **Command line:** `--set name=value` gives a value (#244). A missing required value is an
  error. Per-label prompts are refused on the command line unless every value comes from
  `--set-file` with one line per label.
- **Test prints** use the values in the form, or the defaults, and are marked as tests.

## Consequences

- The data model gets a fifth kind of field.
- Scan-and-print stations need no keyboard or mouse after the label is open.
- Per-label prompts make a job interactive. They print slower than one job, because each
  label is sent alone.
- The regular expression of `pattern` runs on at most 1,000 characters. A badly written
  pattern can still be slow; the Data panel tests a pattern when it is saved.

## Alternatives considered

- **Values for the whole job only.** The maintainer also wants per-label values, for
  example weights.
- **Enter in the last input always prints.** Fast, but a stray Enter would print. It is a
  label option, off by default.
- **Store remembered values in the label.** The label would change at each print, which
  ADR-0036 avoids.
- **A separate form designer with free layout.** More flexible, but ordered inputs in groups
  cover most forms, and the dialog study keeps the look consistent.
