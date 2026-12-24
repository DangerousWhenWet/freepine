[Freepine user manual](README.md)

# Set the label size

Check the measurements on the package before you start. Freepine calls
the tape, roll or sheet you print on the *media*.

1. Choose **File → New**.
2. Select **Tape**, **Roll** or **Sheet** and choose the closest size.
3. For tape, enter the **Label length**.
4. Check the diagram and click **Create label**.

To change the size later, click a blank part of the label. Open
**Properties**. If you cannot see the panel, press **F4**. You can choose
another size under **From the library** or enter your own measurements.
Check the position of the elements after a size change.

## Tape and rolls

- **Tape** runs along the length of the design. On 24 mm tape,
  a **Length** of 50 mm gives a label 50 mm wide and 24 mm high.
  If you switch to another tape width, Freepine keeps the length.
- **Roll** uses the **Width** and **Height** of one label. For a roll
  with two labels side by side, set **Columns** to `2`. Check the
  margins and pitch under **Placement**.

## Sheets

You design one label. Freepine repeats it across the sheet when you print.
The page size describes the whole sheet, including the backing around the labels.

| Setting | What to measure |
| --- | --- |
| **Width**, **Height** | One label, without the gap. |
| **Page width**, **Page height** | The whole sheet. |
| **Columns**, **Rows** | Count the labels across and down. |
| **Left margin**, **Top margin** | From the sheet edges to the first label. |
| **Horizontal pitch** | From the left edge of one label to the left edge of the next. |
| **Vertical pitch** | From the top edge of one label to the top edge of the next. |

For example, if each label is 60 mm wide and the gap is 3 mm, enter
63 mm for **Horizontal pitch**. If Freepine rejects a larger size,
check that the pitch allows for it and the last label fits on the page.

**Slot order** sets the sequence. On a sheet with three columns and
two rows, the numbers start at the top left.

| Order | Top row | Bottom row |
| --- | --- | --- |
| **Row by row** | 1, 2, 3 | 4, 5, 6 |
| **Column by column** | 1, 3, 5 | 2, 4, 6 |

For example, if you used the top row, choose **Row by row** and
set **Start at slot** to `4` in the [Print dialog](print-batch.md).
Check the preview before you print.

## Save a size for reuse

1. Click the bookmark button beside **From the library**.
2. Enter a name that identifies the stock, such as `Blue 60 × 30 mm`.
3. Click **Save**. The size is now available on this computer.

If you change the measurements later, **Use library version** restores
the library settings. For a custom entry, **Update library** saves the
new measurements for future use. Save the label separately with **Ctrl+S**.
