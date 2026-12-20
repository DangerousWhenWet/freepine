# Printing study (#281)

Open [the interactive comparison](production.html) locally. Each task opens
on the layout selected in [ADR-0045](../adr/0045-print-forms.md). A and B
refer to each task separately. The study runs offline.

## How the views fit together

The six examples show different responsibilities. A user can print a
simple label without visiting each example.

| Where | Responsibility |
| --- | --- |
| Data panel | The designer defines what to ask and when. This is part of editing the label. |
| Print or Operator | Start one job. Print opens from the editor. Operator is a dedicated window with the same job controls and no design tools. |
| Records | Choose the input rows and quantities for a data-driven job. Keep rows to one line. Show brief warnings beside the list. |
| Preflight | Check the proposed output. Show the reason and outcome for each selected row. Return to Records to change the selection. |
| Per label | When the design requires individual values, replace the form in place for each label. Check the current values before sending. |

Run the checks even for a simple job. The study provides a review button
to demonstrate both views. A separate review step need not interrupt
a clean job. Warnings still require the applicable confirmation.

## Try a designer-defined form

1. In **Data panel**, select Host. Change the caption to Presenter and
   edit the help. Move it earlier. Check the highlighted preview.
2. Open **Operator**. Enter a name and press Enter. Focus follows the new
   order. Open History and return. The unfinished form should remain.
3. Enter `4021` for the event and press Enter. Focus moves to Print.
   Try `40` for malformed input and `9999` for an unknown event. Compare
   the blocking check with the missing value that needs confirmation.
4. The designer can enable **Operator · Print on final Enter** in Data
   for the operator example. Try the form again. The operator sees how
   Enter works. This setting starts off.
5. In **Per label**, confirm the job inputs. Enter Alex for the first
   badge and Lee for the second. Confirm each label. Stop before the third.
   Verify the sent count and the job context.

The event and guest names are sample content. The form renderer uses
the field definitions for captions, help, ordering, checks and focus.
The badge illustration and immediate lookup are specific to this sample.
Changing tasks starts a new job. Field edits persist until reload.

## Review a record-based job

- In **Records**, choose Ranges and enter `1-3,5`. With Qty enabled, expect
  five labels after skipping record 3. Search in Checked to narrow the list. Use Open to narrow
  the job. Switch to All and scroll the compact warnings independently.
  Choose **Review preflight**.
- In **Preflight**, compare the Check and Result columns. Record 2 has
  a zero quantity. Records 3 and 4 will be skipped. Record 5 will print
  clipped. Five selected records produce five labels from two records.
  Inspect a record. Choose **Edit records** to change the same job.
  The selection, filter, quantity settings and preview carry over.

## Scope

Records and Preflight share one job. The other examples illustrate
individual tasks. The simulation uses a fixed sample history, simple text
fields and an illustrated proof. It cannot validate real devices, delayed
lookups, persistent defaults, counter reservations or actual output.
The application must follow ADR-0039 and ADR-0041 for those behaviors.

The Qt WebEngine checks exercise both alternatives for all six tasks
at 1366 × 768, 960 × 680 and 740 × 600. They also cover keyboard entry,
history, invalid data, skipped rows, stopping a series, form edits across
tasks and the selected defaults. These checks apply to the study only.
