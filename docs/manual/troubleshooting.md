[Freepine user manual](README.md)

# Troubleshoot labels

For a batch, open **Print → Preflight**. Find the record number and read
**Check**, **Result** and **Details**. Use that record in the editor
while you work on the problem.

## A value is missing or out of date

- Open **Data**. Check the file name, column heading and record count.
  Save changes to the source file, then click the circular arrow beside it.
- If the source is a database, check the query results and the row limit.
  On a different computer, Freepine may ask for the password again.
- If a [lookup](data-sources.md#look-up-a-value-in-a-second-file) has no
  match, compare the two keys. For example, `007` and `7` differ.
- For a missing picture, check [how Freepine chooses an image](images.md).

A warning about an empty field can leave a blank space on a printed
label. Turn on **Required** in **Data** if Freepine must skip that record.

## A record does not print

1. In **Records**, check the selection and each filter.
2. Check **Quantity per record**. A zero leaves the record out.
3. In **Preflight**, look for **Skip**. Correct the value in the source
   and click **Read again** in **Records**.
4. Check the selection and the new total before you print.

If an entire job appears to be missing, check the printer queue and
[History](operator.md#check-a-previous-job) before you send it again.

## Text or an image is cut off

Open **Preview / PDF** for the affected record. If text already extends
past its box, [adjust the text](text-images.md#fit-long-names).
If an element disappears, check **Do not print** and **Print when** in
**Properties**. Check the same settings on its group.

If the preview looks correct but the printer cuts off an edge, open
**Printable area** in the editor. Select the printer and turn on
**Show printable area**. Move the content inside the boundary.
If Freepine says the area is unknown, check the printer's margins.

## The print is in the wrong place

| What you see | What to check |
| --- | --- |
| The whole design is too large or too small. | Match the [label size](label-size.md) and driver settings. For a PDF, print at 100% or actual size. |
| Every label on a sheet is off by the same amount. | Check the page orientation and the top and left margins. |
| The error grows across a row or down a column. | Check the horizontal or vertical [pitch](label-size.md#sheets). Include the gap between labels. |
| The first label is in the wrong place on a partly used sheet. | Check **Slot order** and **Start at slot**. |

### Calibrate tape or a single column of labels

Use calibration for a consistent offset on one printer and stock size.
Freepine does not offer this calibration for sheets or rolls with several
labels side by side.

1. In the editor, open **Print**. Select the printer and check the media.
2. Click **Calibrate**. Check **Current values** before you change them.
3. Load the correct stock. Click **Print calibration label** to send a real label.
4. Hold the label as shown in the editor. Find the first whole block
   on each scale.
5. Enter the **Scale reading** for that block. Measure from the edge of
   the stock to the block and enter the **Measured gap**.
6. Use millimetres for both values. Check the result and click **Save**.

For example, one step past 1 on the top scale gives a reading of 1.25 mm.
If the ruler shows 1.50 mm from the edge, enter 1.50 for the gap.

## No printer appears

Check whether your operating system lists the printer. Freepine uses
CUPS on Linux and installed printer drivers on Windows. After you add
a printer, click the refresh button beside **Printer**. See
[Printer support](../printer-support.md) for tested combinations.

## Recover unsaved work

If Freepine offers a recovery copy at startup, check the name, time
and folder. Click **Restore** to inspect the design. Save the changes
you want to keep. Check the [counter and print history](serial-numbers.md#keep-the-numbers-with-the-design)
separately before printing numbered labels.
