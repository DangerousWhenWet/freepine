[Freepine user manual](README.md)

# Vary the content of a label

Use a counter to give each item a serial number. If you need a label for
the item and another for its box, print two copies. Both get the same number.

## Make a numbered label

Start with a [new 50 × 24 mm label](first-label.md#set-the-label-size)
without a data source. The first label will read `BOX-0007`.

1. Open **Data** and click **Counter**.
2. Set **Name** to `Serial`.
3. Set **Start** to `7`, **Step** to `1` and **Digits** to `4`.
4. Add a **Text** box. In **Properties**, find **Content**.
5. Replace the sample text with `BOX-`.
6. Click **Field** below the text. Choose **Serial** in the new row.
7. Check that the label reads `BOX-0007`. Widen the box if necessary.
8. Press **Ctrl+S** and save the label as `Boxes.fpine`.

![The Serial counter starts at 7. Four digits give BOX-0007.](images/serial.png)

**Step** sets the difference between numbers. **Digits** sets the minimum
width. Freepine adds zeros on the left. It keeps all the digits when the
number grows past `9999`.

To put the same number in a [barcode](barcodes.md), use **Serial** again.
Include the text `BOX-` in the barcode if the scanner must return the prefix too.

## Choose how many numbers to use

Open **Print**. Check **First number** before you send the job.

| Setting | Value | What you get |
| --- | --- | --- |
| **First number** | 7 | The first item is `BOX-0007`. |
| **Numbers** | 3 | The items are `BOX-0007`, `BOX-0008` and `BOX-0009`. |
| **Copies** | 2 | You get two of each, six labels in all. |

![The Print dialog shows three numbers, two copies each and a total of six labels.](images/numbers.png)

You can check this total without a printer. Click **Cancel** to leave the
numbers available for later.

With a [data source](data-sources.md), select records instead of setting
**Numbers**. Each record that prints gets one number, regardless of its
quantity. Check the selection in [Preflight](print-batch.md#check-the-job).

The preview uses no numbers.
**Test print** sends a real label but leaves the counter unchanged.
Keep test labels out of the batch to avoid duplicate numbers.

## Continue a series

On your first print, Freepine may warn that it found no print history.
For a new series, check the starting number before you click **Print anyway**.
If you used this label before, locate its state file first.

After you send the example job, **Next number** in **Data** is `10`.
To leave a gap, enter a higher value and press **Enter**. Freepine records
this change separately from the design. **Undo** does not reverse it.

Freepine reserves numbers before it sends a job to the print system.
If the job then fails, Freepine does not reuse the numbers automatically.
Some labels may already have come out. Check the printer, the queue and
[History](operator.md#check-a-previous-job) before you try again.

If you set **First number** below the next number, you can repeat a
serial number. For a replacement label, check the original job in
[Operator mode](operator.md) first.

## Keep the numbers with the design

For a saved label called `Boxes.fpine`, Freepine keeps the counter and
print history in `Boxes.fpine-state` in the same folder. That file can
contain values from print jobs.

- Close Freepine before you move or back up both files together.
- **File → Save as** starts a separate history. Use it for a new design.
- If an existing state file is missing or damaged, stop before printing. Check the
  last numbers you used against your records. A backup can predate the last job.
- To print the label from more than one computer, [put both files in one shared
  folder](shared-folders.md#print-the-same-label-from-more-than-one-computer).
  Do not use a folder that a program copies between computers, such as OneDrive.

## Other values that change

- For the date or time of the job, choose **Data → Field → Print date**
  or **Print time**. Insert the field as you did for **Serial**.
- To calculate a value from other fields, [use an expression](expressions.md).
- To ask for a lot code or weight when you print, [make a print form](print-forms.md).
