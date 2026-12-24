"""Reversible edit commands and the undo history (ADR-0006).

A command changes the document and can undo exactly that change. Commands are built from
the current document, validated when they are built, and refer to elements by ID, so they
stay valid after other commands are undone and redone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from freepine.document.model import (
    FIT,
    Asset,
    BarcodeElement,
    ElementBase,
    Expression,
    GroupElement,
    Guides,
    ImageElement,
    LabelDocument,
    Lookup,
    Media,
    PrintSettings,
    Source,
    TableElement,
    TextElement,
    Variable,
    VariablePart,
    VariableRun,
    text_boxes,
)

SHEET_PAGE = (215.9, 279.4)  # mm, US Letter: the page when media becomes a sheet


class EditError(ValueError):
    """The edit is not possible. The message is for the user."""


# ---------------------------------------------------------------- tree helpers


def container_of(document: LabelDocument, element_id: str) -> tuple[list, int, str | None]:
    """The list that holds an element, its index there, and the parent group's ID."""

    def search(items: list, parent: str | None):
        for index, item in enumerate(items):
            if item.id == element_id:
                return items, index, parent
            if isinstance(item, GroupElement) and (found := search(item.children, item.id)):
                return found
        return None

    found = search(document.elements, None)
    if found is None:
        raise EditError(f"There is no element {element_id!r}.")
    return found


def children_of(document: LabelDocument, parent_id: str | None) -> list:
    """The child list of a group, or the top level for None."""
    if parent_id is None:
        return document.elements
    parent = document.find(parent_id)
    if not isinstance(parent, GroupElement):
        raise EditError(f"{parent_id!r} is not a group.")
    return parent.children


def _element(document: LabelDocument, element_id: str) -> ElementBase:
    element = document.find(element_id)
    if element is None:
        raise EditError(f"There is no element {element_id!r}.")
    return element


# ---------------------------------------------------------------- commands


class Command:
    """One reversible change. `label` names it in the Edit menu, for example "Move"."""

    label: str = "Edit"

    def apply(self, document: LabelDocument) -> None:
        raise NotImplementedError

    def revert(self, document: LabelDocument) -> None:
        raise NotImplementedError

    def merge(self, other: Command) -> Command | None:
        """Combine with a following command into one step, or None if they do not merge."""
        return None


@dataclass
class SetProperties(Command):
    """Set fields of one element, for example x and y for a move."""

    element_id: str
    new: dict[str, Any]
    old: dict[str, Any] = field(default_factory=dict)
    label: str = "Change"

    @classmethod
    def build(
        cls, document: LabelDocument, element_id: str, label: str = "Change", **changes: Any
    ) -> SetProperties:
        """Validate the changes against the element's model and record the old values."""
        element = _element(document, element_id)
        if "id" in changes or "type" in changes:
            raise EditError("The ID and type of an element cannot change.")
        try:
            checked = type(element).model_validate(
                {**element.model_dump(), **changes}, strict=False
            )
        except ValidationError as error:
            raise EditError(f"Invalid value: {error.errors()[0]['msg']}") from error
        new = {name: _copy(getattr(checked, name)) for name in changes}
        old = {name: _copy(getattr(element, name)) for name in changes}
        return cls(element_id, new, old, label)

    def apply(self, document: LabelDocument) -> None:
        element = _element(document, self.element_id)
        for name, value in self.new.items():
            setattr(element, name, _copy(value))

    def revert(self, document: LabelDocument) -> None:
        element = _element(document, self.element_id)
        for name, value in self.old.items():
            setattr(element, name, _copy(value))

    def merge(self, other: Command) -> Command | None:
        if (
            isinstance(other, SetProperties)
            and other.element_id == self.element_id
            and other.label == self.label
            and other.new.keys() == self.new.keys()
        ):
            return SetProperties(self.element_id, other.new, self.old, self.label)
        return None


