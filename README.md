# open-label

An open-source desktop application to design and print labels.

Status: early design. Nothing works yet.

## Goals

- Edit labels with the quality of a word processor or desktop publishing tool.
- Make a quick one-off label, for example a Gridfinity bin label, without setup.
- Print variable data: serial numbers, part numbers and records from CSV, XLSX or SQL.
- Support many barcode types, with priority on QR, Data Matrix and GS1.
- Print to many printers: label tape, label rolls and sheets of labels.
- Run on Windows and Linux. macOS if practical.

The planned stack is Python with NiceGUI, a canvas in the browser layer, and a desktop window.

## Documentation

- [Development setup](docs/development.md)
- [File format](docs/file-format.md)
- [Make a release](docs/release.md) and [release keys](docs/release-keys.md)
- [Architecture decision records](docs/adr/README.md)
- [Design interview handoff](docs/handoff/README.md)

## License

Apache License 2.0. See [LICENSE](LICENSE).

The shipped Noto Sans font is under the SIL Open Font License 1.1. See
[src/open_label/fonts/](src/open_label/fonts/README.md).

The packages also contain third-party components under their own licences. Each
package lists them, with the licence texts, in `THIRD-PARTY-NOTICES.txt`.
