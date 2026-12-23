"""Inline print form setup and operator preview in Data (ADR-0045)."""

from collections.abc import Callable

from nicegui import ui

from freepine.data.dataset import DataSet
from freepine.document.model import INPUTS, LabelDocument, PrintSettings, Prompt, Variable
from freepine.editing.commands import (
    AddVariable,
    EditError,
    History,
    SetPrint,
    SetVariable,
    rename_field,
)
from freepine.expression_input import expression_input
from freepine.form_view import FormView
from freepine.printing.form import FormState, form
from freepine.properties import BoundFields

FREQUENCY = {False: "Once per job", True: "Each label"}
OUTPUT = {"each": "Each label when complete", "together": "All labels together"}
SPECIFIC = {
    "text": {"max_length": "Max length", "pattern": "Pattern"},
    "date": {"min": "Earliest", "max": "Latest"},
    "number": {"min": "Minimum", "max": "Maximum", "decimals": "Decimals"},
    "checkbox": {"on_value": "Checked", "off_value": "Unchecked"},
    "choice": {},
}


def moved_order(document: LabelDocument, field: str, offset: int) -> list[str]:
    """Move within a group or swap adjacent groups. Keep inactive slots."""
    order = list(document.print.form if document.print else [])
    prompts = document.prompted()
    order.extend(v.id for v in prompts if v.id not in order)
    model = form(document)
    peers = model.label_fields if model.level(field) == "label" else model.job_fields
    ids = [item.id for item in peers]
    index = ids.index(field)
    target = index + offset
    if 0 <= target < len(ids):
        if peers[index].group == peers[target].group:
            ids[index], ids[target] = ids[target], ids[index]
        else:
            # At a group boundary move the adjacent groups as units.
            def block(i):
                group = peers[i].group
                return [v.id for v in peers if v.group == group] if group else [ids[i]]

            first, second = block(min(index, target)), block(max(index, target))
            start = ids.index(first[0])
            ids[start : start + len(first) + len(second)] = second + first
        slots = set(ids)
        replacements = iter(ids)
        return [next(replacements) if key in slots else key for key in order]
    return order


