# Label Designer — Decision Log

Status: working requirements, 2026-12-17. This document distinguishes agreed requirements from recommendations and unresolved decisions.

## Confirmed requirements
- Open-source, general-purpose WYSIWYG desktop label-design application, comparable in editing experience to NiceLabel and BarTender and in polish to Microsoft Word/Publisher.
- Cross-platform: Windows and Linux first-class; macOS desirable if practical.
- Personal uses include Gridfinity workshop bin labels; industrial applications include barcodes, part numbers and serial numbers. Not specific to any employer's internal workflow.
- Preferred development approach: Python/NiceGUI application shell and browser-side canvas component for responsive editing; avoid a TypeScript-heavy application where possible. Native desktop packaging (NiceGUI native/pywebview) to be evaluated.
- Professional editor features: object manipulation, rulers/guides, snapping, grouping, alignment, typography, keyboard shortcuts, zoom, and deep undo/redo.
- Static label designs and variable-data label templates must both work.
- Unified data-source experience: CSV, XLSX, SQL (potential ODBC) expose fields identically to the editor; users bind text/barcode objects to named fields.
- Saved template retains data-source configuration/reference; reopening reloads current CSV/XLSX records or re-queries SQL.
- If data unavailable, bound objects show configurable provisional/placeholder values, without blocking editing.
- Batch printing over selected records and internal counters/serial-number generation are required.
- Undo/redo is extremely important; command-stack architecture is the intended direction.
- No strong format preference; versioned human-readable JSON is a provisional recommendation, not a hard requirement.
- Extensive Markdown architecture/requirements notes are required as a reusable design bible for Codex/Claude Code.

## Provisional architecture (not yet finalized)
- Domain model independent of UI canvas, data-source connectors and printing.
- Presentation: NiceGUI shell plus browser-side canvas (Konva/Fabric undecided).
- Application services: document session, commands, print jobs, data refresh.
- Domain: LabelDocument, LabelElement, DataBinding, DataSourceDefinition, CounterDefinition.
- Infrastructure adapters: CSV/XLSX, SQL/ODBC, PDF/SVG, OS printing.
- Patterns under consideration: Command (undo/redo), Adapter (sources/printers), Strategy (renderers/encoders), Composite (groups).
- Security principle: saved SQL connection references must not expose plaintext passwords; credential storage design pending.

## Open decisions
- Object model details, document and element schema, units, styles, grouping, page/sheet layout.
- Canvas technology, rendering fidelity and print pipeline.
- How data-source identities, query parameters, schema changes and credential references persist.
- Counter lifecycle and transaction semantics (preview versus printed, retry and cancellation).
- Undo history scope, coalescing, memory caps and persistence.
- Printing capabilities: drivers, label rolls versus sheets, printer languages, calibration.
- Packaging, testing, plugin extension points, license and release strategy.
