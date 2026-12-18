# ADR-0013: Scaling a group resizes its children

- Status: Accepted
- Date: 2026-12-17
- Source: decision issue #30, found in spike #5 (check 5)

## Context

A group scaled in one direction only, with a rotated child inside, needs skew to describe
the result. Konva then writes skew into the child. Fabric keeps the child without skew but
shears it on screen. A sheared barcode or text box is wrong on a label: a barcode can become
unreadable.

## Decision

Scaling a group does not store a scale on the group. When the user scales a group, the
editor resizes the children instead:

- Child positions inside the group scale with the group.
- Each child gets a new size that follows its own rules. Shapes and images change width and
  height. Text boxes change their box size and keep their font size unless the user asks to
  scale text. Barcodes keep their module rules and recompute their size.
- A rotated child keeps its rotation and its shape. Its box becomes the size that fits the
  scaled area.
- Groups keep scale 1. Elements have no skew.

## Consequences

- The model needs no skew and no full affine matrix per element.
- The editor converts a group transform gesture into one command that changes the children
  (one undo step, ADR-0006).
- The canvas shows the group stretching during the gesture. At the end, Python resizes the
  children and sends the result back. The final display can differ slightly from the
  stretched preview, for example for rotated children and barcodes.
- Each element type needs a resize rule. Barcodes and text need their own.

## Alternatives considered

- Full affine matrix with skew per element. Rejected: skewed text and barcodes are not
  useful on labels, and every renderer must support skew.
- Non-uniform group scale, but forbid rotating children inside such groups. Rejected:
  surprising restriction.