class FormEditor(BoundFields):
    def __init__(
        self,
        document: Callable[[], LabelDocument],
        history: Callable[[], History],
        free_name: Callable[[LabelDocument, str], str],
        data: Callable[[], DataSet],
        current: Callable[[], int],
    ) -> None:
        super().__init__(history)
        self.document = document
        self.data = data
        self.current = current
        self.free_name = free_name
        self.selected: str | None = None
        self.shape = None
        self.view: FormView | None = None
        self.opened = False
        self.preview = None
        self.current_doc = None
        self.container = ui.column().classes("w-full ol-inspector").mark("form-editor")

    def refresh(self) -> None:
        doc = self.document()
        if self.current_doc is not doc:
            self.hide_preview()
            self.current_doc = doc
        variables = {v.id: v for v in doc.prompted()}
        fields = [variables[item.id] for item in form(doc).fields]
        if not fields:
            self.hide_preview()
        if self.selected not in {v.id for v in fields}:
            self.selected = fields[0].id if fields else None
        shape = (
            self.selected,
            tuple(
                (v.id, v.prompt.per_label, v.prompt.input, len(v.prompt.choices)) for v in fields
            ),
            self._keys(variables[self.selected]) if self.selected else None,
        )
        if shape != self.shape:
            self.shape = shape
            self._clear_fields()
            self.container.clear()
            with self.container:
                self._build(fields)
        self._sync()
        if self.opened:
            self._render_preview()

    def build_preview(self) -> None:
        with ui.column().classes("ol-inspector ol-preview-pane").mark("form-preview") as pane:
            self.preview = pane
            pane.set_visibility(False)
            with ui.row().classes("items-center w-full gap-1"):
                ui.label("Operator preview").classes("ol-heading")
                ui.space()
                ui.button("Reset", on_click=self._reset).props("flat dense no-caps size=sm").mark(
                    "reset-preview"
                )
                ui.button(icon="close", on_click=self._close).props(
                    'flat dense round size=sm aria-label="Close form preview"'
                ).mark("close-preview")
            ui.label("Try the inputs here. Answers are temporary.").classes("ol-note")
            self.body = ui.column().classes("ol-preview-body w-full no-wrap")

    def _close(self) -> None:
        self.hide_preview()
        self.container.client.run_javascript(f"getHtmlElement({self.toggle.id})?.focus()")

    def hide_preview(self) -> None:
        if self.opened:
            self.opened = False
            self.preview.set_visibility(False)
            self.toggle.props["aria-expanded"] = "false"
            self.body.clear()
            self.view = None

    def _toggle(self) -> None:
        if self.opened:
            self.hide_preview()
        else:
            self.opened = True
            self.preview.set_visibility(True)
            self._render_preview()
            self.view.inputs[self.selected].run_method("focus")

    def _reset(self) -> None:
        self.view = None
        self._render_preview()

    def _choose(self, key: str) -> None:
        if key != self.selected:
            self.selected = key
            self.refresh()
            self.container.client.run_javascript(
                f"getHtmlElement({self.name.id})?.scrollIntoView({{block:'nearest'}})"
            )

    def _render_preview(self) -> None:
        self.toggle.props["aria-expanded"] = "true"
        model = form(self.document())
        if not self.view or self.view.state.form != model:
            state = FormState.start(model)
            if self.view:
                old = self.view.state
                for item in model.fields:
                    if (
                        item.id in old.typed
                        and old.form.field(item.id).prompt.input == item.prompt.input
                    ):
                        state.set(item.id, old.value(item.id))
            self.body.clear()
            with self.body:
                self.view = FormView(state, "preview", self._choose)
                self.view.section("job", FREQUENCY[False])
                self.view.section("label", FREQUENCY[True])
            _, keys = self.document().dependent_fields(set(self.view.inputs))
            for key, widget in self.view.inputs.items():
                if key in keys and isinstance(widget, ui.input):
                    widget.on("blur", self.update_defaults)
                    widget.on("keydown.enter", self.update_defaults)
                else:
                    widget.on_value_change(self.update_defaults)
        self.update_defaults()
        self.view.highlight(self.selected)

    def update_defaults(self):
        if not self.opened or not self.view or self.view.showing:
            return
        state = self.view.state
        if not any(item.prompt.default for item in state.form.fields):
            return
        data = self.data()
        values = data.lookups({**data.values(self.current()), **state.values()})
        self.view.show(state.update_defaults(values))

    def select(self, field: str) -> None:
        self.selected = field
        self.refresh()
        self.name.run_method("focus")
        if self.opened:
            row = self.view.rows[field]
            self.container.client.run_javascript(
                f"getHtmlElement({row.id})?.scrollIntoView({{block:'nearest'}})"
            )

    def _add(self) -> None:
        v = Variable(name=self.free_name(self.document(), "Input"), prompt=Prompt(input="text"))
        self.selected = v.id
        self.history().execute(AddVariable(v, "Add prompted field"))
        self.select(v.id)

    def _settings(self) -> PrintSettings:
        return self.document().print or PrintSettings()

    def _print(self, **changes):
        return SetPrint.build(self.document(), self._settings().model_copy(update=changes))

    def _move(self, offset: int) -> None:
        order = moved_order(self.document(), self.selected, offset)
        self.history().execute(self._print(form=order))
        self.select(self.selected)

    def _build(self, fields: list[Variable]) -> None:
        with ui.row().classes("items-center w-full"):
            ui.label("Prompted fields").classes("ol-heading")
            ui.space()
            if fields:
                self.toggle = (
                    ui.button("Preview", on_click=self._toggle)
                    .props("flat dense no-caps size=sm aria-expanded=false")
                    .mark("show-form-preview")
                )
            ui.button("Input", icon="add", on_click=self._add).props(
                "flat dense no-caps size=sm"
            ).mark("add-prompt")
        if not fields:
            ui.label(
                "Add an input to ask for a value at print time. Use its field in text or a barcode."
            ).classes("ol-note")
            return
        ordered = sorted(fields, key=lambda v: v.prompt.per_label)
        number = 0
        for each, title in FREQUENCY.items():
            peers = [v for v in ordered if v.prompt.per_label == each]
            if peers:
                ui.label(title).classes("ol-note ol-section")
            for index, v in enumerate(peers):
                number += 1
                self._row(v.id, number)
                if self.selected == v.id:
                    with ui.column().classes("ol-form-card"):
                        self._edit(v, index, len(peers))
        self._field(
            ui.checkbox("Print on final Enter").props("dense").mark("form-enter"),
            lambda: self._settings().print_when_complete,
            lambda value: self._print(print_when_complete=value),
        )
        ui.label("Applies when all inputs are valid. Warnings still need approval.").classes(
            "ol-note"
        )
        if any(v.prompt.per_label for v in fields):
            self._field(
                ui.select(OUTPUT).props('prefix="Print" aria-label="Print"').mark("form-output"),
                lambda: self._settings().per_label_output or "each",
                lambda value: self._print(per_label_output=None if value == "each" else value),
            ).tooltip("Together: one print job, after a review of all labels.")

    def _variable(self, field: str) -> Variable:
        return next(v for v in self.document().variables if v.id == field)

    def _row(self, field: str, number: int) -> None:
        selected = self.selected == field
        marker = "prompt"
        button = (
            ui.button(on_click=lambda: self.select(field))
            .props(f"flat dense no-caps align=left aria-pressed={str(selected).lower()}")
            .classes("ol-form-row")
            .mark(f"{marker}-{number}")
        )
        with button, ui.column().classes("w-full gap-0 text-left"):
            caption = ui.label().mark(f"{marker}-{number}-caption")

        def sync():
            v = self._variable(field)
            p = v.prompt
            title = p.caption or v.name
            caption.set_text(f"{number} · {title}" + (" *" if p.required else ""))

        self._watchers.append(sync)

    def _keys(self, v: Variable) -> dict[str, str] | None:
        """The fields that can be the key of a remembered value (ADR-0049). The model
        refuses those that depend on the input or change within a job."""
        if not v.prompt.remember:
            return None
        fields = self.document().variables
        return {"": "All labels"} | {
            f.id: f.name for f in fields if f.id != v.id and not f.counter and not f.clock
        }

    def _prompt(self) -> Prompt:
        return self._variable(self.selected).prompt

    def _change(self, key, value):
        data = self._prompt().model_dump()
        if key == "input":
            for option in SPECIFIC[data["input"]]:
                if option not in SPECIFIC[value]:
                    data.pop(option)
            if data["input"] != value:
                data["choices"] = [{"value": "Option 1"}] if value == "choice" else []
                if {value, data["input"]} == {"number", "date"}:
                    data["min"] = data["max"] = None
        data[key] = value
        if not data["remember"]:
            data["remember_by"] = None
        return SetVariable.build(self.document(), self.selected, "Edit prompt", prompt=data)

    def _edit(self, v: Variable, index: int, count: int) -> None:
        with ui.row().classes("w-full gap-1 no-wrap"):
            for offset, title, disabled in [
                (-1, "Earlier", index == 0),
                (1, "Later", index == count - 1),
            ]:
                icon = "arrow_upward" if offset < 0 else "arrow_downward"
                ui.button(title, icon=icon, on_click=lambda d=offset: self._move(d)).props(
                    "flat dense no-caps size=sm"
                ).set_enabled(not disabled)
        self.name = self._input("Field", "name")
        self._field(
            self.name,
            lambda: self._variable(v.id).name,
            lambda name: rename_field(self.document(), v.id, name),
        )
        self._text("caption", "Caption")
        self._text("help", "Help")
        self.group = self._text("group", "Group")
        self._field(
            ui.select({k: k.title() for k in INPUTS})
            .props("prefix=Input aria-label=Input")
            .mark("prompt-input"),
            lambda: self._prompt().input,
            lambda kind: self._change("input", kind),
        )
        self._field(
            ui.select(FREQUENCY).props("prefix=Ask aria-label=Frequency").mark("prompt-frequency"),
            lambda: self._prompt().per_label,
            lambda each: self._change("per_label", each),
        )
        for key, title in SPECIFIC[v.prompt.input].items():
            self._text(key, title, True)
        if v.prompt.input == "choice":
            self._choices(len(v.prompt.choices))
        expression_input(
            self,
            self.document,
            lambda: self._prompt().default,
            lambda value: self._change("default", value),
            "prompt-default",
            "Default",
            "'Hello' or 1 + 2",
        ).tooltip("Enter an expression, for example 'Hello', 1 + 2 or a field name.")
        for key, label in [("required", "Required"), ("remember", "Remember last entry")]:
            self._field(
                ui.checkbox(label).props("dense").mark(f"prompt-{key}"),
                lambda k=key: getattr(self._prompt(), k),
                lambda value, k=key: self._change(k, value),
            )
        keys = self._keys(v)
        if keys is not None:
            self._field(
                ui.select(keys)
                .props('prefix="For each" aria-label="Remember for each"')
                .mark("prompt-remember_by"),
                lambda: self._prompt().remember_by or "",
                lambda field: self._change("remember_by", field or None),
            ).tooltip("Keep one value for each value of a field, for example a bottle number.")

    def _input(self, title: str, key: str) -> ui.input:
        return ui.input().props(f'prefix="{title}" aria-label="{title}"').mark(f"prompt-{key}")

    def _text(self, key, title, optional=False):
        return self._field(
            self._input(title, key),
            lambda: "" if (value := getattr(self._prompt(), key)) is None else str(value),
            lambda text: self._change(key, None if optional and text == "" else text),
        )

    def _choices(self, count: int) -> None:
        def update(index, key=None, text=None):
            choices = [c.model_dump() for c in self._prompt().choices]
            if key:
                choices[index][key] = text
            elif index == len(choices):
                used = {c["value"] for c in choices}
                choices.append(
                    {
                        "value": next(
                            f"Option {i}" for i in range(1, count + 2) if f"Option {i}" not in used
                        )
                    }
                )
            else:
                choices.pop(index)
            return self._change("choices", choices)

        for i in range(count):
            with ui.row().classes("w-full gap-1 items-center no-wrap"):
                for key, label in [("value", "Value"), ("caption", "Caption")]:
                    widget = (
                        ui.input(placeholder=label)
                        .classes("flex-1 min-w-0")
                        .mark(f"choice-{i}-{key}")
                    )
                    widget.props["aria-label"] = f"Choice {i + 1} {key}"
                    self._field(
                        widget,
                        lambda n=i, k=key: getattr(self._prompt().choices[n], k),
                        lambda text, n=i, k=key: update(n, k, text),
                    )
                ui.button(
                    icon="remove", on_click=lambda n=i: self.history().execute(update(n))
                ).props(f'flat dense round size=sm aria-label="Remove choice {i + 1}"').set_enabled(
                    count > 1
                )
        ui.button(
            "Choice", icon="add", on_click=lambda: self.history().execute(update(count))
        ).props("flat dense no-caps size=sm")

    def _commit(self, widget, make, value, old=None):
        # A rejected selection (e.g. per-label quantity) must show the saved setting.
        if isinstance(widget, ui.select) and not self._syncing:
            try:
                command = make(value)
            except EditError as error:
                self._sync()
                ui.notify(str(error), type="negative")
                return
            super()._commit(widget, lambda _: command, value, old)
            return
        editing_group = not self._syncing and widget is getattr(self, "group", None)
        super()._commit(widget, make, value, old)
        if editing_group and widget is not self.group:
            # Joining or leaving a group can move the card while typing.
            self.group.run_method("focus")
