# Production printing study (#281)

Open [the interactive study](production.html) locally. It runs offline.
Allow about ten minutes. Start with the six tasks. Compare A and B on
the same task before reading the recommendations below.

## Review protocol

1. At 1366 × 768, open Operator. Enter `4021` and press Enter. Open
   History and return. The unfinished work order should remain. Type
   `LOT-7` and press Enter. Focus should move to Print.
2. Change the layout with the A and B buttons. Compare how easily you
   can identify the printer, the next input and the total. Reset the task.
   Try `40` and `9999`. A malformed order blocks progress. An unknown
   order leaves the customer blank and requires confirmation.
3. In Records, choose Ranges and enter `1-3,5`. With Qty enabled, expect
   six labels. Record 2 has quantity zero. Select Checked, then search
   for `nut`. Search narrows the list. The Open filter narrows the job.
   Switch off Qty and check the total with two copies.
4. In Per label, enter the same order and lot. Press Enter after each.
   Enter `2.35` and press Enter. Confirm Print label. The next box
   starts empty. Try `2.356`. Stop the series. Check how many were sent.
5. In Preflight, decide how many labels would print before you open
   the confirmation. Inspect records 3, 4 and 5. In Data panel, move
   Lot before Work order. Change the caption and inspect its preview.
6. Repeat Print and your preferred operator layout at 960 × 680.
   At 740 × 600, check whether you can still see the next action.
   Try a keyboard pass without touching the pointer.

Each task has a preference and a notes field below the example.
Switching layouts keeps the job. Changing tasks starts a fresh example.
The review retains all six preferences in memory until reload. Copy
the text under **Your review** before closing the page.

## My starting recommendations

These are hypotheses from an inspection. No operators have been timed.

| Task | First choice | Reason and trade-off |
| --- | --- | --- |
| Print | A · Open job | A designer can catch a wrong printer or copy count before sending. B saves space when settings rarely change. |
| Records | A · Table first | Start with the rows that define the job. Keep the proof beside the table. B gives the proof the first position but needs more scrolling at 740. |
| Operator | B · Scan station | Keep the scan fields and proof together. Keep the active printer and count visible even with settings closed. Prefer A at stations that change printers often. |
| Per label | B · Weight first | The large value and box number are easy to locate again between boxes. Use A if operators must verify the customer on each box. |
| Preflight | A · Issue list | A short list makes the skip or clip consequence explicit. Keep B as a way to inspect every row when reconciling totals. |
| Data panel | B · Field detail | The field list stays in place when the selection changes. At small sizes the detail pane needs an internal scroll. Compare A in the real dock before committing. |

The key distinction is between four outcomes. Invalid input blocks the
job. A missing lookup value needs confirmation. An invalid quantity or
barcode skips a record after confirmation. A zero quantity needs no warning.
In the preflight sample, five selected records produce five labels from
two records. Show both counts to prevent a misleading coincidence.

## Evidence and limits

I exercised all 36 initial states in Qt WebEngine. I measured six tasks,
two layouts and three viewport sizes. The first pass put some actions
below the viewport. After reducing the study header and bounding the body,
all action rows fit. No job body had horizontal overflow. At 740 × 600
the Records body needed 10 px of vertical scrolling in A and 67 px in B.
Data B needed 61 px. These distances apply to the example data only.

Ten scripted checks covered form validation, selection and quantities,
history and final Enter, per-label entry, warning review, field order,
review notes, offline and missing data, stopping a series, and empty or
invalid selections. They exercise a prototype. Production behavior still
needs integration tests with the planner and real input devices.

The sample uses immediate lookups and separate tasks. The actual operator
window must provide record selection and reload as well as history.
Before implementation, test a delayed lookup followed by an edit or Stop,
a scanner that sends repeated Enter, printer failure during a series,
large jobs and the return from a cancelled confirmation. Check the same
job in the editor and operator mode. Keep reservations and reprints in
the shared print model. A simulation cannot validate those guarantees.

See [ADR-0039](../adr/0039-print-job-model.md),
[ADR-0041](../adr/0041-prompted-fields-and-forms.md) and
[ADR-0044](../adr/0044-compact-dialogs.md). This study does not change
those decisions. The implementation tickets remain #237, #239 and #251.
