# Label Designer — Decision log

17 December 2026 · Design interview checkpoint · Reconciled with the original log through the printer adapter discussion.

**Resume here.** We agreed to start with system printer drivers and support roll and sheet media. Next decide how to place a batch on a partially used sheet. Can the operator select the first unused slot, skip arbitrary slots, or both? Then settle serial allocation on cancellation and retry.

Use this as the entry point for Codex and Claude Code. Confirmed decisions define product behavior. Proposed implementation details and open questions remain negotiable. Only explicitly identified release commitments have fixed timing. The accompanying archive contains the detailed notes and the unmodified first draft.

## Product direction

Build a general-purpose, open-source desktop label designer. Aim for the editing quality of Publisher or Word and the label workflows of NiceLabel and BarTender. A Gridfinity bin sticker should be quick to make. A batch of serialized part labels or a shipping checklist should use the same editor.

Windows and Linux are first-class targets. macOS is desirable where practical. The preferred approach is Python and NiceGUI with a browser-side canvas in a desktop shell. Keep pointer interaction local to the browser. Canvas library and packaging remain open.

## Confirmed decisions and rationale

### ADR-0001 — One template per document

One file describes one design. A job can print thousands of instances, including multiple instances per sheet. No compelling use case emerged for several independent designs in one file. A later workspace could organize related files.

### ADR-0002 — Composite elements

Support text, images, barcodes, geometric shapes, lines, tables and nested groups. Users can move, rotate, resize, copy and delete a group as a unit while retaining access to individual children. A barcode, caption and frame can travel together. Tables have manually defined rows and columns in v1. A fixed cell can contain a variable. Automatic row repetition is deferred.

### ADR-0003 — Basic shapes and imported SVG

Offer basic primitives and SVG import for more elaborate artwork. Rectangles, rounded rectangles, circles, ellipses, lines and arrows form the working palette. No freeform Bézier editor. Treat imported artwork as a single scalable image. Exact polygon and styling options remain open.

### ADR-0004 — Direct editing and persistent Properties panel

Edit text in place. Allow a bold literal prefix followed by a regular-weight database token in the same box. Keep the contextual panel visible for X/Y, dimensions, scale, rotation, formatting and binding details. Inspect tokens there. Offer a dedicated Dynamic Data Manager for advanced configuration. Stacking controls are desirable, with placement still open.

### ADR-0005 — Central variables and live sources

Static labels require no connection. CSV, XLSX and SQL expose the same field-placement workflow. Retain source references and configuration. Refresh on reopening. Allow offline editing with provisional values. Define a variable once per document and reference it from text, barcodes and table cells. Support selected records and first-class counters without requiring a database.

### ADR-0006 — Deep undo and redo

Use reversible commands for document edits. Aim for effectively unlimited undo during editing. A user should be able to undo a group transformation in one step. History retention, disk storage and memory limits remain open.

### ADR-0007 — Barcode breadth, precision and GS1

Prioritize QR and Data Matrix while supporting as many 1D and 2D encodings as practical. GS1 is in scope for v1. Provide structured fields for compatible encodings. Support both drag resizing and explicit module dimensions, height where applicable and quiet zones. Validate at the actual output resolution.

### ADR-0008 — Shared physical layout

Compute layout in millimeters and produce a common vector scene for preview, PDF and printing. Rasterize at the device boundary when needed. Zoom and display scaling must leave physical dimensions unchanged. The same engine determines glyph placement and line breaks across outputs.

### ADR-0009 — Hybrid fonts

Use system fonts by default. Allow embedding where permitted. Make missing fonts visible and allow editing with a marked substitute. Require explicit acknowledgement before printing with a substitution. Treat editable font packaging and PDF embedding as separate decisions.

### ADR-0010 — Broad printer support in phases

Start with OS drivers for thermal, laser, inkjet and other installed printers. Cover continuous rolls, die-cut media and adhesive sheets. Add direct device languages such as ZPL later. Breadth is a goal. Verify actual device and driver combinations before claiming compatibility.

## Open engineering choices

- Evaluate versioned JSON, asset packaging and migrations. Resolve credential references separately from the template.
- Compare Fabric and Konva for inline editing, transforms and browser integration. Evaluate NiceGUI native mode with pywebview.
- Define missing-data print behavior, counter persistence, duplicate copies, retries and partial failures.
- Decide printable-area handling, calibration, sheet slot order and barcode rounding policy.
- Select libraries, license, installers, testing matrix and release sequence. No implementation has been validated by these notes.
