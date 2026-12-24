# ADR-0038: Table element

- Status: Accepted
- Date: 2026-12-20
- Source: #232, format review #253
- Refines: [ADR-0002](0002-composite-elements.md)

## Context

ADR-0002 promises tables in v1: manually defined rows and columns, and a fixed cell can
contain a variable. Automatic row repetition is deferred. The model has no table element
yet. The maintainer confirmed tables for v1 on 2026-12-20, with text-only cells and merged
cells.

Typical label tables: a specification block (name and value pairs), a nutrition or
material table, a header row with a title across the table.

## Decision

### A table is one element

- A `table` element has a position and a rotation like other elements. Its size is the sum
  of its column widths and row heights.
- It has a list of columns (each with a width) and a list of rows (each with a height).
  Sizes are fixed. A row does not grow with its text: label sizes are fixed.
- Limits: 1 to 26 columns, 1 to 100 rows.

### Cells

- A cell is a small text box. It has runs (literal text and fields, as in a text element),
  and optionally its own text style, alignment, vertical alignment, padding and fill.
  Missing values come from the table's defaults.
- A cell can span columns and rows (`column_span`, `row_span`). The cells under a span are
  not stored.
- Cells are stored sparsely: only cells with content, a span or a setting of their own. An
  empty cell without settings is not in the file.
- Text in a cell wraps and aligns as in a text element. Text that does not fit is
  overflow: the editor shows it (#199) and preflight lists it (#239). The shrink to fit
  option (#240) applies to cells too.
- Cells hold text only. Barcodes and images are placed over the table, as other elements.

### Borders

- The table has three strokes: the outer border, the lines between rows, and the lines
  between columns. Each uses the existing stroke model and can be off.
- A cell can turn off its own top, right, bottom or left line, for example to remove the
  line under a title. Other per-cell border styles are left for later.
- Lines are centred on the grid lines. The outer border lies inside the table box, as the
  stroke of a shape (ADR-0019).
- On black-only printers, line widths and positions are rounded to dots, as for shapes and
  lines (ADR-0023).

### What the file stores

```json
{"type": "table", "id": "…", "x": 5, "y": 5, "rotation": 0,
 "columns": [{"width": 18}, {"width": 30}],
 "rows": [{"height": 5}, {"height": 5}, {"height": 5}],
 "style": {"family": "Noto Sans", "size": 7},
 "padding": 0.5, "align": "left", "vertical_align": "middle",
 "outer": {"width": 0.3}, "row_lines": {"width": 0.2}, "column_lines": {"width": 0.2},
 "cells": [
   {"row": 0, "column": 0, "column_span": 2, "align": "center",
    "style": {"weight": 700}, "bottom": false, "runs": [{"type": "literal", "text": "Specification"}]},
   {"row": 1, "column": 0, "runs": [{"type": "literal", "text": "Part"}]},
   {"row": 1, "column": 1, "runs": [{"type": "variable", "variable": "f-part"}]}
 ]}
```

The model checks that every cell is inside the grid, that spans do not overlap, and that
the variables exist.

### Editing

- Select, move, rotate and resize a table like other elements. Resizing scales the column
  widths and row heights. The font size stays, as for text boxes (ADR-0013).
- Dragging a line between two columns or rows changes the size of the columns or rows next
  to it. The table size changes by the same amount.
- Double-click enters the table, as for a group. Then:
  - Click selects a cell. Shift-click selects a range of cells.
  - Typing edits the selected cell directly (ADR-0004). Tab and Shift-Tab move between
    cells, and Enter adds a line break.
  - Fields are inserted in a cell in the same way as in a text box.
- The inspector shows the table section (rows, columns, sizes, borders, defaults) and the
  cell section for the selected cells (style, alignment, padding, fill, the four lines,
  **Merge** and **Split**).
- Insert or delete a row or column, above, below, left or right. Deleting a column removes
  the content of its cells; undo brings it back.
- Scaling a group with a table follows ADR-0013: the table's columns and rows scale, the
  font size stays.

### Rendering

Order in a table: cell fills, cell text, then the lines. The text of a cell is clipped to
the cell in the editor and in the output, so that overflow cannot cover the next cell.
Overflow is still reported.

### Not in v1

- Rows that repeat for the rows of a source (ADR-0002 already defers this).
- Barcodes or images inside cells.
- Rows that grow with their text.
- Per-cell border widths and colours.

### Details settled in the implementation (2026-12-23)

- The fill of a cell is one color. It has no hatch pattern.
- Shrink to fit is one setting for the whole table. Each cell shrinks on its own.
- A dragged line changes the column to its left or the row above it.
- A key typed in a chosen cell replaces its text, as in a spreadsheet. Enter, F2 or a
  double-click edits the existing text.
- All typing from opening a cell to leaving it is one undo step.

## Consequences

- The model, the renderer, the editor and preflight get a new element type.
- Specification blocks no longer need many separate text boxes and lines.
- Clipping keeps the table readable when a value is too long, and preflight still warns.

## Alternatives considered

- **Tables as groups of text boxes and lines.** No new element, but editing rows and columns
  would mean moving many elements by hand.
- **Cells that hold any element.** More flexible, but layout, editing and preflight become
  much more complex. The maintainer chose text only.
- **A plain grid without merged cells.** Most label tables need a title row or a spanning
  label column.
