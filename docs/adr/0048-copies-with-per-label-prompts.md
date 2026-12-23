# ADR-0048: Copies with per-label prompts

- Status: Accepted
- Source: #392
- Refines: [ADR-0039](0039-print-job-model.md) and [ADR-0041](0041-prompted-fields-and-forms.md)

## Context

ADR-0041 prints one label at a time when a field is asked for each label. It does not say
what **Copies** does then. The first version asked for the inputs again for each copy. The
next copy looked almost the same as the last one, so the dialog seemed to hang.

## Decision

- Copies from the **Copies** field are identical. Freepine asks for the inputs once and
  sends all copies of the label as one print job.
- A **quantity field** counts separate labels, for example boxes that are each weighed.
  Freepine asks for the inputs of each label and sends each one alone.
- "Label 3 of 7" counts the entries, not the copies. The dialog shows the copies beside it.
- When the next entry is another label of the same record, the dialog says so.
- In the state file, `number` and `total` of a series count the entries. The `job` event has
  the number of copies that the entry printed.

## Consequences

- Seven records with two copies need seven entries and print 14 labels in seven jobs.
- Copies on a sheet fill the slots of one page.
- To enter different values for each label of a record, use a quantity field.

## Alternatives

- **Ask for each copy, with a clearer message.** The operator would type the same values
  again.
