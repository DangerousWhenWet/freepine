# ADR-0026: Counters

- Status: Accepted, storage parts superseded by ADR-0036
- Date: 2026-12-18
- Source: decision issue #21
- Refines: [ADR-0005](0005-central-variables-and-live-sources.md), [ADR-0025](0025-provisional-values-test-prints-and-missing-data.md)

## Context

ADR-0005 asks for counters without a database: serial numbers that go up from one
label to the next. This decision says how copies, failed jobs and saved files affect
the numbers.

## Decision

### A counter is a field

- A counter is a kind of variable. It has a **start** value, a **step**, a number of
  **digits** (zero padded: 7 with 4 digits is `0007`) and the **next** value.
- Text and barcodes use a counter like any other field. A prefix or suffix is text
  around it.

### Numbers per record, copies repeat them

- Each record that prints gets the next number. The copies of a record have the same
  number.
- When the label has counters but no data source, the print dialog has a **Numbers**
  field: how many numbers to print. 5 numbers with 2 copies give 10 labels.
- The preview of record *n* (from 0) shows the number it would get: next + *n* x step.

### Numbers are used when the job is accepted

- The next value advances when the print system accepts the job.
- The preview, a test print (ADR-0025) and a job that is not accepted use no numbers.
- Numbers are not reserved: open-label is a desktop application for one user.

### The next value is stored in the label file

- After a job is accepted, open-label writes the new next values into the file on disk,
  and changes nothing else in it. Other unsaved changes stay unsaved.
- A label that has no file yet keeps the next values in memory. The print dialog says:
  "Save the label to keep the counter."
- A copy of the file has its own counters from then on.
- A counter that several computers share needs a shared database (decision #22).

### Printing numbers again

- The first number of a job is editable in the print dialog. Its default is the next
  value.
- When the numbers of the job include numbers below the next value, the dialog lists
  them, for example "Numbers 1043 to 1045 were printed before", and printing needs
  **Print anyway**.
- The next value never goes down: after a job it is the larger of the old next value
  and the job's last number plus one step.

## Consequences

- The label file changes on disk when a job prints. The file is written atomically, as
  in a normal save.
- Numbers are not lost when the application closes or stops.

## Alternatives considered

- **Each copy gets a new number.** Copies then cannot label the same item twice.
- **Use numbers at preview or submit time.** A failed job would use numbers.
- **Keep counters in the user's settings.** A label file copied to another computer
  would start again from the start value.
