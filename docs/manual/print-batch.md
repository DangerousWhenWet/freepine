[Freepine user manual](README.md)

# Print a batch

A record is one row of your data. A copy is one label for that record.
You can check the selection and quantities before you send anything to the printer.

## Try two records

Open the [parts label](../../README.md#try-the-parts-label). Keep
`parts.csv` in the same folder as the label.

You can follow these steps without a printer. If Freepine lists no printers,
skip step 2.

1. Click **Print** or press **Ctrl+P**.
2. In **Job**, choose the **Printer**. Check the label size against the stock
   in the printer.
3. Open **Records** and choose **Ranges**.
4. Enter `2-3`. Leave **Quantity per record** at **Use Copies**.

   ![The range 2-3 selects two records. The preview shows the hex nut.](images/records.png)

5. In **Job**, set **Copies** to `2`.
6. Open **Preflight**. Check for two copies each of records 2 and 3.
   The total should be four labels.

   ![Preflight shows two records with a quantity of two each.](images/preflight.png)

Click **Cancel** to end the exercise. For a PDF of the whole example,
use **Preview / PDF → All records → Save PDF** in the editor.

## Choose the records

If you changed the source file, save it and click **Read again** in
**Records**. Check the rows again, especially if their order changed.

| Choose | To print |
| --- | --- |
| **This record** | The row you selected in the editor. |
| **All** | Every row that meets the filters. |
| **Ranges** | Rows by number. For example, `1, 3-4` selects the first, third and fourth records. |
| **Checked** | Only the rows you check in the table. |

**Search records** helps you find rows to check. A search alone does
not change which records print.

To narrow the selection, click **Filter**. Choose a field and a comparison,
then enter a value if needed. For example, select **All** and filter
**PartNumber** by **Equals** `PN-0042`. Only the fourth record remains.
Each record must pass every filter.

## Set a different quantity for each record

1. In the editor, add a [field](data-sources.md) for the quantity column.
   You can leave it off the label.
2. Open **Print → Records**.
3. In **Quantity per record**, choose that field. It replaces **Copies**.

A quantity of `3` gives three labels. A quantity of `0` gives none.
Use whole numbers from 0 to 10,000. Freepine flags an empty or invalid
quantity in **Preflight**.

If a form asks for a weight on **Each label**, enter three weights for
a quantity of `3`. With **Copies** set to `3`, you enter one weight and get
three identical labels.

To reuse these settings, click **Use quantity and filters as label defaults**
in the editor's Print dialog. Save the design. Choose the rows again for each job.

## Check the job

1. Complete any [print form](print-forms.md). Wait for lookups to finish.
2. Open **Preflight**. Check the quantity and result for each record.
   **Zero quantity** and **Skip** both mean that the record will produce no labels.
3. Return to **Job**. For a partly used sheet, set **Start at slot** to
   the first unused position in the [slot order](label-size.md#sheets).
4. Check the preview, printer, total and any [serial numbers](serial-numbers.md).
   Use the arrows to check more of the job.

Preflight checks the data for each selected record. To check the layout
of every record, use [validate](command-line.md#check-a-label).

**Test print** sends a real label. It does not advance serial numbers.

If you need every record, correct any [problems](troubleshooting.md) first.
**Print anyway** accepts warnings and skips invalid records. A label with a
missing optional value can still print.

When the job is correct, click **Print**. For more than 10,000 labels,
Freepine asks you to confirm the total and printer. Check the output before
you start another job.
