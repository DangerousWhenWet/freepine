# ADR-0012: Konva for the editor canvas

- Status: Proposed
- Date: 2026-12-17
- Source: spike #5, [`spikes/05-canvas/`](../../spikes/05-canvas/README.md)

## Context

ADR-0011 makes Python the only text layout engine. The browser canvas draws glyph
outlines and other paths from Python, shows selection handles and overlays, and reports
completed edits. Spike #5 built the same NiceGUI component on Konva 10 and Fabric 7 and
ran the same checks. Both passed all checks and both are fast enough with bitmap caching.

## Decision

Use Konva for the editor canvas.

- Konva groups are plain transform nodes with a top-left origin, like our model. Edits
  arrive as model values without coordinate conversion.
- `Konva.Shape` with a scene function draws Python's `Path2D` outlines directly.
- `Konva.Transformer` works on any node, including nested and multiple nodes.
- Vendor the ESM build (`lib/`) as a NiceGUI ES module. No npm build step.

## Consequences

- We write the selection logic ourselves: selection scope, entering groups, which
  elements are draggable. We need custom behaviour there anyway.
- The editor caches static elements as bitmaps (`node.cache()`) and redraws only what
  changes, for large sheets.
- Konva rotates in screen space. A child of a non-uniformly scaled group gets skew. We
  need a rule for non-uniform group scaling before M3 (decision issue #30).
- Konva's handles use mouse events on the window. Automated UI tests must send the
  compatibility mouse events as well as pointer events.

## Alternatives considered

- **Fabric 7.** Passed the same checks. Rejected: centre-based objects and group planes
  centred on bounding boxes need a matrix adapter in both directions, and keeping group
  planes stable needs an override of Fabric layout internals. Its main extra, built-in
  text editing, has no use under ADR-0011. Fewer releases and a larger bundle.
