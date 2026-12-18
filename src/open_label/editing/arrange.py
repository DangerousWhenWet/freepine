"""Align and distribute elements by the boxes they show.

Boxes come from the rendered scene, so a barcode counts with its computed size and a
rotated element with the box around its rotated outline. Moves are commands.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from open_label.document.model import LabelDocument
from open_label.editing.commands import (
    Command,
    Compound,
    EditError,
    MoveInTree,
    SetProperties,
    children_of,
    container_of,
)
from open_label.editing.elements import selected_roots
from open_label.render.scene import Node, Scene

ALIGNMENTS = ("left", "center", "right", "top", "middle", "bottom")


@dataclass(frozen=True)
class Box:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def center(self) -> float:
        return (self.left + self.right) / 2

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2


def _transform(x: float, y: float, node: Node) -> tuple[float, float]:
    angle = math.radians(node.rotation)
    cos, sin = math.cos(angle), math.sin(angle)
    return node.x + x * cos - y * sin, node.y + x * sin + y * cos


def box(node: Node) -> Box | None:
    """The axis-aligned box of a node in its parent's coordinates. None for an empty group."""
    if node.kind == "group":
        inner = [b for c in node.children if (b := box(c)) is not None]
        if not inner:
            return None
        corners = [(b.left, b.top) for b in inner] + [(b.right, b.bottom) for b in inner]
        corners += [(b.left, b.bottom) for b in inner] + [(b.right, b.top) for b in inner]
    elif node.end is not None:  # a line: its end points
        corners = [(0, 0), node.end]
    else:
        corners = [(0, 0), (node.width, 0), (0, node.height), (node.width, node.height)]
    points = [_transform(x, y, node) for x, y in corners]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return Box(min(xs), min(ys), max(xs), max(ys))


def _boxes(document: LabelDocument, scene: Scene, ids: list[str]) -> list[tuple[str, Box]]:
    found = []
    for element in selected_roots(document, ids):
        node = scene.find(element.id)
        if node is not None and (b := box(node)) is not None:
            found.append((element.id, b))
    return found


def _move(document: LabelDocument, label: str, moves: dict[str, tuple[float, float]]) -> Command:
    commands: list[Command] = []
    for element_id, (dx, dy) in moves.items():
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            continue
        element = document.find(element_id)
        commands.append(
            SetProperties.build(
                document,
                element_id,
                label,
                x=round(element.x + dx, 4),
                y=round(element.y + dy, 4),
            )
        )
    if not commands:
        raise EditError("The elements are already in place.")
    return Compound(commands, label)


def align(document: LabelDocument, scene: Scene, ids: list[str], how: str) -> Command:
    """Align to the box around the selection, or to the label for one top-level element."""
    if how not in ALIGNMENTS:
        raise ValueError(how)
    boxes = _boxes(document, scene, ids)
    if not boxes:
        raise EditError("Nothing is selected.")
    if len(boxes) == 1:
        if document.elements and boxes[0][0] not in {e.id for e in document.elements}:
            raise EditError("Select two or more elements in a group to align them.")
        target = Box(0, 0, document.label.width, document.label.height)
    else:
        target = Box(
            min(b.left for _, b in boxes),
            min(b.top for _, b in boxes),
            max(b.right for _, b in boxes),
            max(b.bottom for _, b in boxes),
        )
    moves = {}
    for element_id, b in boxes:
        dx = dy = 0.0
        if how == "left":
            dx = target.left - b.left
        elif how == "center":
            dx = target.center - b.center
        elif how == "right":
            dx = target.right - b.right
        elif how == "top":
            dy = target.top - b.top
        elif how == "middle":
            dy = target.middle - b.middle
        else:
            dy = target.bottom - b.bottom
        moves[element_id] = (dx, dy)
    return _move(document, "Align", moves)


def distribute(document: LabelDocument, scene: Scene, ids: list[str], axis: str) -> Command:
    """Equal gaps between three or more elements; the outer two stay where they are."""
    boxes = _boxes(document, scene, ids)
    if len(boxes) < 3:
        raise EditError("Select three or more elements to distribute them.")
    horizontal = axis == "horizontal"

    def start(b: Box) -> float:
        return b.left if horizontal else b.top

    def size(b: Box) -> float:
        return (b.right - b.left) if horizontal else (b.bottom - b.top)

    ordered = sorted(boxes, key=lambda item: start(item[1]))
    first, last = ordered[0][1], ordered[-1][1]
    span = start(last) + size(last) - start(first)
    gap = (span - sum(size(b) for _, b in ordered)) / (len(ordered) - 1)
    position = start(first)
    moves = {}
    for element_id, b in ordered:
        delta = position - start(b)
        moves[element_id] = (delta, 0.0) if horizontal else (0.0, delta)
        position += size(b) + gap
    return _move(document, "Distribute", moves)


STACKING = ("front", "forward", "backward", "back")


def restack(document: LabelDocument, ids: list[str], how: str) -> Command:
    """Bring to front, bring forward, send backward or send to back within the parent.

    The selected elements keep their order among themselves. Forward and backward move
    each one past one unselected neighbour.
    """
    if how not in STACKING:
        raise ValueError(how)
    roots = selected_roots(document, ids)
    if not roots:
        raise EditError("Nothing is selected.")
    parents = {container_of(document, e.id)[2] for e in roots}
    if len(parents) != 1:
        raise EditError("Elements in different groups cannot be arranged together.")
    (parent,) = parents
    siblings = [e.id for e in children_of(document, parent)]
    chosen = {e.id for e in roots}
    order = list(siblings)
    if how == "front":
        order = [i for i in order if i not in chosen] + [i for i in order if i in chosen]
    elif how == "back":
        order = [i for i in order if i in chosen] + [i for i in order if i not in chosen]
    elif how == "forward":
        for index in range(len(order) - 2, -1, -1):
            if order[index] in chosen and order[index + 1] not in chosen:
                order[index], order[index + 1] = order[index + 1], order[index]
    else:
        for index in range(1, len(order)):
            if order[index] in chosen and order[index - 1] not in chosen:
                order[index], order[index - 1] = order[index - 1], order[index]
    if order == siblings:
        raise EditError("The elements are already there.")
    # Moves that turn the current order into the new one; undo reverses them.
    current = list(siblings)
    commands: list[Command] = []
    for index, element_id in enumerate(order):
        if current[index] != element_id:
            current.remove(element_id)
            current.insert(index, element_id)
            commands.append(MoveInTree(element_id, parent, index))
    label = {
        "front": "Bring to front",
        "forward": "Bring forward",
        "backward": "Send backward",
        "back": "Send to back",
    }[how]
    return Compound(commands, label)
