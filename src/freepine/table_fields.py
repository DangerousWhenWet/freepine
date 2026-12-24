"""The inspector's fields of a table (ADR-0038): the chosen cells, then the whole table."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from freepine import theme
from freepine.document.model import TableCell, TableElement, TextElement
from freepine.editing import tables
from freepine.editing.commands import Command, EditError
from freepine.editing.tables import Block, block_text, cell_name, read_block, whole

ALIGN = {"left": "Left", "center": "Center", "right": "Right"}
VERTICAL = {"top": "Top", "middle": "Middle", "bottom": "Bottom"}
LINES = (
    ("outer", "Outer border"),
    ("row_lines", "Lines between rows"),
    ("column_lines", "Lines between columns"),
)
BOLD, REGULAR = 700, 400
GENERIC_FAMILIES = ["sans-serif", "serif", "monospace"]


class TableFields:
    """Builds the fields into the properties panel, and keeps which cells are chosen."""

    def __init__(self, panel: Any) -> None:
        self.panel = panel
        self._owner: str | None = None  # the table that `_block` is about
        self._block: Block = (0, 0, 0, 0)
        # Marks the cells on the canvas: table ID, cells, and whether to enter the table.
        self.mark: Callable[[str, Block, bool], None] = lambda table, block, enter: None

    # ---- the chosen cells

    @property
    def element(self) -> TableElement:
        return self.panel.element()

    @property
    def block(self) -> Block:
        """The chosen cells. The first cell after another table is selected."""
        table = self.element
        if self._owner != table.id:
            self._owner, self._block = table.id, (0, 0, 0, 0)
        self._block = whole(table, self._block)  # undo can make the table smaller
        return self._block

    def choose(self, block: Block) -> None:
        self._owner, self._block = self.element.id, block
        self.panel.refresh()

    @property
    def cell(self) -> TableCell:
        row, column, _, _ = self.block
        return self.element.cell_at(row, column) or TableCell(row=row, column=column)

    def text_box(self) -> TextElement:
        return self.element.cell_text(self.cell)

    def set_runs(self, label: str, runs: list[dict[str, Any]]) -> Command:
        first = self.cell.key
        checked = TableCell.model_validate({"row": 0, "column": 0, "runs": runs}).runs
        return self._set(label, tables.set_cells(self.element, (*first, *first), runs=checked))

    def shape(self) -> tuple:
        table = self.element
        runs = tuple(r.type for r in self.cell.runs)
        return (self.block, len(table.rows), len(table.columns), self.cell.merged, runs)

    # ---- commands

    def _set(self, label: str, changes: dict[str, Any]) -> Command:
        return self.panel._set(label, **changes)

    def _run(self, label: str, make: Callable[[], dict[str, Any]], then: Block | None = None):
        try:
            command = self._set(label, make())
        except EditError as error:
            ui.notify(str(error), type="negative")
            return
        if then is not None:
            self._block = then
        self.panel.history().execute(command)
        self.mark(self.element.id, self.block, False)

    def _cells(self, label: str, **changes: Any) -> Command:
        return self._set(label, tables.set_cells(self.element, self.block, **changes))

    def _style(self, **changes: Any) -> Command:
        return self._set(
            "Change cell text", tables.style_cells(self.element, self.block, **changes)
        )

    # ---- fields

    def build(self) -> None:
        theme.section("Cells")
        chosen = (
            ui.input()
            .props('prefix="Cells" aria-label="Cells" spellcheck=false')
            .classes("w-full")
            .mark("prop-cells")
        )
        theme.style_control(chosen)
        chosen.without_auto_validation()
        chosen.tooltip(
            "One cell, for example B2, or more, for example A1:C2. "
            "Or double-click the table, and click a cell."
        )
        self.panel._fields.append((chosen, lambda: block_text(self.block)))

        def choose() -> None:
            try:
                block = read_block(self.element, chosen.value)
            except EditError as error:
                chosen.error = str(error)
                return
            chosen.error = None
            chosen.value = block_text(block)
            if block != self.block:
                self.choose(block)
                self.mark(self.element.id, block, True)

        chosen.on("keydown.enter", choose)
        chosen.on("blur", choose)
        self._structure()
        self.panel._runs(self.text_box())
        if self.block[:2] != (self.cell.last_row, self.cell.last_column) and not self.cell.merged:
            ui.label(f"The text is in {cell_name(*self.cell.key)}.").classes("ol-note")
        self._cell_fields()
        theme.section("Whole table")
        self._table_fields()

    def _structure(self) -> None:
        top, left, bottom, right = self.block

        def insert(axis: tables.Axis, at: int) -> None:
            then = (at, left, at, left) if axis == "row" else (top, at, top, at)
            self._run(f"Insert {axis}", lambda: tables.insert(self.element, axis, at), then)

        def delete(axis: tables.Axis, first: int, last: int) -> None:
            self._run(f"Delete {axis}", lambda: tables.delete(self.element, axis, first, last))

        entries = (
            ("Insert row above", "insert-row-above", lambda: insert("row", top)),
            ("Insert row below", "insert-row-below", lambda: insert("row", bottom + 1)),
            ("Insert column left", "insert-column-left", lambda: insert("column", left)),
            ("Insert column right", "insert-column-right", lambda: insert("column", right + 1)),
            None,
            ("Delete rows", "delete-rows", lambda: delete("row", top, bottom)),
            ("Delete columns", "delete-columns", lambda: delete("column", left, right)),
        )
        with ui.row().classes("w-full items-center gap-1"):
            with ui.button("Rows and columns", icon="table_rows").props("flat dense no-caps") as b:
                b.mark("table-structure")
                with ui.menu().props("auto-close"):
                    for entry in entries:
                        if entry is None:
                            ui.separator()
                        else:
                            ui.menu_item(entry[0], entry[2]).mark(entry[1])
            if self.cell.merged and self.block == (
                *self.cell.key,
                self.cell.last_row,
                self.cell.last_column,
            ):
                ui.button(
                    "Split",
                    icon="call_split",
                    on_click=lambda: self._run(
                        "Split cells", lambda: tables.split(self.element, self.block)
                    ),
                ).props("flat dense no-caps").mark("split-cells")
            elif (top, left) != (bottom, right):
                ui.button(
                    "Merge",
                    icon="call_merge",
                    on_click=lambda: self._run(
                        "Merge cells", lambda: tables.merge(self.element, self.block)
                    ),
                ).props("flat dense no-caps").mark("merge-cells")
        with ui.row().classes("w-full no-wrap gap-2"):
            self.panel._number_field(
                "Column",
                "prop-column-width",
                lambda: self.element.columns[self.block[1]].width,
                lambda v: self._set(
                    "Change column width",
                    tables.set_size(self.element, "column", self.block[1], self.block[3], v),
                ),
                minimum=0.1,
            )
            self.panel._number_field(
                "Row",
                "prop-row-height",
                lambda: self.element.rows[self.block[0]].height,
                lambda v: self._set(
                    "Change row height",
                    tables.set_size(self.element, "row", self.block[0], self.block[2], v),
                ),
                minimum=0.1,
            )

    def _cell_fields(self) -> None:
        panel = self.panel
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            size = ui.number(step=0.5, min=0.5, format="%.1f")
            size.props('aria-label="Cell text size" suffix="pt"').classes("w-20")
            panel._field(
                size.mark("prop-cell-size"),
                lambda: self.text_box().style.size,
                lambda v: self._style(size=None if v == self.element.style.size else v),
            )
            bold = ui.checkbox("Bold").props("dense").mark("prop-cell-bold")
            panel._field(
                bold,
                lambda: self.text_box().style.weight >= 600,
                lambda on: self._style(weight=self._own("weight", BOLD if on else REGULAR)),
            )
            italic = ui.checkbox("Italic").props("dense").mark("prop-cell-italic")
            panel._field(
                italic,
                lambda: self.text_box().style.italic,
                lambda on: self._style(italic=self._own("italic", bool(on))),
            )
        color = theme.color_control().mark("prop-cell-color")
        panel._field(
            color,
            lambda: self.text_box().style.color,
            lambda v: self._style(color=self._own("color", v.lower())),
        )
        for name, options in (("align", ALIGN), ("vertical_align", VERTICAL)):
            toggle = ui.toggle(options).mark(f"prop-cell-{name.replace('_', '-')}")
            panel._field(
                toggle,
                lambda n=name: getattr(self.text_box(), n),
                lambda v, n=name: self._cells(
                    "Align cells", **{n: None if v == getattr(self.element, n) else v}
                ),
            )
        panel._number_field(
            "Padding",
            "prop-cell-padding",
            lambda: self.element.padding if self.cell.padding is None else self.cell.padding,
            lambda v: self._cells(
                "Change padding", padding=None if v == self.element.padding else v
            ),
            minimum=0,
        )
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            filled = ui.checkbox("Fill").props("dense").mark("prop-cell-filled")
            panel._field(
                filled,
                lambda: self.cell.fill is not None,
                lambda on: self._cells("Change cell fill", fill="#d9d9d9" if on else None),
            )
            fill = theme.color_control().mark("prop-cell-fill")
            panel._field(
                fill,
                lambda: self.cell.fill or "#d9d9d9",
                lambda v: self._cells("Change cell fill", fill=v.lower()),
            )
            panel._watchers.append(lambda: fill.set_visibility(self.cell.fill is not None))
        ui.label("Lines at the sides").classes("ol-note")
        with ui.row().classes("w-full gap-3 items-center"):
            for name in ("top", "right", "bottom", "left"):
                box = ui.checkbox(name.capitalize()).props("dense").mark(f"prop-cell-{name}")
                panel._field(
                    box,
                    lambda n=name: getattr(self.cell, n),
                    lambda on, n=name: self._cells("Change cell lines", **{n: bool(on)}),
                )

    def _own(self, name: str, value: Any) -> Any:
        """The value to store in a cell: None when the table has the same."""
        return None if value == getattr(self.element.style, name) else value

    def _table_fields(self) -> None:
        panel = self.panel
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            options = GENERIC_FAMILIES + panel.families()
            family = ui.select(options, with_input=True, new_value_mode="add-unique")
            family.props('aria-label="Table font"').classes("flex-1 min-w-0")

            def current() -> str:
                value = self.element.style.family
                if value not in family.options:
                    family.set_options([*family.options, value])
                return value

            panel._field(
                family.mark("prop-table-family"), current, lambda v: panel._set_style(family=v)
            )
            size = ui.number(step=0.5, min=0.5, format="%.1f")
            size.props('aria-label="Table text size" suffix="pt"').classes("w-20")
            panel._field(
                size.mark("prop-table-size"),
                lambda: self.element.style.size,
                lambda v: panel._set_style(size=v),
            )
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            shrink = ui.checkbox("Shrink to fit").props("dense").mark("prop-table-shrink")
            shrink.tooltip("Each cell uses the largest size that fits")
            panel._field(
                shrink,
                lambda: self.element.shrink_min is not None,
                lambda on: panel._set(
                    "Shrink to fit",
                    shrink_min=round(min(6.0, self.element.style.size / 2), 1) if on else None,
                ),
            )
            smallest = ui.number(step=0.5, min=0.5, format="%.1f")
            smallest.props('aria-label="Smallest size" prefix="min" suffix="pt"').classes("w-24")
            panel._field(
                smallest.mark("prop-table-shrink-min"),
                lambda: self.element.shrink_min,
                lambda v: panel._set("Smallest size", shrink_min=float(v) if v else None),
            )
            panel._watchers.append(
                lambda: smallest.set_visibility(self.element.shrink_min is not None)
            )
        panel._number_field(
            "Padding",
            "prop-table-padding",
            lambda: self.element.padding,
            lambda v: panel._set("Change padding", padding=v),
            minimum=0,
        )
        for part, title in LINES:
            ui.label(title).classes("ol-note")
            with ui.row().classes("w-full no-wrap gap-2 items-center"):
                panel._number_field(
                    "Width",
                    f"prop-{part}-width",
                    panel._paint(part, "width"),
                    lambda v, p=part: panel._set_paint(p, "Change table lines", width=v),
                    step=0.05,
                    minimum=0,
                )
                pattern = ui.select({"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"})
                pattern.props(f'dense aria-label="{title}: pattern"').classes("flex-1 min-w-0")
                panel._field(
                    pattern.mark(f"prop-{part}-pattern"),
                    panel._paint(part, "pattern"),
                    lambda v, p=part: panel._set_paint(p, "Change table lines", pattern=v),
                )
            color = theme.color_control().mark(f"prop-{part}-color")
            panel._field(
                color,
                panel._paint(part, "color"),
                lambda v, p=part: panel._set_paint(p, "Change table lines", color=v.lower()),
            )
