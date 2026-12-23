[Freepine user manual](README.md)

# Use an Excel file

Freepine can print one label for each row of an Excel sheet. It reads `.xlsx` and `.xlsm`
files. It does not change them.

## Link the file

1. Put the column names in the first row of the sheet, for example `PartNumber` and `Price`.
2. In Freepine, open the **Data** panel and click **Link file**.
3. Choose the Excel file.
4. If the file has more than one sheet, select one and click **Use sheet**.
5. Click **Field** and choose a column. Put the field into a text or a barcode.

After you change and save the file in Excel, click **Refresh** beside the source. To use
another sheet, click the pencil.

On Windows, Freepine asks before it reads a file from a network folder that a label names.
Click **Allow this folder** only if you know the server. It does not ask if you linked the file
yourself on this computer, or if the label is in the same shared folder.

## What prints

A label shows what Excel shows. If a cell contains 42 and Excel shows `0042`, the label has
`0042`.

- **Expressions and quantities** use the value behind the text. A price that shows as
  `$1,234.50` is the number 1234.5.
- **Formulas** give the result that Excel saved. Freepine does not calculate them.
- **Hidden and filtered rows** are records too. Choose the rows to print in the Print dialog.
- **Cells with an error**, such as `#N/A`, are missing data. Freepine warns you before it
  prints them.

## Choose a date format

Excel's default short date looks different on each computer, for example `12/23/2026` or
`23.12.2026`. When you add a field from such a column, Freepine sets it to `2026-12-23` and
opens the **Date format** setting. Choose another format there, or **Custom** for your own
pattern: `%d %b %Y` gives `23 Dec 2026`. The [expressions page](expressions.md#dates) lists the
codes. The label then prints the same on every computer.

If a column has a fixed date format in Excel, the field uses it. To change it, set **Format**
to **Date**.

## If the file does not open

| Message | What to do |
| --- | --- |
| It is an old Excel file or has a password. | In Excel, save it as `.xlsx` without a password. |
| It has no sheet with this name. | The sheet has a new name. Click the pencil and select it. |
| A formula has no saved result. | Open the file in Excel and save it. |
| It has more than 100,000 records. | Split the sheet. Freepine never leaves out rows. |
