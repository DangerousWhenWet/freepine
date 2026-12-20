"""Inline print form setup and operator preview in Data (ADR-0045)."""

from collections.abc import Callable

from nicegui import ui

from open_label.document.model import INPUTS, LabelDocument, PrintSettings, Prompt, Variable
from open_label.editing.commands import AddVariable, EditError, History, SetPrint, SetVariable
from open_label.properties import BoundFields

FREQUENCY = {False: "Once per job", True: "Each label"}
SPECIFIC = {
    "text": {"max_length": "Max length", "pattern": "Pattern"},
    "date": {"min": "Earliest", "max": "Latest"},
    "number": {"min": "Minimum", "max": "Maximum", "decimals": "Decimals"},
    "checkbox": {"on_value": "Checked", "off_value": "Unchecked"},
    "choice": {},
}


def moved_order(document: LabelDocument, field: str, offset: int) -> list[str]:
    """Swap adjacent prompts of one frequency. Preserve slots for inactive fields."""
    order = list(document.print.form if document.print else [])
    prompts = document.prompted()
    order.extend(v.id for v in prompts if v.id not in order)
    current = next(v for v in prompts if v.id == field)
    peers = [v.id for v in prompts if v.prompt.per_label == current.prompt.per_label]
    target = peers.index(field) + offset
    if 0 <= target < len(peers):
        a, b = order.index(field), order.index(peers[target])
        order[a], order[b] = order[b], order[a]
    return order


class FormEditor(BoundFields):
    def __init__(
        self,
        document: Callable[[], LabelDocument],
        history: Callable[[], History],
        free_name: Callable[[LabelDocument, str], str],
    ) -> None:
        super().__init__(history)
        self.document = document
        self.free_name = free_name
        self.selected: str | None = None
        self.shape = None
        self.container = ui.column().classes("w-full ol-inspector").mark("form-editor")

    def refresh(self) -> None:
        doc = self.document()
        fields = doc.prompted()
        if self.selected not in {v.id for v in fields}:
            self.selected = fields[0].id if fields else None
        shape = (
            self.selected,
            tuple(
                (v.id, v.prompt.per_label, v.prompt.input, len(v.prompt.choices)) for v in fields
            ),
        )
        if shape != self.shape:
            self.shape = shape
            self._clear_fields()
            self.container.clear()
            with self.container:
                self._build(fields)
        self._sync()

    def select(self, field: str) -> None:
        self.selected = field
        self.refresh()
        self.name.run_method("focus")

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
                ui.button("Preview").on(
                    "click",
                    js_handler="""() => {
                    const title = document.querySelector('.ol-form-preview')
                    title.focus()
                    title.scrollIntoView({block:'start'})
                }""",
                ).props("flat dense no-caps size=sm").mark("show-form-preview")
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
                self._row(v.id, number, False)
                if self.selected == v.id:
                    with ui.column().classes("ol-form-card"):
                        self._edit(v, index, len(peers))
        (
            ui.label("Operator preview")
            .classes("ol-heading ol-section ol-form-preview")
            .props("tabindex=-1")
        )
        for n, v in enumerate(ordered, 1):
            if n == 1 or v.prompt.per_label != ordered[n - 2].prompt.per_label:
                ui.label(FREQUENCY[v.prompt.per_label]).classes("ol-note")
            self._row(v.id, n, True)
        self._field(
            ui.checkbox("Print on final Enter").props("dense").mark("form-enter"),
            lambda: self._settings().print_when_complete,
            lambda value: self._print(print_when_complete=value),
        )
        ui.label("Applies when all inputs are valid. Warnings still need approval.").classes(
            "ol-note"
        )

    def _variable(self, field: str) -> Variable:
        return next(v for v in self.document().variables if v.id == field)

    def _row(self, field: str, number: int, preview: bool) -> None:
        selected = self.selected == field
        marker = "preview" if preview else "prompt"
        button = (
            ui.button(on_click=lambda: self.select(field))
            .props(f"flat dense no-caps align=left aria-pressed={str(selected).lower()}")
            .classes("ol-form-row")
            .mark(f"{marker}-{number}")
        )
        with button, ui.column().classes("w-full gap-0 text-left"):
            caption = ui.label().mark(f"{marker}-{number}-caption")
            if preview:
                sample = ui.label().classes("ol-form-sample")
                help_line = ui.label().classes("ol-note")

        def sync():
            v = self._variable(field)
            p = v.prompt
            title = p.caption or v.name
            caption.set_text(f"{number} · {title}" + (" *" if p.required else ""))
            if preview:
                value = p.default.text if p.default else ""
                if p.input == "choice":
                    value = next(
                        (c.caption or c.value for c in p.choices if c.value == value), value
                    )
                hint = {
                    "text": "Text",
                    "number": "Number",
                    "date": "YYYY-MM-DD",
                    "choice": "Choose…",
                    "checkbox": p.unchecked_value,
                }[p.input]
                suffix = " ▾" if p.input == "choice" else ""
                if p.input == "checkbox":
                    suffix = " ☑" if (value or hint) == p.checked_value else " ☐"
                sample.set_text((value or hint) + suffix)
                help_line.set_text(
                    " · ".join(filter(None, [p.group, p.help, "Remembered" if p.remember else ""]))
                )

        self._watchers.append(sync)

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
            lambda name: SetVariable.build(self.document(), v.id, "Rename field", name=name),
        )
        self._text("caption", "Caption")
        self._text("help", "Help")
        self._text("group", "Group")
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
        default = self._input("Default", "default")
        self._field(
            default,
            lambda: p.text if (p := self._prompt().default) else "",
            lambda text: self._change("default", {"text": text} if text else None),
        )
        for key, label in [("required", "Required"), ("remember", "Remember last entry")]:
            self._field(
                ui.checkbox(label).props("dense").mark(f"prompt-{key}"),
                lambda k=key: getattr(self._prompt(), k),
                lambda value, k=key: self._change(k, value),
            )

    def _input(self, title: str, key: str) -> ui.input:
        return ui.input().props(f'prefix="{title}" aria-label="{title}"').mark(f"prompt-{key}")

    def _text(self, key, title, optional=False):
        self._field(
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
        super()._commit(widget, make, value, old)
