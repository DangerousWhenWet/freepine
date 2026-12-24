# Architecture decision records

ADR means Architecture Decision Record. Each file records one decision: its context, the
decision, its consequences and the alternatives. A decision can change. To change one, add a new ADR
that supersedes the old one, and set the old status to `Superseded by ADR-NNNN`.
Do not rewrite the text of an accepted ADR, except to fix typos or links.

Status values: `Proposed`, `Accepted`, `Superseded by ADR-NNNN`, `Rejected`.

Use the next free number. File name: `NNNN-short-title.md`.

| ADR | Title | Status |
| --- | --- | --- |
| [0001](0001-one-template-per-document.md) | One template per document | Accepted |
| [0002](0002-composite-elements.md) | Composite elements | Accepted |
| [0003](0003-basic-shapes-and-imported-svg.md) | Basic shapes and imported SVG | Accepted (refined) |
| [0004](0004-direct-editing-and-persistent-properties-panel.md) | Direct editing and persistent Properties panel | Accepted (refined) |
| [0005](0005-central-variables-and-live-sources.md) | Central variables and live sources | Accepted |
| [0006](0006-deep-undo-and-redo.md) | Deep undo and redo | Accepted (refined) |
| [0007](0007-barcode-breadth-precision-and-gs1.md) | Barcode breadth, precision and GS1 | Accepted |
| [0008](0008-shared-physical-layout.md) | Shared physical layout | Accepted |
| [0009](0009-hybrid-fonts.md) | Hybrid fonts | Accepted |
| [0010](0010-broad-printer-support-in-phases.md) | Broad printer support in phases | Accepted |
| [0011](0011-python-is-the-text-layout-engine.md) | Python is the text layout engine | Accepted |
| [0012](0012-konva-for-the-editor-canvas.md) | Konva for the editor canvas | Accepted |
| [0013](0013-group-scaling-resizes-children.md) | Scaling a group resizes its children | Accepted |
| [0014](0014-zint-encodes-barcodes.md) | zint encodes barcodes | Accepted |
| [0015](0015-document-file-format.md) | Document file format | Accepted |
| [0016](0016-format-version-1-until-first-release.md) | Format version 1 until the first release | Superseded by [0051](0051-0x-releases-are-pre-releases.md) |
| [0017](0017-media-model.md) | Media model for tape, rolls and sheets | Accepted |
| [0018](0018-undo-history-and-recovery.md) | Undo history limits, typing steps and crash recovery | Accepted |
| [0019](0019-shapes-and-stacking-controls.md) | Shape options and stacking controls | Accepted |
| [0020](0020-images-and-svg-drawing.md) | Images and SVG drawing | Accepted |
| [0021](0021-printer-profiles.md) | Printer profiles: printable area and calibration | Accepted, partly superseded by 0022 |
| [0022](0022-printable-area-in-the-editor.md) | The printable area in the editor | Accepted |
| [0023](0023-dots-for-black-only-printers.md) | Freepine makes the dots for black-only printers | Accepted |
| [0024](0024-font-embedding-and-packaging.md) | Font embedding and packaging | Accepted |
| [0025](0025-provisional-values-test-prints-and-missing-data.md) | Provisional values, test prints and missing data | Accepted |
| [0026](0026-counters.md) | Counters | Accepted, storage superseded by 0036 |
| [0027](0027-first-data-manager.md) | The first version of the data manager | Accepted |
| [0028](0028-sql-sources.md) | SQL sources | Accepted |
| [0029](0029-symbologies-gs1-and-dot-rounding.md) | Symbologies, GS1 and dot rounding | Accepted |
| [0030](0030-packaging-installers-and-updates.md) | Packaging, installers and updates | Accepted |
| [0031](0031-on-premises-ci-releases-and-signing.md) | On-premises CI, releases and code signing | Partly superseded by 0032 |
| [0032](0032-windows-build-runner.md) | A Windows VM builds, tests and signs the Windows packages | Accepted |
| [0033](0033-release-signing-keys.md) | Release signing keys: two minisign keys, stored offline | Accepted |
| [0034](0034-editor-theme.md) | Shared inspector theme | Accepted |
| [0035](0035-tool-rail.md) | Tool rail workspace | Accepted |
| [0036](0036-label-state-file.md) | A state file next to each label for counters and print history | Accepted |
| [0037](0037-driving-and-lookup-sources.md) | One driving source and lookup sources | Accepted |
| [0038](0038-table-element.md) | Table element | Accepted |
| [0039](0039-print-job-model.md) | Print jobs: record selection, quantity per record and operator mode | Accepted |
| [0040](0040-expressions.md) | Expressions, computed fields and conditional elements | Accepted |
| [0041](0041-prompted-fields-and-forms.md) | Prompted fields and operator input forms | Accepted |
| [0042](0042-lock-and-do-not-print.md) | Locked and do-not-print elements, and hiding while editing | Accepted |
| [0043](0043-data-bound-images.md) | Images chosen by data | Accepted |
| [0044](0044-compact-dialogs.md) | Compact dialogs | Accepted |
| [0045](0045-print-forms.md) | Print forms and record review | Accepted |
| [0046](0046-project-name-freepine.md) | Project name Freepine | Accepted |
| [0047](0047-shrink-text-to-fit.md) | Shrink text to fit | Accepted |
| [0048](0048-copies-with-per-label-prompts.md) | Copies with per-label prompts | Accepted |
| [0049](0049-held-labels-and-values-per-record.md) | Per-label prompts: print together, and remember values per record | Accepted |
| [0050](0050-python-forms-in-expressions.md) | Python functions, text methods, subscripts and powers in expressions | Accepted |
| [0051](0051-0x-releases-are-pre-releases.md) | 0.x releases are pre-releases, and 1.0.0 freezes the file format | Accepted |
| [0052](0052-excel-sources.md) | Excel sources | Accepted |
| [0053](0053-encrypted-database-connections.md) | Encrypted database connections | Accepted |
