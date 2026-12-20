"""Read-only form values derived from prompted keys (ADR-0041)."""

from nicegui import ui

from freepine.data.dataset import READING, WAITING_KEY
from freepine.document.model import field_inputs, field_parameters


def dependent_fields(document, inputs):
    """Find the prompts behind each lookup, including keys set by earlier lookups."""
    fields = {v.id: v for v in document.variables}
    dependencies = {}

    def prompts(keys):
        found = set()
        for key in field_inputs(keys, fields):
            if key in inputs:
                found.add(key)
            found.update(dependencies.get(key, ()))
        return found

    for source in document.lookup_order():
        keys = [p.field for p in field_parameters(source)]
        if source.lookup.key_field:
            keys.append(source.lookup.key_field)
        used = prompts(keys)
        if used:
            for item in fields.values():
                if item.source == source.id:
                    dependencies[item.id] = used
    lookup_keys = set().union(*dependencies.values())
    for item in fields.values():
        if item.expression and (used := prompts([item.id])):
            dependencies[item.id] = used
    return dependencies, lookup_keys


class LookupFeedback:
    def __init__(self, document, form):
        self.form = form
        self.dependencies, self.keys = dependent_fields(document, form.inputs)
        self.names = {v.id: v.name for v in document.variables}
        self.notes = {}
        for key in self.keys:
            with form.rows[key]:
                self.notes[key] = (
                    ui.label()
                    .classes("text-xs font-medium text-negative")
                    .props("role=status")
                    .mark(f"lookup-note-{key}")
                )
        self.box = ui.column().classes("w-full gap-1 text-sm").props("role=status")
        self.clear()

    def clear(self):
        self.box.clear()
        self.box.set_visibility(False)
        for note in self.notes.values():
            note.text = ""

    def display(self, values, record):
        self.clear()
        with self.box:
            for field, keys in self.dependencies.items():
                if any(self.form.state.check(key).blocks for key in keys):
                    continue
                value = values.get(field)
                if value is None:
                    continue
                if not self.box.visible:
                    self.box.set_visibility(True)
                    ui.label(f"Record {record + 1} · Read-only").classes("ol-note")
                if value.problem in (WAITING_KEY, READING):
                    text = "Reading…"
                elif value.no_match:
                    text = "No match"
                    for key in keys & self.keys:
                        self.notes[key].text = "No match. Review before printing."
                elif value.problem:
                    text = value.problem
                    for key in keys & self.keys:
                        self.notes[key].text = "Lookup failed. Review before printing."
                else:
                    text = value.text or "Empty"
                ui.label(f"{self.names[field]} · {text}").classes("w-full break-words").mark(
                    f"lookup-result-{field}"
                )
