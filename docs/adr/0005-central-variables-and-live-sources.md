# ADR-0005: Central variables and live sources

- Status: Accepted
- Date: 2026-12-17
- Source: design interview, [handoff decision log](../handoff/00-decisions.md)

## Decision

Static labels require no connection. CSV, XLSX and SQL expose the same field-placement workflow. Retain source references and configuration. Refresh on reopening. Allow offline editing with provisional values. Define a variable once per document and reference it from text, barcodes and table cells. Support selected records and first-class counters without requiring a database.
