# ADR-0049: Per-label prompts: print together, and remember values per record

- Status: Proposed
- Source: #389, #391
- Refines: [ADR-0041](0041-prompted-fields-and-forms.md), [ADR-0045](0045-print-forms.md)
  and [ADR-0048](0048-copies-with-per-label-prompts.md)

## Context

A field with `per_label` is asked before each label, and each label is sent alone
(ADR-0041). That suits work such as weighing boxes. For a set of labels it has three
problems:

- A tape printer can waste tape on each job, about 25 mm on a PT-D600 (#389). On a sheet,
  each job starts at the same start slot, so each label needs a new sheet.
- A label is checked only just before it prints. If the value for label 5 is missing,
  labels 1 to 4 are already printed.
- `remember` keeps one value for each field. With `per_label`, the lot code typed for one
  bottle is filled in for the next bottle. The value is wrong but passes every check (#391).

## Decision

### Print together

The label's `print` object gets `per_label_output`:

```json
"print": {"per_label_output": "together"}
```

| Value | Meaning |
| --- | --- |
| `each` | The default. Each label is sent when its inputs are complete, as now. |
| `together` | Freepine holds the labels. After a review, it sends them as one job. |

The Data panel edits it beside `print_when_complete`. It has no effect on a label without
per-label inputs.

With `together`:

- **Steps.** The steps are those of ADR-0048: one for each record with its copies, or one
  for each label of a quantity field. The button says **Next label**, and **Review** on the
  last step. It needs valid inputs, as **Print label** does now.
- **Back.** The operator can go back to any earlier step and change its values. An
  incomplete step keeps what was typed.
- **What is held.** Freepine holds what the operator typed or confirmed for each step.
  Defaults that nobody typed are calculated for the step's record, as now.
- **What is locked.** The job inputs, the records and the copies are locked from the first
  held label. The records are not read again. To change them, the operator starts over,
  which discards the held values. The printer and the start slot can change until the send.
- **Review.** It lists every label with its values, its check and the preview. A click on a
  label opens its step. Warnings of all labels need one **Print anyway** here, not one for
  each label. A problem in any label blocks the job.
- **Enter.** Enter in the last input of a step goes to the next step, and from the last step
  to the review. Nothing prints on that Enter, also when `print_when_complete` is on. In
  the review, **Print** has the focus, unless a warning needs approval.
- **Numbers.** Counter numbers are reserved once, just before the send. The steps show the
  numbers that are expected. If another computer took them meanwhile, the job uses the next
  free ones, as a job without per-label inputs does.
- **Cancel.** Cancel before the send prints nothing, reserves nothing and writes no history.
  If labels are held, Freepine asks first. Held values are not saved: they are lost if the
  program stops.
- **History.** The state file gets one `reserve`, `result` and `job` event, without a
  `series`. The `job` event already has the values of each label, so its format does not
  change, and **Reprint** prints the same labels again as one job.

### Remember values per record

A prompt with `remember` can have `remember_by`, a field ID:

```json
"prompt": {"input": "text", "per_label": true, "remember": true, "remember_by": "f-bottle"}
```

- Freepine then keeps one value for each value of that key field, for example one lot code
  for each bottle number. Without `remember_by`, `remember` works as it does now.
- **The key** is the field's text after its format, without spaces at the start and the end.
  Upper and lower case differ. The order of the records does not matter.
- **No key:** if the key is empty or missing, or its lookup has no match, no value is filled
  in or kept.
- **Order:** a typed value wins over a remembered value, which wins over the default. If the
  key has no remembered value, the default is used, or the input stays empty.
- **When it is kept:** when the print system accepts the job. With `each`, that is after each
  label. In one job, a later label with the same key gets the value of the earlier one.
- **Which fields can be the key:** a data column, a lookup result, an expression or another
  prompted field. If the key is a prompted field, the remembered value changes with it,
  unless the operator typed one.
- **Refused when the label is edited:** a counter, a print date or time, a key that depends
  on the input itself, and, for an input asked once for the job, a key that can differ
  between records. The key field cannot be removed while a prompt uses it.
- **Where it is kept:** on the computer, by document ID and field ID, as in ADR-0041.
  Freepine keeps the 1,000 keys used last for each field. If `remember_by` changes to
  another field, the old values are not used.

### Show that a value was remembered

An input that shows a remembered value has a note below it, for example "Remembered for
BottleNumber 3. Check it." Without a key it says "Last value entered. Check it." The note
goes away when the operator types. The review marks these values too.

This applies to every input with `remember`. Without a key, a value from another record can
still be filled in, so the note matters most there.

## Consequences

- Seven records with per-label inputs can print as one job with seven pages.
- An operator who holds many labels can lose them if the program stops. Before the send
  nothing was printed, so the set is never partly printed for this reason.
- The label file gets two optional keys. Older files work as before. The format version
  stays 1 (ADR-0016).
- `together` does not change how the printer cuts between the pages of a job. That is a
  setting of the printer driver.
- Another computer does not know the remembered values.

## Alternatives considered

- **`together` as the default.** Better for tape and sheets, but a label that weighs boxes
  would then hold labels that the operator needs at once.
- **Let the operator choose in the print dialog.** One more choice for each job. The
  designer knows how the label is used.
- **Print on Enter in the last step with `print_when_complete`.** Faster, but it skips the
  only view of the whole set.
- **Save held labels to disk.** They would survive a crash, but then need rules for changed
  data and for who can see the values. It can come later.
- **Remember values in the state file, or take them from the print history.** Then two
  computers would share them. ADR-0041 keeps remembered values on the computer, and values
  from an old job would need rules for reprints and failed jobs.
- **Always remember per record number.** No setting, but a new row order in the CSV file
  would mix up the values.

## Build order

1. #391, `remember_by` and the note. It works with both outputs.
2. #389, `together` and the review.
