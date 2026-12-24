# Freepine user manual

## Getting started

[Create your first label](first-label.md) for a drawer of M6 nuts.
You can save a PDF without a printer.

Try the [parts label example](../../README.md#try-the-parts-label) to see
how one CSV column supplies both the text and a QR code.

## Design a label

- [Set the label size](label-size.md) for tape, rolls or sheets.
- [Arrange the label](arrange.md) with guides, groups and layers.
- [Add text and images](text-images.md) and fit long names in a box.
- [Add barcodes](barcodes.md) with fixed text or a field.
- [Use a table](tables.md) to line up captions and values.

## Change the content for each label

- [Use a CSV file or database](data-sources.md) and look up values in another source.
- [Use an Excel file](excel.md) and choose a date format.
- [Vary the content](serial-numbers.md) with serial numbers, dates and times.
- [Calculate values with expressions](expressions.md) and print elements conditionally.
- [Choose an image from the data](images.md).
- [Ask for values when a label prints](print-forms.md).

## Print and reprint

- [Print a batch](print-batch.md) with selected records and quantities.
- [Use Operator mode](operator.md) to check history and reprint a job.
- [Troubleshoot labels](troubleshooting.md) with missing values, clipped text or alignment problems.
- [Check printer support](../printer-support.md) for your platform.

[Keep serial numbers safe](shared-folders.md) tells you how to print one label from more than
one computer, and what to do when the print history is missing or damaged.

## Reference

[Use Freepine from the command line](command-line.md) to check, export or print labels from a script.

### Required fields

If you need a part number on every label, turn on **Required** for that
field in **Data**. Freepine skips records with an empty part number.
Check [Preflight](print-batch.md#check-the-job) for the list of skipped records.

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
