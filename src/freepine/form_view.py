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
        self.updating = False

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

    def update_defaults(self, data, record, *, label_only=False):
        if self.updating or not any(f.prompt.default for f in self.state.form.fields):
            return
        self.updating = True
        try:
            self.state.update_defaults(data, record, label_only=label_only)
            for key, widget in self.inputs.items():
                if key in self.state.typed or key in self.state.remembered:
                    continue
                prompt = self.state.form.field(key).prompt
                value = self.state.value(key)
                if prompt.input == "checkbox":
                    widget.value = value == prompt.checked_value
                elif prompt.input == "choice":
                    widget.value = value if value in widget.options else None
                else:
                    widget.value = value
                error = (
                    self.state.check(key).message
                    if value or key in self.state.default_errors
                    else ""
                )
                self.messages[key].text = error
                widget.props["aria-invalid"] = str(bool(error)).lower()
        finally:
            self.updating = False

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
                if self.updating:
                    return
                text = event.value or ""
                if p.input == "checkbox":
                    text = p.checked_value if event.value else p.unchecked_value
                self.state.set(key, text)
                validate()

            widget.on_value_change(change)
            widget.on("blur", validate)
            if value or key in self.state.typed:
                validate()
