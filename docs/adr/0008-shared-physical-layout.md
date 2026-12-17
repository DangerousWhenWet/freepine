# ADR-0008: Shared physical layout

- Status: Accepted
- Date: 2026-12-17
- Source: design interview, [handoff decision log](../handoff/00-decisions.md)

## Decision

Compute layout in millimeters and produce a common vector scene for preview, PDF and printing. Rasterize at the device boundary when needed. Zoom and display scaling must leave physical dimensions unchanged. The same engine determines glyph placement and line breaks across outputs.
