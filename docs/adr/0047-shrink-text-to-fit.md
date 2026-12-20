# ADR-0047: Shrink text to fit

- Status: Accepted
- Source: #240
- Refines: preflight text fit (#239, ADR-0045)

## Context

A text box has one size. Data varies: a short part name fits at 10 pt, a long description
does not. Text that does not fit prints past the box. Users want long values to become
smaller automatically, but not unreadable.

## Decision

- A text element has an optional `shrink_min`, in points.
- Without it, nothing changes.
- With it, each record uses the largest size that fits the box. The largest is the style's
  size. The smallest is `shrink_min`. Sizes are tried in steps of 0.1 pt.
- "Fits" means: every line is at most as wide as the box, and the lines are at most as tall
  as the box. The search is binary: a smaller size fits at least as well, apart from rare
  wrapping cases.
- Runs with their own size shrink by the same factor, so their proportions stay.
- Text that does not fit at `shrink_min` prints at `shrink_min` and overflows. The inspector
  and preflight say "even at N pt".
- A `shrink_min` at or above the style's size has no effect.
- The editor, the preview, the print and preflight use the same layout, so they agree.
- In the inspector: **Shrink to fit** and the smallest size (default: half the size, at most
  6 pt).

## Consequences

- One text box handles short and long values.
- Each record can print at a different size. The proof and the preview show it.
- Each record that does not fit at full size needs several layouts, about eight. The
  preflight cache keeps results by element and text.

## Alternatives

- **A fixed list of sizes.** Coarse steps leave unused space.
- **Shrink without a minimum.** Text could become unreadable without a warning.
- **Scale the box content as a picture.** Distorts the text and its line breaks.
