"""New elements, copies with new IDs, and the commands to add, delete and paste them."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from freepine.document.model import (
    Asset,
    BarcodeElement,
    ElementBase,
    Fill,
    FolderImages,
    GroupElement,
    ImageElement,
    LabelDocument,
    LineElement,
    LiteralPart,
    LiteralRun,
    ShapeElement,
    TableCell,
    TableColumn,
    TableElement,
    TableRow,
    TextElement,
    TextStyle,
    Variable,
    VariablePart,
    VariableRun,
    field_inputs,
    new_id,
    text_boxes,
)
from freepine.editing.commands import (
    AddAsset,
    AddVariable,
    Command,
    Compound,
    EditError,
    InsertElement,
    RemoveElement,
    SetProperties,
    container_of,
)
from freepine.editing.tables import resized

NEW_TEXT = "Text"
NEW_BARCODE_DATA = "Freepine"
NEW_MODULE = 0.5  # mm
PASTE_OFFSET = 2.0  # mm, so a pasted copy does not hide its original


def new_text(document: LabelDocument) -> TextElement:
    """A text box in the middle of the label."""
    label = document.media
    width = round(min(30.0, label.width * 0.6), 2)
    height = round(min(6.0, label.height * 0.5), 2)
    return TextElement(
        x=round((label.width - width) / 2, 2),
        y=round((label.height - height) / 2, 2),
        width=width,
        height=height,
        runs=[LiteralRun(text=NEW_TEXT)],
    )


def new_barcode(document: LabelDocument, symbology: str) -> BarcodeElement:
    """A barcode in the middle of the label. Its module size suits the label height."""
    label = document.media
    side = 25 + 2 * 4  # modules: a small symbol with its quiet zone
    module = round(min(NEW_MODULE, label.height * 0.8 / side), 2) or 0.05
    size = side * module
    return BarcodeElement(
        symbology=symbology,
        x=round(max((label.width - size) / 2, 0), 2),
        y=round(max((label.height - size) / 2, 0), 2),
        module_size=module,
        data=[LiteralPart(text=NEW_BARCODE_DATA)],
    )


SHAPES = ("rectangle", "rounded", "ellipse", "polygon", "line", "arrow")


def new_shape(document: LabelDocument, kind: str) -> ShapeElement | LineElement:
    """A shape or line in the middle of the label. `kind` is one of SHAPES."""
    label = document.media
    if kind in ("line", "arrow"):
        length = round(min(20.0, label.width * 0.5), 2)
        return LineElement(
            x=round((label.width - length) / 2, 2),
            y=round(label.height / 2, 2),
            dx=length,
            dy=0.0,
            end_arrow=kind == "arrow",
            arrow_size=round(min(2.0, length / 4), 2),
        )
    side = round(min(12.0, label.width * 0.4, label.height * 0.6), 2)
    width = round(side * 1.5, 2) if kind in ("rectangle", "rounded") else side
    return ShapeElement(
        shape="rectangle" if kind == "rounded" else kind,
        x=round((label.width - width) / 2, 2),
        y=round((label.height - side) / 2, 2),
        width=width,
        height=side,
        corner_radius=round(side / 5, 2) if kind == "rounded" else 0.0,
        fill=Fill(kind="none"),
    )


def new_table(document: LabelDocument) -> TableElement:
    """A table of 2 columns and 3 rows in the middle of the label."""
    label = document.media
    width, height = round(label.width * 0.6 / 2, 1), round(min(5, label.height * 0.6 / 3), 1)
    width, height = max(width, 1.0), max(height, 1.0)
    return TableElement(
        x=round((label.width - 2 * width) / 2, 2),
        y=round((label.height - 3 * height) / 2, 2),
        columns=[TableColumn(width=width) for _ in range(2)],
        rows=[TableRow(height=height) for _ in range(3)],
        style=TextStyle(size=min(8.0, round(max(height - 1, 0.5) / 1.4 * 72 / 25.4, 1))),
        cells=[TableCell(row=0, column=0, runs=[LiteralRun(text="Text")])],
    )


def new_image(document: LabelDocument, asset: str, aspect: float) -> ImageElement:
    """An image in the middle of the label, as large as fits in 60 % of it."""
    label = document.media
    width = min(label.width * 0.6, label.height * 0.6 * aspect)
    height = width / aspect
    width, height = round(max(width, 0.1), 2), round(max(height, 0.1), 2)
    return ImageElement(
        x=round((label.width - width) / 2, 2),
        y=round((label.height - height) / 2, 2),
        width=width,
        height=height,
        asset=asset,
    )


def with_new_ids(element: ElementBase) -> ElementBase:
    """A deep copy of an element with new IDs for it and all its children."""
    copy = element.model_copy(deep=True)
    copy.id = new_id()
    if isinstance(copy, GroupElement):
        copy.children = [with_new_ids(c) for c in copy.children]
    return copy


def _walk(element: ElementBase):
    yield element
    if isinstance(element, GroupElement):
        for child in element.children:
            yield from _walk(child)


def _variable_refs(element: ElementBase) -> set[str]:
    refs: set[str] = set()
    for item in _walk(element):
        for box in text_boxes(item):
            refs |= {r.variable for r in box.runs if isinstance(r, VariableRun)}
        if isinstance(item, BarcodeElement):
            refs |= {p.variable for p in item.data if isinstance(p, VariablePart)}
        elif isinstance(item, ImageElement) and item.source is not None:
            refs |= set(item.source.name.refs.values())
        if item.visible_when is not None:  # ADR-0040
            refs |= set(item.visible_when.refs.values())
    return refs


def _with_inputs(refs: set[str], document: LabelDocument) -> set[str]:
    """The fields and the fields that their expressions and prompt defaults use."""
    fields = {v.id: v for v in document.variables}
    while True:
        found = field_inputs(refs, fields)
        for field_id in list(found):
            prompt = fields[field_id].prompt if field_id in fields else None
            if prompt is not None and prompt.default is not None:
                found |= set(prompt.default.refs.values())
        if found == refs:
            return refs
        refs = found


def _remap_expressions(item: ElementBase | Variable, mapping: dict[str, str]) -> None:
    """Point the refs of an element's condition, or of a field's expression and default,
    at the fields of the document that it is pasted into."""
    owners = [(item, "visible_when"), (item, "expression")]
    if isinstance(item, Variable) and item.prompt is not None:
        owners.append((item.prompt, "default"))
    if isinstance(item, ImageElement) and item.source is not None:
        owners.append((item.source, "name"))
    for owner, attribute in owners:
        expression = getattr(owner, attribute, None)
        if expression is not None:
            refs = {name: mapping.get(i, i) for name, i in expression.refs.items()}
            setattr(owner, attribute, expression.model_copy(update={"refs": refs}))


def _fix_folders(element: ElementBase) -> None:
    """In another label, a folder that is relative to the first label is another folder."""
    for item in _walk(element):
        source = item.source if isinstance(item, ImageElement) else None
        if isinstance(source, FolderImages) and source.absolute_folder:
            source.folder = source.absolute_folder


def _rebind(element: ElementBase, mapping: dict[str, str]) -> None:
    for item in _walk(element):
        parts = [r for box in text_boxes(item) for r in box.runs] + getattr(item, "data", [])
        for part in parts:
            if isinstance(part, VariableRun | VariablePart) and part.variable in mapping:
                part.variable = mapping[part.variable]
        _remap_expressions(item, mapping)


def selected_roots(document: LabelDocument, ids: list[str]) -> list[ElementBase]:
    """The selected elements in stacking order, without those inside a selected group."""
    wanted = set(ids)
    found: list[ElementBase] = []

    def visit(elements: list[ElementBase]) -> None:
        for element in elements:
            if element.id in wanted:
                found.append(element)
            elif isinstance(element, GroupElement):
                visit(element.children)

    visit(document.elements)
    return found


@dataclass
class Clip:
    """Copied elements, the variables they use, and their images' assets and bytes.
    `origin` identifies the document."""

    elements: list[ElementBase]
    variables: list[Variable]
    origin: object
    pastes: int = field(default=0)
    assets: dict[str, tuple[Asset, bytes]] = field(default_factory=dict)


def copy(
    document: LabelDocument,
    ids: list[str],
    origin: object,
    asset_data: Mapping[str, bytes] | None = None,
) -> Clip:
    """Copy elements in stacking order, with the variables and image assets they use.

    `asset_data` is the bytes of the document's assets (DocumentPackage.assets).
    """
    elements = [e.model_copy(deep=True) for e in selected_roots(document, ids)]
    refs: set[str] = set()
    for element in elements:
        refs |= _variable_refs(element)
    refs = _with_inputs(refs, document)
    variables = [v.model_copy(deep=True) for v in document.variables if v.id in refs]
    images = [e for root in elements for e in _walk(root) if isinstance(e, ImageElement)]
    used = {sha for e in images for sha in e.assets()}
    assets = {
        a.sha256: (a.model_copy(), asset_data[a.sha256])
        for a in document.assets
        if a.sha256 in used and asset_data and a.sha256 in asset_data
    }
    return Clip(elements, variables, origin, assets=assets)


def paste(
    document: LabelDocument, clip: Clip, parent_id: str | None, origin: object
) -> tuple[Command, list[str]]:
    """The command that pastes a clip on top of a group or the top level, and the new IDs.

    In the document it came from, each paste moves a little further, so copies do not
    cover each other. Variables are matched by name; a missing one is added, unbound when
    its source is not in this document.
    """
    if not clip.elements:
        raise EditError("There is nothing to paste.")
    same = origin is clip.origin
    offset = PASTE_OFFSET * (clip.pastes + 1) if same else PASTE_OFFSET * clip.pastes
    commands: list[Command] = []
    mapping: dict[str, str] = {}
    by_name = {v.name: v for v in document.variables}
    taken = {v.id for v in document.variables} | {e.id for e in document.walk()}
    sources = {s.id for s in document.sources}
    added_variables = []
    for variable in clip.variables:
        match = by_name.get(variable.name)
        if match is not None:
            mapping[variable.id] = match.id
            continue
        added = variable.model_copy(deep=True)
        if added.id in taken:
            added.id = new_id()
        if added.source not in sources:
            added.source = added.column = None
        mapping[variable.id] = added.id
        added_variables.append(added)
    for added in added_variables:  # once every field has its ID here
        _remap_expressions(added, mapping)
        commands.append(AddVariable(added))
    listed = {a.sha256 for a in document.assets}
    for sha, (asset, _data) in clip.assets.items():
        if sha not in listed:  # the caller puts the bytes in the package
            commands.append(AddAsset(asset, label="Paste"))
    ids = []
    for element in clip.elements:
        pasted = with_new_ids(element)
        _rebind(pasted, mapping)
        if not same:
            _fix_folders(pasted)
        pasted.x = round(pasted.x + offset, 4)
        pasted.y = round(pasted.y + offset, 4)
        commands.append(InsertElement(pasted, parent_id))
        ids.append(pasted.id)
    clip.pastes += 1
    return Compound(commands, "Paste"), ids


def duplicate(document: LabelDocument, ids: list[str]) -> tuple[Command, list[str]]:
    """Copies of elements, each just above its original, moved a little."""
    commands: list[Command] = []
    new_ids: list[str] = []
    for element in selected_roots(document, ids):
        _, index, parent = container_of(document, element.id)
        copy_ = with_new_ids(element)
        copy_.x = round(copy_.x + PASTE_OFFSET, 4)
        copy_.y = round(copy_.y + PASTE_OFFSET, 4)
        commands.append((index, InsertElement(copy_, parent, index + 1)))
        new_ids.append(copy_.id)
    if not commands:
        raise EditError("Nothing is selected.")
    # Insert from the end so the earlier indexes stay correct.
    ordered = [c for _, c in sorted(commands, key=lambda item: item[0], reverse=True)]
    return Compound(ordered, "Duplicate"), new_ids


FLAG_LABELS = {
    ("locked", True): "Lock",
    ("locked", False): "Unlock",
    ("do_not_print", True): "Do not print",
    ("do_not_print", False): "Print",
}


def set_flag(document: LabelDocument, ids: list[str], flag: str, on: bool) -> Command:
    """Lock or unlock the selected elements, or mark whether they print (ADR-0042)."""
    roots = [e for e in selected_roots(document, ids) if getattr(e, flag) != on]
    if not roots:
        raise EditError("Nothing to change.")
    label = FLAG_LABELS[(flag, on)]
    return Compound(
        [SetProperties.build(document, e.id, label, **{flag: on}) for e in roots], label
    )


def delete(document: LabelDocument, ids: list[str]) -> Command:
    present = [e.id for e in selected_roots(document, ids)]
    if not present:
        raise EditError("Nothing is selected.")
    return Compound([RemoveElement(i) for i in present], "Delete")


# ---------------------------------------------------------------- groups


def group(document: LabelDocument, ids: list[str]) -> tuple[Command, list[str]]:
    """Put elements of one parent into a new group, in place, keeping their stacking order.

    The group's origin is the smallest x and y of the elements, so the children keep their
    positions on the label. Undo restores the elements at their old indexes.
    """
    roots = selected_roots(document, ids)
    if len(roots) < 2:
        raise EditError("Select two or more elements to group them.")
    places = [container_of(document, e.id) for e in roots]
    parents = {parent for _, _, parent in places}
    if len(parents) != 1:
        raise EditError("Elements in different groups cannot be grouped.")
    (parent,) = parents
    gx = min(e.x for e in roots)
    gy = min(e.y for e in roots)
    children = []
    for element in roots:
        child = element.model_copy(deep=True)
        child.x = round(child.x - gx, 4)
        child.y = round(child.y - gy, 4)
        children.append(child)
    new = GroupElement(x=gx, y=gy, children=children)
    top = max(index for _, index, _ in places)
    commands: list[Command] = [RemoveElement(e.id) for e in roots]
    commands.append(InsertElement(new, parent, top - (len(roots) - 1)))
    return Compound(commands, "Group"), [new.id]


def ungroup(document: LabelDocument, ids: list[str]) -> tuple[Command, list[str]]:
    """Replace groups by their children, at the group's place, without moving anything."""
    groups = [e for e in selected_roots(document, ids) if isinstance(e, GroupElement)]
    if not groups:
        raise EditError("Select a group to ungroup it.")
    commands: list[Command] = []
    new_ids: list[str] = []
    # From the top of the stack down, so the indexes of lower groups stay correct.
    for item in sorted(groups, key=lambda g: container_of(document, g.id)[1], reverse=True):
        _, index, parent = container_of(document, item.id)
        angle = math.radians(item.rotation)
        cos, sin = math.cos(angle), math.sin(angle)
        commands.append(RemoveElement(item.id))
        for offset, child in enumerate(item.children):
            moved = child.model_copy(deep=True)
            moved.x = round(item.x + child.x * cos - child.y * sin, 4)
            moved.y = round(item.y + child.x * sin + child.y * cos, 4)
            moved.rotation = round((child.rotation + item.rotation) % 360, 4)
            commands.append(InsertElement(moved, parent, index + offset))
            new_ids.append(moved.id)
    return Compound(commands, "Ungroup"), new_ids


