[Freepine user manual](README.md)

# Ask for values when a label prints

Some values are not known until the label prints, for example a lot code, a weight or the
operator's initials. A print form asks for them. Each input on the form is a field that you
can use in text and barcodes.

## Add an input

1. Open the **Data** panel and click **Print form**.
2. Click **Input**.
3. Set **Field** to the name of the field, for example `Lot`.
4. Set **Caption** to the text that the operator sees.
5. Choose the kind of value in **Input**, for example text, number or date.
6. In **Ask**, choose how often Freepine asks:
   - **Once per job**: one value for all labels.
   - **Each label**: a new value for each label.
7. Put the field into a text or a barcode on the label.

With **Required** on, the label cannot print while the input is empty. An input with a star
(*) is required. Click **Preview** to try the form. Answers in the preview are temporary.

## Remember the last entry

Turn on **Remember last entry** to fill in the value that was used last. By default,
**For each** is **All labels**: Freepine keeps one value for the input, and fills it in for
every record.

If the value belongs to a record, choose a field in **For each**. Freepine then keeps one
value for each value of that field.

For example, each bottle has its own lot code, and your CSV file has a `BottleNumber` column.
Set **For each** to **BottleNumber**. Freepine fills in the lot code of bottle 3 only when
bottle 3 prints again.

- A note below the input shows where the value comes from, for example "Remembered for
  BottleNumber 3. Check it."
- Freepine keeps the value when the label is sent to the printer.
- If the field in **For each** is empty for a record, nothing is filled in.
- Remembered values stay on this computer. They are not in the label file.
- If you remove a data source whose field is used in **For each**, the setting goes back to
  **All labels**. Freepine tells you before it removes the source.

## Print the labels one at a time or together

This setting is at the bottom of **Print form** when an input is asked for each label.

| Print | What happens | Use it when |
| --- | --- | --- |
| **Each label when complete** | Each label prints when you have entered its values. | You need each label at once, for example when you weigh boxes. |
| **All labels together** | Freepine holds the labels and prints them as one job after a review. | You print a set. It can save tape, and fills a sheet with labels. |

To print labels together:

1. Open the Print dialog, and choose the records and the printer.
2. Enter the values for the first label, then click **Next label**.
3. Do the same for each label. On the last label, click **Review**.
4. Check the list. To change a label, select it.
5. Click **Print**.

Nothing prints before the last step. If you cancel, or if Freepine stops, the values that you
entered are lost.

To change the records or the copies after the first label, start over.
The space and the cuts between labels are settings of the printer driver.
