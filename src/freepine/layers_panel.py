"""The layers panel (#69, ADR-0019, ADR-0042): every element in stacking order, front
first, with its groups. Select, reorder by drag, hide while editing, lock, and mark
whether an element prints. Elements with a condition (ADR-0040) are marked."""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui

from freepine.document.model import ElementBase, GroupElement, LabelDocument
from freepine.editing import elements
from freepine.editing.commands import Command, EditError, MoveInTree, children_of, container_of
from freepine.expression_input import expression_text
from freepine.printing.check import element_name

KIND_ICONS = {
    "text": "title",
    "barcode": "qr_code_2",
    "image": "image",
    "shape": "crop_square",
    "line": "horizontal_rule",
    "table": "table_chart",
    "group": "folder_open",
}


def drop_place(
    document: LabelDocument, moved: str, target: str, where: str
) -> tuple[str | None, int]:
    """The parent and index for MoveInTree when `moved` is dropped on `target`'s row:
    "above" puts it in front of the target, "below" behind it, "into" on top inside a
    group. The panel shows the front first; the document lists the back first."""
    if where == "into":
        return target, len([c for c in children_of(document, target) if c.id != moved])
    _, _, parent = container_of(document, target)
    siblings = [c.id for c in children_of(document, parent) if c.id != moved]
    index = siblings.index(target)
    return parent, index + 1 if where == "above" else index


def where_dropped(fraction: float, group: bool) -> str:
    """The upper part of a row is "above", the lower part "below"; the middle of a group
    row is "into"."""
    if group and 0.3 <= fraction <= 0.7:
        return "into"
    return "above" if fraction < 0.5 else "below"