def resize_group(
    document: LabelDocument, group_id: str, scale_x: float, scale_y: float
) -> list[Command]:
    """Commands that resize a group's children instead of scaling the group (ADR-0013).

    Child positions scale. Text, image and shape boxes get new sizes; a rotated child keeps
    its rotation and gets the box that fits the scaled area. A line's end moves the same
    way. Barcodes keep their module size, and text keeps its font size. A child group passes
    the scale on along its own axes.
    """
    item = document.find(group_id)
    if not isinstance(item, GroupElement):
        raise EditError(f"{group_id!r} is not a group.")
    if scale_x <= 0 or scale_y <= 0:
        raise EditError("A group cannot be mirrored.")
    commands: list[Command] = []

    def visit(parent: GroupElement, sx: float, sy: float) -> None:
        for child in parent.children:
            angle = math.radians(child.rotation)
            cos, sin = abs(math.cos(angle)), abs(math.sin(angle))
            # The scale along the child's own axes.
            along_x = math.hypot(sx * cos, sy * sin)
            along_y = math.hypot(sx * sin, sy * cos)
            changes: dict = {"x": round(child.x * sx, 4), "y": round(child.y * sy, 4)}
            if isinstance(child, TextElement | ImageElement | ShapeElement):
                changes["width"] = round(child.width * along_x, 4)
                changes["height"] = round(child.height * along_y, 4)
            elif isinstance(child, TableElement):
                changes |= resized(child, child.width * along_x, child.height * along_y)
            elif isinstance(child, LineElement):
                changes["dx"] = round(child.dx * along_x, 4)
                changes["dy"] = round(child.dy * along_y, 4)
            commands.append(SetProperties.build(document, child.id, "Resize", **changes))
            if isinstance(child, GroupElement):
                visit(child, along_x, along_y)

    visit(item, scale_x, scale_y)
    return commands
