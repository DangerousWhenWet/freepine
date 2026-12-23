"""Changes to a table (ADR-0038). Each function returns the new values of the table's
fields, for `SetProperties`, so that every change is one undo step.

A `Block` is a rectangle of cells: first row, first column, last row, last column, from 0.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any, Literal

from freepine.document.model import (
    MAX_COLUMNS,
    MAX_ROWS,
    LabelDocument,
    LiteralRun,
    Run,
    StyleOverride,
    TableCell,
    TableColumn,
    TableElement,
    TableRow,
    TextStyle,
    VariableRun,
    cell_name,
)
from freepine.editing.commands import EditError
from freepine.text.layout import PT_TO_MM

Block = tuple[int, int, int, int]
Axis = Literal["row", "column"]
SMALLEST = 0.1  # mm: a row or a column


def block_text(block: Block) -> str:
    """ "B2" or "A1:C2"."""
    first, last = cell_name(block[0], block[1]), cell_name(block[2], block[3])
    return first if first == last else f"{first}:{last}"


def read_block(table: TableElement, text: str) -> Block:
    """The cells that the user typed, for example "b2" or "A1:C2". Raises EditError."""
    found = re.fullmatch(r"\s*([A-Za-z])(\d{1,3})\s*(?::\s*([A-Za-z])(\d{1,3})\s*)?", text or "")
    if found is None:
        raise EditError("Enter a cell, for example B2, or cells, for example A1:C2.")
    c1, r1, c2, r2 = found.groups()
    columns = [ord(c.upper()) - ord("A") for c in (c1, c2 or c1)]
    rows = [int(r) - 1 for r in (r1, r2 or r1)]
    if min(rows) < 0 or max(rows) >= len(table.rows) or max(columns) >= len(table.columns):
        raise EditError(
            f"The last cell is {cell_name(len(table.rows) - 1, len(table.columns) - 1)}."
        )
    return whole(table, (min(rows), min(columns), max(rows), max(columns)))


def whole(table: TableElement, block: Block) -> Block:
    """The block with all of every merged cell that it touches, inside the table."""
    top, left = min(block[0], len(table.rows) - 1), min(block[1], len(table.columns) - 1)
    bottom, right = min(block[2], len(table.rows) - 1), min(block[3], len(table.columns) - 1)
    while True:
        before = (top, left, bottom, right)
        for cell in table.cells:
            last_row, last_column = cell.last_row, cell.last_column
            rows = cell.row <= bottom and last_row >= top
            if rows and cell.column <= right and last_column >= left:
                top, left = min(top, cell.row), min(left, cell.column)
                bottom, right = max(bottom, last_row), max(right, last_column)
        if (top, left, bottom, right) == before:
            return before


def _copies(table: TableElement) -> list[TableCell]:
    return [c.model_copy(deep=True) for c in table.cells]


def _dump(cells: list[TableCell]) -> dict[str, Any]:
    """The cells to store: sorted, and only those with content or settings."""
    kept = sorted((c for c in cells if not c.plain), key=lambda c: (c.row, c.column))
    return {"cells": [c.model_dump() for c in kept]}


def origins(table: TableElement, block: Block) -> Iterator[tuple[int, int]]:
    """The first position of each cell in a block, one for a merged cell."""
    top, left, bottom, right = whole(table, block)
    for row in range(top, bottom + 1):
        for column in range(left, right + 1):
            cell = table.cell_at(row, column)
            if cell is None or (cell.row, cell.column) == (row, column):
                yield row, column


def change_cells(
    table: TableElement, block: Block, change: Callable[[TableCell], None]
) -> dict[str, Any]:
    """Change every cell of a block."""
    cells = {(c.row, c.column): c for c in _copies(table)}
    for row, column in list(origins(table, block)):
        change(cells.setdefault((row, column), TableCell(row=row, column=column)))
    return _dump(list(cells.values()))


def set_cells(table: TableElement, block: Block, **changes: Any) -> dict[str, Any]:
    def change(cell: TableCell) -> None:
        for name, value in changes.items():
            setattr(cell, name, value)

    return change_cells(table, block, change)


def style_cells(table: TableElement, block: Block, **changes: Any) -> dict[str, Any]:
    """Change the text style of cells. None: the style of the table applies."""

    def change(cell: TableCell) -> None:
        style = {**(cell.style.model_dump() if cell.style else {}), **changes}
        style = {k: v for k, v in style.items() if v is not None}
        cell.style = StyleOverride(**style) if style else None

    return change_cells(table, block, change)


def merge(table: TableElement, block: Block) -> dict[str, Any]:
    """One cell from a block. The texts of the cells follow each other on new lines."""
    top, left, bottom, right = whole(table, block)
    if (top, left) == (bottom, right):
        raise EditError("Select more than one cell to merge them.")
    inside = [c for c in _copies(table) if top <= c.row <= bottom and left <= c.column <= right]
    others = [c for c in _copies(table) if c.key not in {i.key for i in inside}]
    inside.sort(key=lambda c: c.key)
    first = next((c for c in inside if c.key == (top, left)), None)
    first = first or TableCell(row=top, column=left)
    runs = []
    for cell in inside:
        if cell.runs:
            runs += [LiteralRun(text="\n")] if runs else []
            runs += cell.runs
    first.runs = runs
    first.row_span, first.column_span = bottom - top + 1, right - left + 1
    return _dump([*others, first])


def split(table: TableElement, block: Block) -> dict[str, Any]:
    """Undo merges. The text stays in the first cell."""
    if not any(c.merged for c in _touched(table, block)):
        raise EditError("No selected cell is merged.")
    return change_cells(table, block, _unmerge)


def _unmerge(cell: TableCell) -> None:
    cell.row_span = cell.column_span = 1


def _touched(table: TableElement, block: Block) -> list[TableCell]:
    found = [table.cell_at(r, c) for r, c in origins(table, block)]
    return [c for c in found if c is not None]


def _names(axis: Axis) -> tuple[str, str, str]:
    """The fields for the position, the span and the sizes along an axis."""
    return (axis, f"{axis}_span", "rows" if axis == "row" else "columns")


def insert(table: TableElement, axis: Axis, at: int) -> dict[str, Any]:
    """An empty row or column before `at`, as large as the one next to it. A merged cell
    around it grows."""
    position, span, sizes = _names(axis)
    items = [i.model_dump() for i in getattr(table, sizes)]
    limit = MAX_ROWS if axis == "row" else MAX_COLUMNS
    if len(items) >= limit:
        raise EditError(f"A table can have {limit} {sizes}.")
    items.insert(at, dict(items[max(at - 1, 0)]))
    cells = _copies(table)
    for cell in cells:
        first = getattr(cell, position)
        if first >= at:
            setattr(cell, position, first + 1)
        elif first + getattr(cell, span) > at:
            setattr(cell, span, getattr(cell, span) + 1)
    return {sizes: items, **_dump(cells)}


def delete(table: TableElement, axis: Axis, first: int, last: int) -> dict[str, Any]:
    """Remove rows or columns with their cells. A merged cell that reaches outside them
    gets smaller and keeps its text."""
    position, span, sizes = _names(axis)
    items = [i.model_dump() for i in getattr(table, sizes)]
    if last - first + 1 >= len(items):
        raise EditError(f"A table needs at least one {axis}.")
    del items[first : last + 1]
    cells = []
    for cell in _copies(table):
        start = getattr(cell, position)
        kept = [i for i in range(start, start + getattr(cell, span)) if not first <= i <= last]
        if not kept:
            continue
        setattr(cell, position, kept[0] if kept[0] < first else kept[0] - (last - first + 1))
        setattr(cell, span, len(kept))
        cells.append(cell)
    return {sizes: items, **_dump(cells)}


def set_size(table: TableElement, axis: Axis, first: int, last: int, size: float) -> dict[str, Any]:
    _, _, sizes = _names(axis)
    name = "height" if axis == "row" else "width"
    items = [i.model_dump() for i in getattr(table, sizes)]
    for index in range(first, last + 1):
        items[index] = {name: size}
    return {sizes: items}


def resized(table: TableElement, width: float, height: float) -> dict[str, Any]:
    """Scale the columns and rows. The font size stays (ADR-0013)."""
    sx, sy = width / table.width, height / table.height
    return {
        "columns": [
            TableColumn(width=max(SMALLEST, round(c.width * sx, 4))).model_dump()
            for c in table.columns
        ],
        "rows": [
            TableRow(height=max(SMALLEST, round(r.height * sy, 4))).model_dump() for r in table.rows
        ],
    }


# ---------------------------------------------------------------- editing on the canvas


def _css(style: TextStyle) -> dict[str, Any]:
    return {
        "family": f'"{style.family}"' if " " in style.family else style.family,
        "size": round(style.size * PT_TO_MM, 4),  # mm
        "weight": style.weight,
        "italic": style.italic,
        "color": style.color,
    }


def canvas_tables(document: LabelDocument) -> dict[str, Any]:
    """What the canvas needs to choose cells and to edit their text, for each table."""
    names = {v.id: v.name for v in document.variables}

    def cell_data(table: TableElement, cell: TableCell) -> dict[str, Any]:
        box = table.cell_text(cell)
        runs = []
        for run in cell.runs:
            own = run.style.model_dump(exclude_none=True) if run.style is not None else {}
            shown = (
                {"field": names.get(run.variable, "?")}
                if isinstance(run, VariableRun)
                else {"text": run.text}
            )
            runs.append({**shown, "css": _css(box.style.model_copy(update=own))})
        return {
            "block": [cell.row, cell.column, cell.last_row, cell.last_column],
            "name": cell_name(*cell.key),
            "css": _css(box.style),
            "align": box.align,
            "vertical": box.vertical_align,
            "padding": cell.padding if cell.padding is not None else table.padding,
            "fill": cell.fill,
            "runs": runs,
        }

    return {
        table.id: {
            "columns": [c.width for c in table.columns],
            "rows": [r.height for r in table.rows],
            "cells": [cell_data(table, c) for c in table.cells],
            "empty": {**cell_data(table, TableCell(row=0, column=0)), "name": None},
        }
        for table in document.walk()
        if isinstance(table, TableElement)
    }


def typed_runs(original: list[Run], parts: list[dict[str, Any]]) -> list[Run]:
    """The runs after an edit on the canvas. A part has the `text` of a literal, or it is a
    field. `from` is the original run that it comes from: it gives the style and the field."""
    runs: list[Run] = []
    for part in parts:
        index = part.get("from")
        source = original[index] if index is not None and 0 <= index < len(original) else None
        if "text" in part:
            style = source.style if source is not None else None
            runs.append(LiteralRun(text=str(part["text"]).replace("\r", ""), style=style))
        elif isinstance(source, VariableRun):
            runs.append(source.model_copy(deep=True))
    return runs
