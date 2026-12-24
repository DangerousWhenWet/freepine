"""Computed fields and conditional elements (ADR-0040): their values for one record.

The expressions are stored with the IDs of the fields that they use. The IDs decide: the
text is evaluated with each name replaced by the current name of its field, so a renamed
field keeps working, and a stale name cannot point to another field.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

from freepine.data.formats import apply
from freepine.data.value import Value
from freepine.document.model import (
    Expression,
    GroupElement,
    ImageElement,
    LabelDocument,
    Prompt,
    Variable,
)
from freepine.expressions import (
    Compiled,
    EvaluationError,
    ExpressionError,
    Val,
    compile_expression,
    evaluate,
    name_positions,
    rebind,
    to_text,
    truthy,
)


@lru_cache(maxsize=1024)
def _compile(text: str, known: frozenset[str]) -> Compiled | ExpressionError:
    try:
        return compile_expression(text, known)
    except ExpressionError as error:
        return error


def bound_text(expression: Expression, names: Mapping[str, str]) -> str:
    """The text with the names of its `refs` replaced by the current names of their
    fields. `names` maps field IDs to expression names."""
    mapping = {
        name: names[field_id]
        for name, field_id in expression.refs.items()
        if field_id in names and names[field_id] != name
    }
    return rebind(expression.text, mapping) if mapping else expression.text


def refs_for(text: str, names: Mapping[str, str]) -> dict[str, str]:
    """The `refs` of an expression typed with the current field names."""
    ids = {name: field_id for field_id, name in names.items()}
    return {name: ids[name] for name, _, _ in name_positions(text) if name in ids}


def input_value(value: Value | None) -> Val:
    """A field's value in expressions: a number for counters, a date for print dates
    and times, the value before its format for other fields."""
    if value is None:
        return ""
    return value.typed if value.typed is not None else value.text


@dataclass(frozen=True)
class ExpressionProblem:
    """An expression that cannot be used: the label does not print (ADR-0040)."""

    error: ExpressionError
    field: Variable | None = None
    element_id: str | None = None
    place: str = "condition"  # of the element


class Expressions:
    """The expressions of one document, ready to evaluate."""

    def __init__(self, document: LabelDocument) -> None:
        self.document = document
        self.names = document.expression_names()  # field ID: name
        self.ids = {name: field_id for field_id, name in self.names.items()}
        self.known = frozenset(self.ids)
        self.fields = {v.id: v for v in document.variables}
        self.computed = [v for v in document.variables if v.expression is not None]
        # prompted fields with a default (ADR-0041, #346)
        self.defaulted = [v for v in document.variables if v.prompt and v.prompt.has_default]
        self.conditional = any(e.visible_when is not None for e in document.walk())
        self.unprinted = any(e.do_not_print for e in document.walk())  # ADR-0042
        self.image_elements = [  # ADR-0043
            e for e in document.walk() if isinstance(e, ImageElement) and e.source is not None
        ]

    def compile(self, expression: Expression) -> Compiled | ExpressionError:
        return _compile(bound_text(expression, self.names), self.known)

    def problems(self) -> list[ExpressionProblem]:
        """Computed fields, conditions and image names with a syntax error, an unknown name
        or an unknown function."""
        found = []
        for variable in self.computed:
            compiled = self.compile(variable.expression)
            if isinstance(compiled, ExpressionError):
                found.append(ExpressionProblem(compiled, field=variable))
        for element in self.document.walk():
            if element.visible_when is not None:
                compiled = self.compile(element.visible_when)
                if isinstance(compiled, ExpressionError):
                    found.append(ExpressionProblem(compiled, element_id=element.id))
        for element in self.image_elements:
            compiled = self.compile(element.source.name)
            if isinstance(compiled, ExpressionError):
                found.append(ExpressionProblem(compiled, element_id=element.id, place="image name"))
        return found

    def inputs(self, compiled: Compiled, values: Mapping[str, Value]) -> dict[str, Val]:
        """The values that an expression uses, by name."""
        return self._inputs(compiled, values.get)[0]

    def _inputs(self, compiled: Compiled, value_of) -> tuple[dict[str, Val], bool]:
        inputs: dict[str, Val] = {}
        provisional = False
        for name in compiled.names:
            used = value_of(self.ids[name])
            provisional = provisional or (used is not None and used.provisional)
            inputs[name] = input_value(used)
        return inputs, provisional

    def resolve(
        self, values: Mapping[str, Value], needed: Iterable[str] | None = None
    ) -> dict[str, Value]:
        """The values with the computed fields calculated from the other values. With
        `needed`, only those computed fields and the ones they use. An error makes the
        field empty, with the message as its problem."""
        result = dict(values)
        if not self.computed and not self.defaulted:
            return result
        done: dict[str, Value] = {}

        def value_of(field_id: str) -> Value | None:
            variable = self.fields.get(field_id)
            if variable is None:
                return result.get(field_id)
            if variable.expression is None:
                given = values.get(field_id)
                if not _from_default(variable, given):
                    return result.get(field_id)
                if field_id not in done:
                    done[field_id] = Value("", defaulted=True)  # a default that uses itself
                    done[field_id] = result[field_id] = self._default(variable, value_of, given)
                return done[field_id]
            if field_id in done:
                return done[field_id]
            done[field_id] = Value("", problem="The field uses itself.", failed=True)
            compiled = self.compile(variable.expression)
            if isinstance(compiled, ExpressionError):
                value = Value("", problem=f"The expression has an error: {compiled}", failed=True)
            else:
                inputs, provisional = self._inputs(compiled, value_of)
                try:
                    calculated = evaluate(compiled, inputs)
                except EvaluationError as error:
                    value = Value("", provisional, problem=str(error), failed=True)
                else:
                    text = apply(variable.format, to_text(calculated))
                    value = Value(text, provisional, typed=calculated)
            done[field_id] = result[field_id] = value
            return value

        wanted = (
            list(needed)
            if needed is not None
            else [v.id for v in self.defaulted] + [v.id for v in self.computed]
        )
        for field_id in wanted:
            value_of(field_id)
        return result

    def default_text(self, variable: Variable, value_of) -> str:
        """A prompt's default as the form shows it (#346). `value_of` gives the values
        of the fields that it uses; an error gives "". A checkbox without a default is
        unchecked."""
        prompt = variable.prompt
        assert prompt is not None
        text = ""
        if prompt.default is not None:
            compiled = self.compile(prompt.default)
            if not isinstance(compiled, ExpressionError):
                inputs, _ = self._inputs(compiled, value_of)
                try:
                    text = _as_input(prompt, evaluate(compiled, inputs))
                except EvaluationError:
                    text = ""
        if prompt.input == "checkbox" and not text.strip():
            return prompt.unchecked_value
        return text

    def _default(self, variable: Variable, value_of, given: Value | None) -> Value:
        text = self.default_text(variable, value_of)
        if given is None and not text.strip():  # the editor: no form, nothing to show
            return Value(apply(variable.format, variable.provisional), defaulted=True)
        return Value(text, defaulted=True)

    def condition(self, expression: Expression, values: Mapping[str, Value]) -> tuple[bool, str]:
        """Whether an element prints for these values (computed fields included), and
        the error when its condition fails."""
        compiled = self.compile(expression)
        if isinstance(compiled, ExpressionError):
            return False, f"Its condition has an error: {compiled}"
        inputs, _ = self._inputs(compiled, values.get)
        try:
            return truthy(evaluate(compiled, inputs)), ""
        except EvaluationError as error:
            return False, str(error)

    def hidden(self, values: Mapping[str, Value], conditions_only: bool = False) -> dict[str, str]:
        """The elements that do not print with these values, and why: the error of the
        condition, or "" when it is false or the element is marked "do not print"
        (ADR-0042). The children of a hidden group are hidden. With `conditions_only`,
        only conditions count."""
        found: dict[str, str] = {}
        if not self.conditional and (conditions_only or not self.unprinted):
            return found

        def visit(elements: list, inside: bool) -> None:
            for element in elements:
                hidden = inside
                if inside:
                    found[element.id] = ""
                elif element.do_not_print and not conditions_only:
                    found[element.id] = ""
                    hidden = True
                elif element.visible_when is not None:
                    shown, error = self.condition(element.visible_when, values)
                    if not shown:
                        found[element.id] = error
                        hidden = True
                if isinstance(element, GroupElement):
                    visit(element.children, hidden)

        visit(self.document.elements, False)
        return found


def _from_default(variable: Variable, given: Value | None) -> bool:
    """The field's value comes from its prompt's default: nobody typed or remembered one,
    or there is no form (the editor)."""
    if variable.prompt is None or not variable.prompt.has_default:
        return False
    return given is None or given.defaulted


def _as_input(prompt: Prompt, value: Val) -> str:
    """A calculated default as the input holds it: a checkbox's checked or unchecked
    value, a date without its time."""
    if prompt.input == "checkbox" and isinstance(value, bool):
        return prompt.checked_value if value else prompt.unchecked_value
    if prompt.input == "date" and isinstance(value, datetime):
        return value.date().isoformat()
    return to_text(value)


def resolve(document: LabelDocument, values: Mapping[str, Value]) -> dict[str, Value]:
    """The values with every computed field calculated."""
    return Expressions(document).resolve(values)


def hidden(document: LabelDocument, values: Mapping[str, Value]) -> dict[str, str]:
    """The elements that do not print with these resolved values: see Expressions.hidden."""
    return Expressions(document).hidden(values)
