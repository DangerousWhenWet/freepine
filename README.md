# ![Freepine](docs/artwork/freepine.svg)

Freepine is a free, open-source label designer for Linux and Windows.
Design a single label or print a batch from a CSV file, an Excel file or a database.
You can also save labels as a PDF.

**Pre-release.** Freepine is not ready for daily use. The file format can change
until version 1.0.0, so a later 0.x version may not open a label that you save now.

![Freepine editing a parts label. The inspector shows the PartNumber field beside the label and its QR code.](docs/artwork/editor.png)

## Platform support

| Platform | Package | Printing |
| --- | --- | --- |
| Linux | AppImage | CUPS. Tested with a Brother PT-D600 tape printer. |
| Windows | Installer or portable ZIP | Installed printer drivers. Tested with a Brother PT-D600 tape printer and a Sharp office printer. |

Download a package from the [releases page](https://github.com/DangerousWhenWet/freepine/releases).
Freepine does not currently support macOS.

## Try the parts label

The label above uses the same part number for the text and the QR code.
You can try all four records without a printer.

1. Download [part-label-24mm.fpine](examples/part-label-24mm.fpine) and
   [parts.csv](examples/parts.csv) to the same folder.
2. In Freepine, choose **File → Open** and open `part-label-24mm.fpine`.
3. Select the part number on the label. Under **Content**, the green
   `PartNumber` field gets its value from the CSV file.
4. Click the right arrow beside **Record** at the bottom of the window.
   The label now shows a hex nut instead of a hex bolt. The QR code changes too.
5. Choose **Preview / PDF**. To save a PDF, select **This record** or **All records**, then **Save PDF**.

To run the example from source, follow the [setup instructions](docs/development.md).
Then run this command from the repository root.

```sh
.venv/bin/python -m freepine examples/part-label-24mm.fpine
```

On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

## Design and print labels

- Combine text, images, shapes and barcodes. Group elements or lock them in place.
- Mix text styles in one line. Embed fonts in the label file to use them on another computer.
- Read data from CSV and Excel files, SQLite, PostgreSQL, MySQL or MariaDB.
  You can also use ODBC. See [SQL sources](docs/development.md#sql-sources).
- Use expressions to calculate field values. Continue serial numbers across print jobs.
- Set up printer profiles and calibrate the label position.

Freepine keeps a recovery copy of unsaved changes.

Supported barcodes include QR Code, Data Matrix, Aztec, PDF417, Code 128, Code 39,
EAN-13, UPC-A, ITF-14, GS1-128, GS1 QR and GS1 Data Matrix.

## Print with a form

A print form asks for values when you print. For example, enter a date
once for the job and a different name for each label.

In **Data → Print form**, add an input. Use its field in a text element or
barcode. Choose **Once per job** or **Each label**. **Preview** lets you try
the form without printing.

Choose **Print** to enter values. In **Records**, select rows, set filters
or choose a quantity field. Use **Preflight** to see the check and result
for each selected record. A zero quantity prints no label. **Print anyway**
accepts warnings and skips invalid records.

<details>
<summary>Lookups and SQL queries with form inputs</summary>

For a lookup, type the key and press Enter or leave the field. Check the
read-only results for the displayed record. Wait for pending lookups to
finish. If no row matches, review the missing values before printing.

If the SQL query that supplies the records uses a prompted field, ask for it
once per job. Changing the input reads the records again and resets the
selection to the first row. Check **Records** before printing. The editor
preview keeps its own data.

</details>

## Operator mode

**Test print** sends a real label to the printer.

Choose **File → Operator** to print an existing design. You can also start
Freepine in Operator mode with `freepine run FILE.fpine`. The operator can
still access the editor.

Open **History** to see previous jobs for this label. Expand a series to
see which labels were sent, even if you stopped the run early.

**Reprint** uses the saved values and serial numbers with the current design.
Freepine warns you if the design changed. Check the destination printer
before you confirm the reprint.

## For users

- [Freepine user manual](docs/manual/README.md)
- [Sample labels](examples/)
- [Printer support](docs/printer-support.md)

## For developers

Freepine's implementation was developed with extensive AI assistance under the maintainer's direction.

- [Development setup](docs/development.md)
- [File format](docs/file-format.md)
- [Make a release](docs/release.md) and [release keys](docs/release-keys.md)
- [Architecture decision records](docs/adr/README.md)
- [Design interview handoff](docs/handoff/README.md)

## Community

Bug reports and suggestions are welcome in
[GitHub Issues](https://github.com/DangerousWhenWet/freepine/issues). Freepine does not
accept pull requests at this time. See [CONTRIBUTING.md](CONTRIBUTING.md). To report a
security problem in private, see [SECURITY.md](SECURITY.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).

The shipped Noto Sans font is under the SIL Open Font License 1.1. See
[src/freepine/fonts/](src/freepine/fonts/README.md).

The packages also contain third-party components under their own licences. Each
package lists them, with the licence texts, in `THIRD-PARTY-NOTICES.txt`.