class LayersPanel:
    """Call `build()` inside the panel and `refresh()` after each change of the document,
    the selection or the hidden elements."""

    def __init__(
        self,
        document: Callable[[], LabelDocument],
        selection: Callable[[], list[str]],
        select: Callable[[list[str]], None],
        run: Callable[[Command], None],
        hidden: Callable[[], set[str]],
        toggle_hidden: Callable[[str], None],
    ) -> None:
        self.document = document
        self.selection = selection
        self.select = select
        self.run = run
        self.hidden = hidden
        self.toggle_hidden = toggle_hidden
        self.collapsed: set[str] = set()
        self.container: ui.column | None = None
        self._shape: tuple | None = None
        self._dragging: str | None = None

    def build(self) -> None:
        self.container = ui.column().classes("w-full gap-0 ol-layers").mark("layers-panel")
        self.container.props('role="tree" aria-label="Layers"')
        self.refresh()

    def shape(self) -> tuple:
        document = self.document()

        def rows(items: list) -> tuple:
            return tuple(
                (
                    e.id,
                    element_name(e),
                    e.locked,
                    e.do_not_print,
                    expression_text(document, e.visible_when),
                    rows(e.children) if isinstance(e, GroupElement) else (),
                )
                for e in items
            )

        return (
            rows(document.elements),
            tuple(self.selection()),
            frozenset(self.hidden()),
            frozenset(self.collapsed),
        )

    def refresh(self) -> None:
        if self.container is None:
            return
        shape = self.shape()
        if shape == self._shape:
            return
        self._shape = shape
        self.container.clear()
        document = self.document()
        with self.container:
            if not document.elements:
                ui.label("No element yet.").classes("ol-note")
            self._rows(document, document.elements, 0)

    def _rows(self, document: LabelDocument, items: list[ElementBase], depth: int) -> None:
        for element in reversed(items):  # the front first
            self._row(document, element, depth)
            if isinstance(element, GroupElement) and element.id not in self.collapsed:
                self._rows(document, element.children, depth + 1)

    def _row(self, document: LabelDocument, element: ElementBase, depth: int) -> None:
        selected = element.id in self.selection()
        hidden = element.id in self.hidden()
        group = isinstance(element, GroupElement)
        row = (
            ui.row()
            .classes("w-full items-center no-wrap gap-1 ol-layer")
            .style(f"padding-left: {4 + 14 * depth}px")
            .mark(f"layer-{element.id}")
        )
        row.props(
            f'role="treeitem" tabindex=0 draggable=true aria-level={depth + 1} '
            f"aria-selected={str(selected).lower()}"
        )
        if selected:
            row.classes("ol-layer-selected")
        row.on(
            "click",
            lambda e, i=element.id: self._click(i, e.args),
            # a click on one of the row's buttons does not select
            js_handler="""e => {
                if (e.target.closest('button')) return
                emit({shiftKey: e.shiftKey, ctrlKey: e.ctrlKey, metaKey: e.metaKey})
            }""",
        )
        row.on("keydown.enter", lambda i=element.id: self.select([i]))
        row.on(
            "dragstart",
            lambda i=element.id: self._start_drag(i),
            js_handler="e => { e.dataTransfer.setData('text/plain', 'layer'); emit() }",
        )
        row.on("dragover", js_handler="e => e.preventDefault()")
        row.on(
            "drop",
            lambda e, i=element.id, g=group: self._drop(i, where_dropped(float(e.args), g)),
            js_handler="""e => {
                e.preventDefault()
                const r = e.currentTarget.getBoundingClientRect()
                emit((e.clientY - r.top) / Math.max(r.height, 1))
            }""",
        )
        with row:
            if group:
                closed = element.id in self.collapsed
                self._button(
                    "chevron_right" if closed else "expand_more",
                    "Show the elements of the group" if closed else "Hide the elements",
                    lambda i=element.id: self._fold(i),
                    f"layer-{element.id}-fold",
                )
            ui.icon(KIND_ICONS.get(element.type, "category"), size="xs").classes("text-grey-7")
            name = ui.label(element_name(element)).classes("flex-1 min-w-0 ellipsis text-sm")
            if hidden:
                name.classes("text-grey-6")
            condition = expression_text(document, element.visible_when)
            if condition:
                ui.icon("rule", size="xs").classes("text-grey-7").mark(
                    f"layer-{element.id}-condition"
                ).tooltip(f"Prints when {condition}")
            self._button(
                "print_disabled" if element.do_not_print else "print",
                "Does not print: click to print it" if element.do_not_print else "Prints",
                lambda e=element: self._flag(e, "do_not_print"),
                f"layer-{element.id}-print",
                pressed=element.do_not_print,
            )
            self._button(
                "lock" if element.locked else "lock_open",
                "Locked: click to unlock" if element.locked else "Lock",
                lambda e=element: self._flag(e, "locked"),
                f"layer-{element.id}-lock",
                pressed=element.locked,
            )
            self._button(
                "visibility_off" if hidden else "visibility",
                "Hidden while editing: click to show" if hidden else "Hide while editing",
                lambda i=element.id: self.toggle_hidden(i),
                f"layer-{element.id}-eye",
                pressed=hidden,
            )

    def _button(
        self, icon: str, tip: str, action: Callable, marker: str, pressed: bool | None = None
    ) -> None:
        button = (
            ui.button(icon=icon, color=None, on_click=action)
            .props(f'flat dense round size=sm aria-label="{tip}"')
            .classes("ol-layer-button")
            .mark(marker)
            .tooltip(tip)
        )
        if pressed is not None:
            button.props(f"aria-pressed={str(pressed).lower()}")

    def _click(self, element_id: str, args: dict | None) -> None:
        args = args or {}
        if args.get("shiftKey") or args.get("ctrlKey") or args.get("metaKey"):
            current = list(self.selection())
            if element_id in current:
                current.remove(element_id)
            else:
                current.append(element_id)
            self.select(current)
        else:
            self.select([element_id])

    def _fold(self, group_id: str) -> None:
        self.collapsed ^= {group_id}
        self.refresh()

    def _flag(self, element: ElementBase, flag: str) -> None:
        try:
            command = elements.set_flag(
                self.document(), [element.id], flag, not getattr(element, flag)
            )
        except EditError as error:
            ui.notify(str(error), type="negative")
            return
        self.run(command)

    def _start_drag(self, element_id: str) -> None:
        self._dragging = element_id

    def _drop(self, target: str, where: str) -> None:
        moved, self._dragging = self._dragging, None
        if moved is None or moved == target:
            return
        document = self.document()
        try:
            parent, index = drop_place(document, moved, target, where)
        except (EditError, ValueError):
            return
        self.run(MoveInTree(moved, parent, index, label="Arrange"))
