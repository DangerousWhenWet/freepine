# ADR-0019: Shape options and stacking controls

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #18
- Refines: [ADR-0003](0003-basic-shapes-and-imported-svg.md), [ADR-0004](0004-direct-editing-and-persistent-properties-panel.md)

## Context

ADR-0003 sets the shape palette and leaves polygons and styling open. ADR-0004 asks for
stacking controls and leaves their place open. Many label printers print black only at
180 to 300 dpi; others print greyscale or colour.

## Decision

### Shapes

- Rectangle, rounded rectangle, ellipse, line, arrow, and regular polygon.
- A regular polygon has an adjustable number of sides, from 3 to 12, and fits its box.
- A circle is an ellipse. Shift while resizing keeps the width and height equal.
- A line or arrow has two endpoints with their own handles, not a box.
- No freeform polygon and no path editor. Other artwork is imported as SVG (ADR-0003).

### Styling

- **Fill**: none, a solid colour, or a hatch pattern.
- **Hatch patterns** are vector geometry with spacing and line width in millimetres:
  lines (at an angle), cross-hatch and dots. They print sharply on every printer.
- **Stroke**: colour and width in millimetres. Pattern: solid, dashed or dotted.
- **Opacity**: fill and stroke colours each have an opacity from 0 to 100 %.
- **Corner radius** for rectangles.
- **Arrowheads** on the start, the end or both, with a size in millimetres.
- **The stroke is inside the box.** A closed shape's stroke lies inside its bounding box,
  so the box is the exact outer size of the shape. Lines and arrows are not boxes: their
  stroke is centred on the line.
- No gradients and no shadows.

### Grey and colour on black-only printers

Opacity and colours other than black need a conversion to dots on black-only printers.
How that works (threshold or dither, and dither patterns aligned to the printer's dots)
belongs to the printer profiles (#25). The preview shows the result at the printer's
resolution.

### Stacking controls

The actions are Bring to front, Bring forward, Send backward and Send to back. They work
within the parent group (stacking order is sibling order).

- An **Arrange** toolbar menu, which also holds Align and Distribute.
- Shortcuts: Ctrl+] forward, Ctrl+[ backward, Ctrl+Shift+] to front, Ctrl+Shift+[ to back
  (Cmd on macOS).
- A **context menu** on the canvas (right-click) with the stacking actions and cut, copy,
  paste, duplicate, group, ungroup and delete.
- Not in the Properties panel.

A layers panel (a list of elements in stacking order) was deferred. It came with #69: see
ADR-0042.

## Consequences

- The model gets shape elements with fill, stroke and pattern fields. Colours gain an
  alpha value.
- Skia and Konva must draw inside strokes, hatch patterns and opacity the same way. The
  scene computes the inset geometry, so both outputs draw the same paths.
- Printer profiles (#25) decide how grey and colour become dots.