@dataclass
class SetMedia(Command):
    """Change the media definition, which includes the label size."""

    new: Media
    old: Media
    label: str = "Change media"

    @classmethod
    def build(cls, document: LabelDocument, **changes: Any) -> SetMedia:
        """Change some fields. A new label size keeps the gap between labels."""
        old = document.media
        values = old.model_dump()
        for size, pitch in (("width", "pitch_x"), ("height", "pitch_y")):
            if size in changes and pitch not in changes:
                values[pitch] = changes[size] + (getattr(old, pitch) - getattr(old, size))
        values.update(changes)
        if values["kind"] != "sheet":
            values.update(rows=None, page=None)
        elif values["page"] is None:  # becomes a sheet: US Letter, or larger if needed
            right = values["margin_left"] + (values["columns"] - 1) * values["pitch_x"]
            right += values["width"]
            page_h = max(SHEET_PAGE[1], values["margin_top"] + values["height"])
            free = page_h - values["margin_top"] - values["height"] + FIT
            rows = int(free // values["pitch_y"]) + 1
            values.update(page={"width": max(SHEET_PAGE[0], right), "height": page_h}, rows=rows)
        if values["kind"] == "tape":
            values["columns"] = 1
        try:
            new = Media.model_validate(values)
        except ValidationError as error:
            raise EditError(f"Invalid value: {_message(error)}") from error
        return cls(new, old.model_copy(deep=True))

    def apply(self, document: LabelDocument) -> None:
        document.media = self.new.model_copy(deep=True)

    def revert(self, document: LabelDocument) -> None:
        document.media = self.old.model_copy(deep=True)

    def merge(self, other: Command) -> Command | None:
        if isinstance(other, SetMedia):
            return SetMedia(other.new, self.old, self.label)
        return None


def _message(error: ValidationError) -> str:
    message = error.errors()[0]["msg"]
    return message.removeprefix("Value error, ")


@dataclass
class SetGuides(Command):
    """Replace the guide lines."""

    new: Guides
    old: Guides
    label: str = "Move guide"

    @classmethod
    def build(
        cls, document: LabelDocument, vertical: list[float], horizontal: list[float]
    ) -> SetGuides:
        try:
            new = Guides(
                vertical=sorted(round(v, 4) for v in vertical),
                horizontal=sorted(round(h, 4) for h in horizontal),
            )
        except (ValidationError, TypeError) as error:
            raise EditError("Invalid guide position.") from error
        return cls(new, document.guides.model_copy(deep=True))

    def apply(self, document: LabelDocument) -> None:
        document.guides = self.new.model_copy(deep=True)

    def revert(self, document: LabelDocument) -> None:
        document.guides = self.old.model_copy(deep=True)


@dataclass
class SetIncludeFonts(Command):
    """Turn "Include fonts in this file" on or off (ADR-0024)."""

    new: bool
    old: bool
    label: str = "Include fonts"

    def apply(self, document: LabelDocument) -> None:
        document.include_fonts = self.new

    def revert(self, document: LabelDocument) -> None:
        document.include_fonts = self.old


@dataclass
class SetVariable(Command):
    """Change fields of a variable, for example a counter's settings (ADR-0026)."""

    variable_id: str
    new: dict[str, Any]
    old: dict[str, Any]
    label: str = "Change field"

    @classmethod
    def build(
        cls, document: LabelDocument, variable_id: str, label: str = "Change field", **changes: Any
    ) -> SetVariable:
        variable = _variable(document, variable_id)
        if "id" in changes:
            raise EditError("The ID of a field cannot change.")
        try:
            checked = Variable.model_validate({**variable.model_dump(), **changes}, strict=False)
        except ValidationError as error:
            raise EditError(f"Invalid value: {error.errors()[0]['msg']}") from error
        new = {name: _copy(getattr(checked, name)) for name in changes}
        old = {name: _copy(getattr(variable, name)) for name in changes}
        command = cls(variable_id, new, old, label)
        _check_with(document, command)  # for example a quantity field asked for each label
        return command

    def apply(self, document: LabelDocument) -> None:
        variable = _variable(document, self.variable_id)
        for name, value in self.new.items():
            setattr(variable, name, _copy(value))

    def revert(self, document: LabelDocument) -> None:
        variable = _variable(document, self.variable_id)
        for name, value in self.old.items():
            setattr(variable, name, _copy(value))

    def merge(self, other: Command) -> Command | None:
        if (
            isinstance(other, SetVariable)
            and other.variable_id == self.variable_id
            and other.label == self.label
            and other.new.keys() == self.new.keys()
        ):
            return SetVariable(self.variable_id, other.new, self.old, self.label)
        return None


def checked(document: LabelDocument, command: Command) -> Command:
    """The command, if it leaves the document valid as a whole. Raise EditError."""
    _check_with(document, command)
    return command


def _check_with(document: LabelDocument, command: Command) -> None:
    """Refuse a command that would leave the document invalid as a whole."""
    trial = document.model_copy(deep=True)
    command.apply(trial)
    try:
        trial.check()
    except ValueError as error:
        message = str(error)
        raise EditError(message[:1].upper() + message[1:] + ".") from error


@dataclass
class SetPrint(Command):
    """Replace the print settings: quantity field, default filter, form order and print
    when complete (ADR-0039, ADR-0041). Empty settings are stored as none."""

    new: PrintSettings | None
    label: str = "Change print settings"
    _old: PrintSettings | None = None

    @classmethod
    def build(
        cls,
        document: LabelDocument,
        new: PrintSettings | None,
        label: str = "Change print settings",
    ) -> SetPrint:
        if new is not None and new.empty():
            new = None
        command = cls(_copy(new), label)
        _check_with(document, command)
        return command

    def apply(self, document: LabelDocument) -> None:
        self._old = _copy(document.print)
        document.print = _copy(self.new)

    def revert(self, document: LabelDocument) -> None:
        document.print = _copy(self._old)


def _variable(document: LabelDocument, variable_id: str) -> Variable:
    for variable in document.variables:
        if variable.id == variable_id:
            return variable
    raise EditError("The field does not exist.")


@dataclass
class AddSource(Command):
    """Link a data source (ADR-0027)."""

    source: Source
    label: str = "Link data"

    def apply(self, document: LabelDocument) -> None:
        """A source linked to a label that has a driving source becomes a lookup source
        without a key: the user chooses the key next (ADR-0037)."""
        if any(s.id == self.source.id for s in document.sources):
            raise EditError("A source with the same ID already exists.")
        source = self.source.model_copy(deep=True)
        if source.lookup is None and document.driving() is not None:
            source.lookup = Lookup()
        document.sources.append(source)

    def revert(self, document: LabelDocument) -> None:
        document.sources = [s for s in document.sources if s.id != self.source.id]


@dataclass
class SetSource(Command):
    """Replace the definition of a source with the same ID (ADR-0028)."""

    source: Source
    label: str = "Change data source"
    _old: Source | None = None

    def apply(self, document: LabelDocument) -> None:
        for index, old in enumerate(document.sources):
            if old.id == self.source.id:
                self._old = old.model_copy(deep=True)
                document.sources[index] = self.source.model_copy(deep=True)
                return
        raise EditError("The source does not exist.")

    def revert(self, document: LabelDocument) -> None:
        assert self._old is not None
        for index, old in enumerate(document.sources):
            if old.id == self.source.id:
                document.sources[index] = self._old.model_copy(deep=True)


def set_lookup(document: LabelDocument, source_id: str, lookup: Lookup) -> SetSource:
    """The command that gives a lookup source a new key (ADR-0037). Raises EditError for a
    key that would make a cycle."""
    source = next((s for s in document.sources if s.id == source_id), None)
    if source is None or source.lookup is None:
        raise EditError("The source is not a lookup source.")
    command = SetSource(source.model_copy(update={"lookup": lookup}, deep=True), "Change lookup")
    _check_with(document, command)
    return command


@dataclass
class MakeDriving(Command):
    """Make a lookup source drive the records. The old driving source becomes a lookup
    without a key: the user chooses one next (ADR-0037)."""

    source_id: str
    label: str = "Make driving source"
    _old: list = field(default_factory=list)

    def apply(self, document: LabelDocument) -> None:
        if not any(s.id == self.source_id for s in document.sources):
            raise EditError("The source does not exist.")
        self._old = [s.model_copy(deep=True) for s in document.sources]
        for source in document.sources:
            if source.id == self.source_id:
                source.lookup = None
            elif source.lookup is None:
                source.lookup = Lookup()

    def revert(self, document: LabelDocument) -> None:
        document.sources = [s.model_copy(deep=True) for s in self._old]


def variable_uses(document: LabelDocument, variable_ids: set[str]) -> list[ElementBase]:
    """The text, table and barcode elements that use any of these variables."""
    found = []
    for element in document.walk():
        refs = {
            r.variable
            for box in text_boxes(element)
            for r in box.runs
            if isinstance(r, VariableRun)
        }
        if isinstance(element, BarcodeElement):
            refs = {p.variable for p in element.data if isinstance(p, VariablePart)}
        if refs & variable_ids:
            found.append(element)
    return found


def element_label(element: ElementBase) -> str:
    """An element in a sentence: its name, or "a text", "a barcode", "an element"."""
    if element.name:
        return f'"{element.name}"'
    return {"text": "a text", "barcode": "a barcode", "image": "an image", "table": "a table"}.get(
        element.type, "an element"
    )


def expression_uses(document: LabelDocument, variable_ids: set[str]) -> list[str]:
    """Where expressions use any of these fields (ADR-0040): 'the field "Total"', "the
    condition of a text", 'the default of "Qty"', and the inputs whose remembered values
    use one as their key (ADR-0049). Such a field cannot be removed."""
    found = []
    for variable in document.variables:
        if (
            variable.expression is not None
            and set(variable.expression.refs.values()) & variable_ids
        ):
            found.append(f'the field "{variable.name}"')
        default = variable.prompt.default if variable.prompt is not None else None
        if default is not None and set(default.refs.values()) & variable_ids:
            found.append(f'the default of "{variable.name}"')
        if variable.prompt is not None and variable.prompt.remember_by in variable_ids:
            found.append(f'the remembered values of "{variable.name}"')
    for element in document.walk():
        condition = element.visible_when
        if condition is not None and set(condition.refs.values()) & variable_ids:
            found.append(f"the condition of {element_label(element)}")
        source = element.source if isinstance(element, ImageElement) else None
        if source is not None and set(source.name.refs.values()) & variable_ids:
            found.append(f"the image name of {element_label(element)}")
    return found


@dataclass
class Rebind(Command):
    """Write every expression with the current names of its fields (ADR-0040), for
    example after a rename. Put it after the rename in a Compound."""

    label: str = "Rename field"
    _old: dict[tuple[str, str], Any] = field(default_factory=dict)  # (kind, ID): Expression

    def _places(self, document: LabelDocument):
        for variable in document.variables:
            yield ("field", variable.id), variable, "expression"
            if variable.prompt is not None:
                yield ("default", variable.id), variable.prompt, "default"
        for element in document.walk():
            yield ("element", element.id), element, "visible_when"
            if isinstance(element, ImageElement) and element.source is not None:
                yield ("image", element.id), element.source, "name"

    def apply(self, document: LabelDocument) -> None:
        from freepine.data.computed import bound_text, refs_for

        names = document.expression_names()
        self._old = {}
        for key, owner, attribute in self._places(document):
            expression = getattr(owner, attribute)
            if expression is None:
                continue
            text = bound_text(expression, names)
            refs = refs_for(text, names)
            if text != expression.text or refs != expression.refs:
                self._old[key] = _copy(expression)
                setattr(owner, attribute, Expression(text=text, refs=refs))

    def revert(self, document: LabelDocument) -> None:
        for key, owner, attribute in self._places(document):
            if key in self._old:
                setattr(owner, attribute, _copy(self._old[key]))

    def merge(self, other: Command) -> Command | None:
        if isinstance(other, Rebind):  # undo goes back to the first names
            merged = Rebind(self.label)
            merged._old = {**other._old, **self._old}
            return merged
        return None


def rename_field(document: LabelDocument, variable_id: str, name: str) -> Command:
    """Rename a field, and write the expressions with the new names. Raise EditError."""
    rename = SetVariable.build(document, variable_id, "Rename field", name=name)
    return Compound([rename, Rebind()], "Rename field")


@dataclass
class RemoveVariables(Command):
    """Remove variables, and a source when `source_id` is set. Text runs and barcode parts
    that use the variables are removed with them (ADR-0027)."""

    variable_ids: list[str]
    source_id: str | None = None
    label: str = "Remove field"
    _old_sources: list = field(default_factory=list)
    _old_variables: list = field(default_factory=list)
    _old_parts: dict[str, list] = field(default_factory=dict)  # element ID: runs, cells or data
    _old_print: Any = None

    def apply(self, document: LabelDocument) -> None:
        gone = set(self.variable_ids)
        self._old_sources = [s.model_copy(deep=True) for s in document.sources]
        self._old_variables = [v.model_copy(deep=True) for v in document.variables]
        self._old_print = _copy(document.print)
        settings = document.print
        if settings is not None:  # the quantity, filter and form lose the fields (ADR-0039)
            if settings.quantity_field in gone:
                settings.quantity_field = None
            settings.filter = [c for c in settings.filter if c.field not in gone]
            settings.form = [i for i in settings.form if i not in gone]
            if settings.empty():
                document.print = None
        self._old_parts = {}
        for element in variable_uses(document, gone):
            if isinstance(element, TextElement):
                self._old_parts[element.id] = [r.model_copy(deep=True) for r in element.runs]
                element.runs = [
                    r
                    for r in element.runs
                    if not (isinstance(r, VariableRun) and r.variable in gone)
                ]
            elif isinstance(element, TableElement):
                self._old_parts[element.id] = [c.model_copy(deep=True) for c in element.cells]
                for cell in element.cells:
                    cell.runs = [
                        r
                        for r in cell.runs
                        if not (isinstance(r, VariableRun) and r.variable in gone)
                    ]
            elif isinstance(element, BarcodeElement):
                self._old_parts[element.id] = [p.model_copy(deep=True) for p in element.data]
                element.data = [
                    p
                    for p in element.data
                    if not (isinstance(p, VariablePart) and p.variable in gone)
                ]
        document.variables = [v for v in document.variables if v.id not in gone]
        if self.source_id is not None:
            document.sources = [s for s in document.sources if s.id != self.source_id]
        for source in document.sources:  # a lookup whose key is gone needs a new one
            if source.lookup is not None and source.lookup.key_field in gone:
                source.lookup.key_field = None
        for variable in document.variables:
            if variable.prompt is not None and variable.prompt.remember_by in gone:
                variable.prompt.remember_by = None

    def revert(self, document: LabelDocument) -> None:
        document.sources = [s.model_copy(deep=True) for s in self._old_sources]
        document.variables = [v.model_copy(deep=True) for v in self._old_variables]
        document.print = _copy(self._old_print)
        for element in document.walk():
            parts = self._old_parts.get(element.id)
            if parts is None:
                continue
            copies = [p.model_copy(deep=True) for p in parts]
            if isinstance(element, TextElement):
                element.runs = copies
            elif isinstance(element, TableElement):
                element.cells = copies
            elif isinstance(element, BarcodeElement):
                element.data = copies


@dataclass
class AddVariable(Command):
    """Add a variable to the document, for example with pasted elements that use it."""

    variable: Variable
    label: str = "Add field"

    def apply(self, document: LabelDocument) -> None:
        if any(v.id == self.variable.id for v in document.variables):
            raise EditError("A field with the same ID already exists.")
        if self.variable.source is not None and self.variable.source not in {
            s.id for s in document.sources
        }:
            raise EditError(f"The field {self.variable.name!r} refers to an unknown source.")
        document.variables.append(self.variable.model_copy(deep=True))

    def revert(self, document: LabelDocument) -> None:
        document.variables[:] = [v for v in document.variables if v.id != self.variable.id]


def _copy(value: Any) -> Any:
    if hasattr(value, "model_copy"):
        return value.model_copy(deep=True)
    if isinstance(value, list):
        return [_copy(v) for v in value]
    return value


@dataclass
class InsertElement(Command):
    """Insert an element (with its children) into a group or the top level."""

    element: ElementBase
    parent_id: str | None = None
    index: int | None = None  # None: on top
    label: str = "Add"

    def apply(self, document: LabelDocument) -> None:
        existing = {e.id for e in document.walk()}
        new_ids = [self.element.id]
        if isinstance(self.element, GroupElement):
            new_ids += [e.id for e in _walk(self.element.children)]
        if existing & set(new_ids) or len(set(new_ids)) != len(new_ids):
            raise EditError("An element with the same ID already exists.")
        items = children_of(document, self.parent_id)
        index = len(items) if self.index is None else self.index
        items.insert(index, self.element.model_copy(deep=True))

    def revert(self, document: LabelDocument) -> None:
        items, index, _ = container_of(document, self.element.id)
        del items[index]


@dataclass
class AddAsset(Command):
    """List an asset in the document. Its bytes are in the DocumentPackage, by SHA-256."""

    asset: Asset
    label: str = "Add image"
    _added: bool = False

    def apply(self, document: LabelDocument) -> None:
        self._added = all(a.sha256 != self.asset.sha256 for a in document.assets)
        if self._added:
            document.assets.append(self.asset.model_copy())

    def revert(self, document: LabelDocument) -> None:
        if self._added:
            document.assets[:] = [a for a in document.assets if a.sha256 != self.asset.sha256]


@dataclass
class RemoveElement(Command):
    """Remove an element and its children."""

    element_id: str
    label: str = "Delete"
    _removed: ElementBase | None = None
    _parent_id: str | None = None
    _index: int = 0

    def apply(self, document: LabelDocument) -> None:
        items, index, parent = container_of(document, self.element_id)
        self._removed, self._parent_id, self._index = items.pop(index), parent, index

    def revert(self, document: LabelDocument) -> None:
        assert self._removed is not None
        children_of(document, self._parent_id).insert(self._index, self._removed)


@dataclass
class MoveInTree(Command):
    """Move an element to another position in the stacking order or into another group."""

    element_id: str
    parent_id: str | None
    index: int  # position in the new parent after the element was taken out
    label: str = "Arrange"
    _old_parent: str | None = None
    _old_index: int = 0

    def apply(self, document: LabelDocument) -> None:
        element = _element(document, self.element_id)
        if self.parent_id is not None:
            if self.parent_id == self.element_id or (
                isinstance(element, GroupElement)
                and self.parent_id in {e.id for e in _walk(element.children)}
            ):
                raise EditError("A group cannot be put inside itself.")
            children_of(document, self.parent_id)  # checks that it is a group
        items, index, parent = container_of(document, self.element_id)
        self._old_parent, self._old_index = parent, index
        del items[index]
        target = children_of(document, self.parent_id)
        target.insert(min(max(self.index, 0), len(target)), element)

    def revert(self, document: LabelDocument) -> None:
        items, index, _ = container_of(document, self.element_id)
        element = items.pop(index)
        children_of(document, self._old_parent).insert(self._old_index, element)


@dataclass
class Compound(Command):
    """Several commands as one undo step. If one fails, the earlier ones are undone."""

    commands: list[Command]
    label: str = "Edit"

    def apply(self, document: LabelDocument) -> None:
        done: list[Command] = []
        try:
            for command in self.commands:
                command.apply(document)
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.revert(document)
            raise

    def revert(self, document: LabelDocument) -> None:
        for command in reversed(self.commands):
            command.revert(document)

    def merge(self, other: Command) -> Command | None:
        """Merge with a compound of the same label whose parts merge pairwise."""
        if (
            not isinstance(other, Compound)
            or other.label != self.label
            or len(other.commands) != len(self.commands)
        ):
            return None
        merged = [a.merge(b) for a, b in zip(self.commands, other.commands, strict=True)]
        if any(m is None for m in merged):
            return None
        return Compound(merged, self.label)


def _walk(elements: list):
    for element in elements:
        yield element
        if isinstance(element, GroupElement):
            yield from _walk(element.children)


# ---------------------------------------------------------------- history


HISTORY_BYTES = 200 * 1024 * 1024  # ADR-0018


def estimate_size(value: Any, _seen: set[int] | None = None) -> int:
    """A rough size in bytes of a command and what it holds. Objects count once."""
    seen = set() if _seen is None else _seen
    if isinstance(value, str | bytes | bytearray):
        return 40 + len(value)
    if value is None or isinstance(value, bool | int | float):
        return 16
    if id(value) in seen:
        return 0
    seen.add(id(value))
    if isinstance(value, dict):
        return 64 + sum(estimate_size(k, seen) + estimate_size(v, seen) for k, v in value.items())
    if isinstance(value, list | tuple | set):
        return 56 + sum(estimate_size(v, seen) for v in value)
    if hasattr(value, "__dict__"):
        return 64 + sum(estimate_size(v, seen) for v in vars(value).values())
    return 64


class History:
    """Undo and redo stacks for one document.

    The undo and redo steps together stay under `max_bytes` (estimated): a new step that
    goes over drops the oldest undo steps first, but never the newest one (ADR-0018).
    `limit` also caps the number of steps (None: no cap). `merge=True` on execute combines
    a command with the previous one when they merge, for example repeated arrow-key nudges.
    """

    def __init__(
        self,
        document: LabelDocument,
        limit: int | None = None,
        max_bytes: int | None = HISTORY_BYTES,
    ) -> None:
        self.document = document
        self.limit = limit
        self.max_bytes = max_bytes
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self._sizes: dict[int, int] = {}  # by id() of the command
        self._bytes = 0
        self._saved: int | None = 0  # undo depth at the last save; None: not reachable
        self._listeners: list[Callable[[], None]] = []

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _changed(self) -> None:
        for listener in self._listeners:
            listener()

    def execute(self, command: Command, merge: bool = False) -> None:
        """Apply a command and record it. A failing command changes nothing."""
        command.apply(self.document)
        self._forget(self._redo)
        self._redo.clear()
        if merge and self._undo and len(self._undo) != self._saved:
            merged = self._undo[-1].merge(command)
            if merged is not None:
                self._forget([self._undo[-1]])
                self._undo[-1] = merged
                self._remember(merged)
                self._trim()
                self._changed()
                return
        self._undo.append(command)
        self._remember(command)
        if self._saved is not None and self._saved >= len(self._undo):
            self._saved = None  # the saved state was on the redo stack
        self._trim()
        self._changed()

    @property
    def size(self) -> int:
        """The estimated bytes held by the undo and redo steps."""
        return self._bytes

    def _remember(self, command: Command) -> None:
        size = estimate_size(command)
        self._sizes[id(command)] = size
        self._bytes += size

    def _forget(self, commands: list[Command]) -> None:
        for command in commands:
            self._bytes -= self._sizes.pop(id(command), 0)

    def _trim(self) -> None:
        """Drop the oldest undo steps over the count limit or the memory ceiling."""

        def over() -> bool:
            if len(self._undo) <= 1:
                return False
            if self.limit is not None and len(self._undo) > self.limit:
                return True
            return self.max_bytes is not None and self.size > self.max_bytes

        while over():
            self._forget([self._undo.pop(0)])
            if self._saved is not None:
                self._saved = self._saved - 1 if self._saved > 0 else None

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label(self) -> str | None:
        return self._undo[-1].label if self._undo else None

    @property
    def redo_label(self) -> str | None:
        return self._redo[-1].label if self._redo else None

    def undo(self) -> None:
        if not self._undo:
            return
        command = self._undo.pop()
        command.revert(self.document)
        self._redo.append(command)
        self._changed()

    def redo(self) -> None:
        if not self._redo:
            return
        command = self._redo.pop()
        command.apply(self.document)
        self._undo.append(command)
        self._changed()

    def mark_saved(self) -> None:
        self._saved = len(self._undo)
        self._changed()

    def mark_unsaved(self) -> None:
        """No undo depth matches the file (a restored recovery copy)."""
        self._saved = None
        self._changed()

    @property
    def modified(self) -> bool:
        """True when the document differs from the last saved state."""
        return self._saved != len(self._undo)
