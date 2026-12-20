"""Resolve print form defaults in dependency order (ADR-0040 and ADR-0041)."""

from collections.abc import Callable, Mapping

from freepine.data.computed import Expressions, input_value
from freepine.data.value import Value
from freepine.document.model import LabelDocument
from freepine.expressions import EvaluationError, ExpressionError, evaluate, to_text


def resolve_defaults(
    document: LabelDocument,
    values: dict[str, Value],
    lookups: Callable[[Mapping[str, Value]], dict[str, Value]],
    overrides: Mapping[str, str] | None = None,
) -> dict[str, Value]:
    """Apply defaults to a fresh record. In the editor an empty default leaves the
    provisional value. In a form explicit values, including empty strings, win."""
    editor = overrides is None
    overrides = overrides or {}
    fields = document.prompted()
    expressions = Expressions(document)
    prompts = {v.id for v in fields}
    derived, _ = document.dependent_fields(prompts)
    pending = {}
    for field in fields:
        key, prompt = field.id, field.prompt
        if key in overrides:
            values[key] = Value(overrides[key])
            continue
        if not editor:
            values[key] = Value(prompt.unchecked_value if prompt.input == "checkbox" else "")
        if prompt.default is None:
            continue
        compiled = expressions.compile(prompt.default)
        if isinstance(compiled, ExpressionError):
            values[key] = Value("", problem=str(compiled), failed=True)
            continue
        refs = {name: expressions.ids[name] for name in compiled.names}
        needs = set(refs.values()) & prompts
        for ref in refs.values():
            needs.update(derived.get(ref, ()))
        pending[key] = compiled, refs, needs

    while pending:
        ready = [key for key, (_, _, needs) in pending.items() if needs.isdisjoint(pending)]
        if not ready:
            for key in pending:
                values[key] = Value("", problem="The defaults depend on each other.", failed=True)
            break
        # Re-read derived inputs only after the prompts they depend on are ready.
        resolved = None
        for key in ready:
            compiled, refs, _ = pending.pop(key)
            if refs and resolved is None:
                resolved = lookups(values)
            try:
                args = {name: input_value(resolved.get(ref)) for name, ref in refs.items()}
                text = to_text(evaluate(compiled, args))
            except EvaluationError as error:
                values[key] = Value("", problem=str(error), failed=True)
            else:
                if text:
                    values[key] = Value(text)
    return values
