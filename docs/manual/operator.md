[Freepine user manual](README.md)

# Use Operator mode

Use Operator mode to print a saved design or check an earlier job.
It keeps the editing tools out of the way. Anyone who can start Freepine
can still open the editor.

## Print a saved design

1. Open the label and choose **File → Operator**.
2. In **Job**, check the destination printer and the stock size.
3. In **Records**, click **Read again** if the source data changed.
   Check the selected rows and quantities.
4. Complete any [print form](print-forms.md). Check remembered values
   against the item in front of you.
5. [Check the job](print-batch.md#check-the-job) before you print.

You can also start directly in Operator mode from the
[command line](command-line.md).

```sh
freepine run "Parts bin.fpine"
```

## Check a previous job

Open **History**. Freepine shows the newest jobs first. Match the time,
printer, records and numbers to the job you need. Expand a series to
check individual labels, especially if you stopped partway through.

| Result | What to check |
| --- | --- |
| **Sent** | The print system accepted the job. Check the physical labels. A printer can still jam or run out of stock. |
| **Failed** | Read the error. Check the printer and queue before you try again. Freepine keeps any numbers it reserved. |
| **Unknown** | The print system did not answer in 60 seconds, or Freepine stopped before it answered. The labels can still come out. Check the queue and count the labels. |

If you cannot tell which numbers came out, set the batch aside until
you can account for them. Sending the job again could produce duplicates.

## Reprint a job

A reprint uses the saved values and serial numbers with the **current design**.
For example, if you moved the barcode after the original job, the replacement
uses its new position.

1. In **Job**, choose the printer you want to use now.
2. Open **History** and find the original entry.
3. Click **Reprint…**. Check the label count and destination. A single
   entry can contain several labels.
4. Check any warning about a changed design. If you need an exact copy
   and cannot verify the design, click **Cancel**.
5. Click **Reprint** to send the labels. Freepine assigns no new numbers.

**No stored labels** means the entry has no saved labels to send again.
If the entire history is missing, check that you opened the right file
and that its [state file](serial-numbers.md#keep-the-numbers-with-the-design)
is beside it.
