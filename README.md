# Freepine

An open-source desktop application to design and print labels.

Status: pre-release (version 0.0.1rc1). It is not ready for daily use yet. The file
format can still change before the first release.

## What works now

- An editor for labels: text, barcodes, images, shapes, lines and groups, with undo.
- Text with mixed styles, shaped with HarfBuzz. Fonts can be included in the document.
- Barcodes: QR, Data Matrix, Aztec, PDF417, Code 128, Code 39, EAN-13, UPC-A, ITF-14,
  GS1-128, GS1 QR and GS1 Data Matrix.
- Variable data from CSV files and from SQLite, PostgreSQL, MySQL or MariaDB. Serial
  numbers that continue from one print job to the next.
- A print preview, and PDF export from it.
- Printing through CUPS on Linux, with printer profiles and calibration. It was tested
  with a Brother PT-D600 label tape printer.
- Crash recovery: the app keeps a copy of unsaved changes.
- Packages: an AppImage for Linux, and an installer and a portable zip for Windows.

## Platform support

| Platform | Status |
| --- | --- |
| Linux | Editor, PDF export and CUPS printing. |
| Windows | Editor and PDF export. Printing through Windows printer drivers is not done yet (#89). Until then, export a PDF and print it. |
| macOS | Not supported now. Planned only if practical. |

## Goals

These are not done yet:

- Edit labels with the quality of a word processor or desktop publishing tool.
- Make a quick one-off label, for example a Gridfinity bin label, without setup.
- Variable data from XLSX files.
- Print to many printers: label tape, label rolls and sheets of labels.

## Try it

Set up a development environment as described in
[docs/development.md](docs/development.md). Then open the sample label:

```sh
.venv/bin/python -m freepine examples/part-label.fpine
```

## Print with a form

In **Data → Print form**, add an input. Use its field in a text element or
barcode. Choose **Once per job** or **Each label**. **Preview** lets you try
the form without printing.

Choose **Print** to enter values. In **Records**, select rows, set filters
or choose a quantity field. Use **Preflight** to see the check and result
for each selected record. A zero quantity prints no label. **Print anyway**
accepts warnings and skips invalid records.

A prompt default can use an expression. Quote text such as `'Hello'`.
Use a field name to take a value from a lookup. Try the expression in
**Preview**. A typed answer takes priority over a remembered answer, and
both take priority over the default. An empty default leaves the provisional
text on the editor canvas.

For a lookup, type the key and press Enter or leave the field. Check the
read-only results for the displayed record. Wait for pending lookups to
finish. If no row matches, review the missing values before printing.

If the SQL query that supplies the records uses a prompted field, ask for it
once per job. Changing the input reads the records again and resets the
selection to the first row. Check **Records** before printing. The editor
preview keeps its own data.

Choose **File → Operator** for the print-only view. You can also start it
directly with `freepine run FILE.fpine`. Operator mode simplifies the
interface. It does not restrict access to the editor. The History tab shows
jobs saved for this label. Choose **Reprint** to review the destination printer
and send the saved values and numbers with the current design. The confirmation
warns you if the design changed. **Test print** sends a real label to the printer.

## Documentation

- [Development setup](docs/development.md)
- [Sample labels](examples/)
- [File format](docs/file-format.md)
- [Make a release](docs/release.md) and [release keys](docs/release-keys.md)
- [Architecture decision records](docs/adr/README.md)
- [Design interview handoff](docs/handoff/README.md)

## License

Apache License 2.0. See [LICENSE](LICENSE).

The shipped Noto Sans font is under the SIL Open Font License 1.1. See
[src/freepine/fonts/](src/freepine/fonts/README.md).

The packages also contain third-party components under their own licences. Each
package lists them, with the licence texts, in `THIRD-PARTY-NOTICES.txt`.
