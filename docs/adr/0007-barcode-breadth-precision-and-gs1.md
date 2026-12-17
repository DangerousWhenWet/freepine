# ADR-0007: Barcode breadth, precision and GS1

- Status: Accepted
- Date: 2026-12-17
- Source: design interview, [handoff decision log](../handoff/00-decisions.md)

## Decision

Prioritize QR and Data Matrix while supporting as many 1D and 2D encodings as practical. GS1 is in scope for v1. Provide structured fields for compatible encodings. Support both drag resizing and explicit module dimensions, height where applicable and quiet zones. Validate at the actual output resolution.
