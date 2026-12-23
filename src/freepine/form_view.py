"""Shared input controls for a print form (ADR-0041)."""

from collections.abc import Callable

from nicegui import ui

from freepine.printing.form import FormField, FormState, Level


class FormView:
    """Render one or both sections. The caller owns the state and any print actions."""

    def __init__(self, state: FormState, prefix: str, select: Callable[[str], None] | None = None):
        self.state = state
        self.prefix = prefix
        self.select = select
        self.rows = {}
        self.inputs = {}
        self.messages = {}
        self.notes = {}
        self.showing = False  # show() sets a widget: not the operator's input

    def show(self, keys) -> None:
        """Show values that changed without the operator, such as defaults calculated
        again after a lookup (#346), and mark the remembered ones (ADR-0049)."""
        for key in self.notes:
            self._note(key)
        self.showing = True
        try:
            for key in keys:
                widget = self.inputs.get(key)
                if widget is None:
                    continue
                prompt = self.state.form.field(key).prompt
                value = self.state.value(key)
                if prompt.input == "checkbox":
                    widget.value = value == prompt.checked_value
                elif prompt.input == "choice":
                    options = {c.value for c in prompt.choices}
                    widget.value = value if value in options else None
                else:
                    widget.value = value
                error = self.state.check(key).message if value else ""
                self.messages[key].text = error
                widget.props["aria-invalid"] = str(bool(error)).lower()
        finally:
            self.showing = False

    def _note(self, key: str) -> None:
        note = self.state.remembered_note(key)
        self.notes[key].set_text(note)
        self.notes[key].set_visibility(bool(note))

    def section(self, level: Level, title: str) -> None:
        fields = self.state.fields(level)
        if not fields:
            return
        ui.label(title).classes("ol-heading ol-section")
        group = ""
        for field in fields:
            if field.group and field.group != group:
                ui.label(field.group).classes("ol-note text-weight-medium")
            group = field.group
            self._row(field)

    def highlight(self, selected: str | None) -> None:
        for key, row in self.rows.items():
            row.classes(
                add="ol-current" if key == selected else None,
                remove="ol-current" if key != selected else None,
            )

    def _row(self, field: FormField) -> None:
        number = len(self.rows) + 1
        marker = f"{self.prefix}-{number}"
        key = field.id
        p = field.prompt
        value = self.state.value(key)
        with ui.column().classes("ol-input-row").mark(marker) as row:
            self.rows[key] = row
            if self.select:
                row.on("click", lambda: self.select(key))
                row.on("focusin", lambda: self.select(key))
            ui.label(f"{number} · {field.caption}" + (" *" if p.required else "")).mark(
                marker + "-caption"
            )
            if p.input == "choice":
                options = {c.value: c.caption or c.value for c in p.choices}
                widget = ui.select(
                    options, value=value if value in options else None, clearable=True
                )
            elif p.input == "checkbox":
                widget = ui.checkbox(value=value == p.checked_value)
            else:
                widget = ui.input(
                    value=value, placeholder="YYYY-MM-DD" if p.input == "date" else None
                )
                if p.input == "number":
                    widget.props("inputmode=decimal")
            widget.props("dense outlined").classes("w-full").mark(marker + "-input")
            widget.props["aria-label"] = field.caption
            widget.props["aria-required"] = str(p.required).lower()
            self.inputs[key] = widget
            if field.help:
                ui.label(field.help).classes("ol-note")
            if p.remember:
                self.notes[key] = (
                    ui.label().props("role=status").classes("ol-note").mark(marker + "-remembered")
                )
                self._note(key)
            message = (
                ui.label()
                .props("role=status")
                .classes("text-negative text-xs")
                .mark(marker + "-error")
            )
            self.messages[key] = message

            def validate():
                error = self.state.check(key).message
                message.set_text(error)
                widget.props["aria-invalid"] = str(bool(error)).lower()

            def change(event):
                if self.showing:
                    return
                text = event.value or ""
                if p.input == "checkbox":
                    text = p.checked_value if event.value else p.unchecked_value
                self.state.set(key, text)
                if key in self.notes:
                    self._note(key)
                validate()

            widget.on_value_change(change)
            widget.on("blur", validate)
            if value or key in self.state.typed:
                validate()
