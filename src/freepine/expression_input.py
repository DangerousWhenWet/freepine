"""An input for an expression (ADR-0040): computed fields and element conditions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from freepine.data.computed import Expressions, bound_text, refs_for
from freepine.document.model import Expression, LabelDocument
from freepine.editing.commands import Command
from freepine.expressions import ExpressionError


def expression_text(document: LabelDocument, expression: Expression | None) -> str:
    """The text as the user sees it: with the current names of its fields."""
    if expression is None:
        return ""
    return bound_text(expression, document.expression_names())


def expression_value(document: LabelDocument, text: str | None) -> dict[str, Any] | None:
    """The stored form of typed text: the text and the IDs of the names in it. None for
    blank text."""
    text = text or ""
    if not text.strip():
        return None
    return {"text": text, "refs": refs_for(text, document.expression_names())}


def expression_error(document: LabelDocument, expression: Expression | None) -> str:
    """The error of an expression, with its position, or ""."""
    if expression is None:
        return ""
    compiled = Expressions(document).compile(expression)
    if not isinstance(compiled, ExpressionError):
        return ""
    where = f" (character {compiled.offset + 1})" if compiled.offset is not None else ""
    return compiled.message.rstrip(".") + where + "."


def expression_input(
    panel: Any,  # a BoundFields
    document: Callable[[], LabelDocument],
    get: Callable[[], Expression | None],
    make: Callable[[dict[str, Any] | None], Command],
    mark: str,
    prefix: str,
    placeholder: str = "",
) -> ui.input:
    """An input bound to an expression, and its error below it. `make` gets the stored
    form, or None for blank text."""
    field = (
        ui.input(placeholder=placeholder)
        .props(f'prefix="{prefix}" aria-label="{prefix}" spellcheck=false autocorrect=off')
        .classes("w-full ol-expression")
        .mark(mark)
    )
    panel._field(
        field,
        lambda: expression_text(document(), get()),
        lambda text: make(expression_value(document(), text)),
    )
    error = ui.label().classes("ol-note ol-expression-error").props('role="status"')
    error.mark(f"{mark}-error")

    def show() -> None:
        error.text = expression_error(document(), get())

    panel._watchers.append(show)
    return field
