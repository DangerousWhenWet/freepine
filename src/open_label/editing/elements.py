"""New elements, copies with new IDs, and the commands to add, delete and paste them."""

from __future__ import annotations

from dataclasses import dataclass, field

from open_label.document.model import (
    BarcodeElement,
    ElementBase,
    GroupElement,
    LabelDocument,
    LiteralPart,
    LiteralRun,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
    new_id,
)
from open_label.editing.commands import (
    AddVariable,
    Command,
    Compound,
    EditError,
    InsertElement,
    RemoveElement,
    container_of,
)

NEW_TEXT = "Text"
NEW_BARCODE_DATA = "OpenLabel"
NEW_MODULE = 0.5  # mm
PASTE_OFFSET = 2.0  # mm, so a pasted copy does not hide its original


def new_text(document: LabelDocument) -> TextElement:
    """A text box in the middle of the label."""
    label = document.label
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
    label = document.label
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
        if isinstance(item, TextElement):
            refs |= {r.variable for r in item.runs if isinstance(r, VariableRun)}
        elif isinstance(item, BarcodeElement):
            refs |= {p.variable for p in item.data if isinstance(p, VariablePart)}
    return refs


def _rebind(element: ElementBase, mapping: dict[str, str]) -> None:
    for item in _walk(element):
        parts = item.runs if isinstance(item, TextElement) else getattr(item, "data", [])
        for part in parts:
            if isinstance(part, VariableRun | VariablePart) and part.variable in mapping:
                part.variable = mapping[part.variable]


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
    """Copied elements and the variables they use. `origin` identifies the document."""

    elements: list[ElementBase]
    variables: list[Variable]
    origin: object
    pastes: int = field(default=0)


def copy(document: LabelDocument, ids: list[str], origin: object) -> Clip:
    """Copy elements in stacking order, with the variables they refer to."""
    elements = [e.model_copy(deep=True) for e in selected_roots(document, ids)]
    refs: set[str] = set()
    for element in elements:
        refs |= _variable_refs(element)
    variables = [v.model_copy() for v in document.variables if v.id in refs]
    return Clip(elements, variables, origin)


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
    for variable in clip.variables:
        match = by_name.get(variable.name)
        if match is not None:
            mapping[variable.id] = match.id
            continue
        added = variable.model_copy()
        if added.id in taken:
            added.id = new_id()
        if added.source not in sources:
            added.source = added.column = None
        mapping[variable.id] = added.id
        commands.append(AddVariable(added))
    ids = []
    for element in clip.elements:
        pasted = with_new_ids(element)
        _rebind(pasted, mapping)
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


def delete(document: LabelDocument, ids: list[str]) -> Command:
    present = [e.id for e in selected_roots(document, ids)]
    if not present:
        raise EditError("Nothing is selected.")
    return Compound([RemoveElement(i) for i in present], "Delete")
