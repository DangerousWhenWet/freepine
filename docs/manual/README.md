# Freepine user manual

## Getting started

[Quickstart — Create your first label](first-label.md) walks you through making a drawer
label and saving a PDF. You can follow along without a printer.

If you already have a list of parts, try the
[parts label example](../../README.md#try-the-parts-label).
It shows how to use one CSV column for both text and a QR code.

## Tasks

[Ask for values when a label prints](print-forms.md) shows how to make a print form, remember
a value for each record, and print a set of labels together.

[Use an Excel file](excel.md) shows how to print labels from a workbook.

[Tables](tables.md) shows how to put names and values in rows and columns.

[Images that change with the data](images.md) shows how to print a different mark or photo on
each label.

[Keep serial numbers safe](shared-folders.md) tells you how to print one label from more than
one computer, and what to do when the print history is missing or damaged.

## Reference

[Calculate values with expressions](expressions.md) lists the operators, functions and date
codes that you can use in computed fields and conditions, with examples.

[Use Freepine from the command line](command-line.md) tells you how to print and check labels, and
how to write them to PDF or PNG files, from a script.

### Required fields

A label can print with an empty field after a warning. If a label makes no sense without a
value, for example a part number, turn on **Required** for the field in the **Data** panel.
Freepine then skips each record where the field is empty.

The Print dialog lists the skipped records, and prints the others after you click
**Print anyway**. The field does not have to be on the label.

### Units

Lengths are in millimetres. To use inches, points or printer dots, click **mm** at the bottom
of the window and choose a unit. It applies to the Properties panel, the rulers, the guides
and the arrow keys, for every label on this computer.

- A change of the unit does not change a label. Files always store millimetres.
- Printer dots need a printer. Their size is that of the printer chosen under
  **Printable area**.
- An arrow key moves an element by 0.1 mm, 0.005 in, 0.25 pt or 1 dot. With **Shift**, it
  moves 10 times as far.
- The width of a tape in a description, such as "12 mm tape", and the calibration of a
  printer are always in millimetres.

## Planned chapters

| Chapter | Tasks |
| --- | --- |
| Set the label size | Choose tape, rolls or sheets. Save a custom size for reuse. |
| Arrange the label | Move, align, group and lock items. |
| Add text and images | Format text, fit long names in a box and add a logo. |
| Add barcodes | Choose a barcode type and set the value to encode. |
| Use a CSV file or database | Connect a data source, insert fields and check individual records. |
| Vary the content | Add serial numbers and calculate values. |
| Print a batch | Choose a printer, check the preview and select records and copies. |
| Use Operator mode | Print a saved design, check job history and reprint a label. |
| Troubleshoot labels | Find missing data, fix clipped text and check print alignment. |
