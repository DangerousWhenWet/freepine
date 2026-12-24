"""The Data panel: the label's data sources (ADR-0027)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from nicegui import run, ui

from freepine import theme
from freepine.data import excel_source, paths, sql_source
from freepine.data.csv_source import SourceUnavailable
from freepine.dialogs import Frame
from freepine.document.model import (
    DATE_PATTERNS,
    Counter,
    DateFormat,
    ElementBase,
    Expression,
    LabelDocument,
    Lookup,
    NumberFormat,
    Source,
    SqlSource,
    TextFormat,
    Variable,
    XlsxSource,
    field_parameters,
)
from freepine.editing.commands import (
    AddSource,
    AddVariable,
    Command,
    EditError,
    MakeDriving,
    RemoveVariables,
    SetSource,
    SetVariable,
    checked,
    element_label,
    expression_uses,
    rename_field,
    set_lookup,
    variable_uses,
)
from freepine.expression_input import expression_input
from freepine.form_editor import FormEditor
from freepine.printing.state import StateError
from freepine.properties import BoundFields
from freepine.session import DocumentSession


def names_text(names: list[str]) -> str:
    quoted = [f'"{n}"' for n in names]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


FORMAT_CHOICES = {
    "none": "As it is",
    "upper": "UPPER CASE",
    "lower": "lower case",
    "number": "Number",
    "date": "Date",
}
CLOCK_NAMES = {"date": "Print date", "time": "Print time"}
THOUSANDS_CHOICES = {"": "None", ",": "1,234", ".": "1.234", " ": "1 234"}
DATE_CHOICES = {
    "yyyy-mm-dd": "2026-12-18",
    "dd.mm.yyyy": "18.12.2026",
    "mm/dd/yyyy": "12/18/2026",
    "dd/mm/yyyy": "18/12/2026",
    "dd mmm yyyy": "18 Dec 2026",
    "custom": "Custom",
}


def source_place(source: Source) -> str:
    if isinstance(source, SqlSource):
        return sql_source.place(source)
    return f"{source.path} · {source.sheet}" if isinstance(source, XlsxSource) else source.path


def _is_custom(value_format: Any) -> bool:
    return isinstance(value_format, DateFormat) and value_format.pattern not in DATE_PATTERNS


def is_excel(file: Path) -> bool:
    return file.suffix.lower() in (*excel_source.SUFFIXES, ".xls", ".ods")


def free_name(document: LabelDocument, wanted: str) -> str:
    """`wanted`, or `wanted 2`, `wanted 3` ... when a field has that name."""
    names = {v.name for v in document.variables}
    candidates = [wanted] + [f"{wanted} {i}" for i in range(2, len(names) + 2)]
    return next(n for n in candidates if n not in names)


element_name = element_label


def uses_text(elements: list[ElementBase]) -> str:
    names = [element_name(e) for e in elements]
    if len(names) > 3:
        return f"{len(names)} elements"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


class DataPanel(BoundFields):
    """Sources and fields (ADR-0027). Call `build()` inside the panel, and `refresh()`
    after every history change."""

    def __init__(
        self,
        session: Callable[[], DocumentSession],
        pick_data: Callable[[], Awaitable[Path | None]],
        source_read: Callable[[], None],
        review: Callable[[str], None] = lambda source_id: None,
        edit_sql: Callable[[str | None], None] = lambda source_id: None,
        current: Callable[[], int] = lambda: 0,
    ) -> None:
        super().__init__(lambda: session().history)
        self.session = session
        self.current = current
        self.pick_data = pick_data
        self.source_read = source_read
        self.review = review  # ask whether a query that has not run may run (ADR-0028)
        self.edit_sql = edit_sql  # open the SQL editor for a source, or for a new one
        self.container: ui.column | None = None
        self._shape: tuple | None = None

    def build(self) -> None:
        switch = (
            ui.toggle({"data": "Sources & fields", "form": "Print form"}, value="data")
            .props("dense no-caps spread unelevated")
            .classes("w-full")
            .mark("data-view")
        )
        self.switch = switch
        self.form_editor = FormEditor(
            self.document, self.history, free_name, lambda: self.session().data, self.current
        )
        self.form_editor.container.bind_visibility_from(switch, "value", value="form")
        self.container = ui.column().classes("w-full ol-inspector").mark("data-panel")
        self.container.bind_visibility_from(switch, "value", value="data")
        self.refresh()

    def edit_prompt(self, field: str) -> None:
        self.switch.value = "form"
        self.form_editor.select(field)

    def shape(self) -> tuple:
        """What the panel shows, apart from field values: those are synced in place, so
        typing a name does not rebuild the panel."""
        session = self.session()
        document = session.document
        states = session.data.sources
        sources = tuple(
            (
                s.id,
                s.name,
                source_place(s),
                session.data.record_count(s.id),
                states[s.id].problem if s.id in states else None,
                states[s.id].warnings if s.id in states else (),
                s.lookup.model_dump() if s.lookup is not None else None,
                session.data.columns(s.id),
            )
            # the driving source first (ADR-0037)
            for s in sorted(document.sources, key=lambda s: s.lookup is not None)
        )
        fields = tuple(
            (
                v.id,
                v.prompt is not None,
                v.source,
                v.column,
                v.counter is not None,
                v.format.kind if v.format else None,
                _is_custom(v.format),
                self._automatic_date(v),
                v.clock,
                v.expression is not None,
                tuple(e.id for e in variable_uses(document, {v.id})),
            )
            for v in document.variables
        )
        return sources, fields

    def refresh(self) -> None:
        if self.container is None:
            return
        self.form_editor.refresh()
        shape = self.shape()
        if shape != self._shape:
            self._shape = shape
            self._clear_fields()
            self.container.clear()
            with self.container:
                self._sources()
                ui.separator()
                self._variables()
        self._sync()

    def _sources(self) -> None:
        sources, _ = self._shape
        with ui.row().classes("w-full items-center"):
            ui.label("Sources").classes("ol-heading")
            ui.space()
            link = ui.button("Link file", icon="add_link", on_click=self.link)
            link.props("flat dense no-caps size=sm").tooltip("CSV or Excel").mark("link-file")
            ui.button("SQL", icon="add", on_click=lambda: self.edit_sql(None)).props(
                "flat dense no-caps size=sm"
            ).mark("add-sql")
        if not sources:
            ui.label(
                "No data source. Link a CSV or Excel file to print one label for each row."
            ).classes("text-xs text-grey-7")
        for index, (source_id, name, path, count, problem, warnings, lookup, _) in enumerate(
            sources
        ):
            with (
                ui.card().props("flat bordered").classes("w-full p-2 gap-0").mark(f"source-{index}")
            ):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.label(name).classes("text-sm font-medium flex-1 min-w-0 truncate")
                    if lookup is not None:
                        drive = (
                            ui.button(
                                icon="vertical_align_top",
                                on_click=lambda i=source_id: self._make_driving(i),
                            )
                            .props("flat dense round size=sm")
                            .tooltip("Make driving source: one record for each row")
                            .mark(f"source-{index}-make-driving")
                        )
                        drive.props["aria-label"] = f"Make {name} the driving source"
                    if self._is_sql(source_id):
                        edit = (
                            ui.button(icon="edit", on_click=lambda i=source_id: self.edit_sql(i))
                            .props("flat dense round size=sm")
                            .tooltip("Change the query")
                            .mark(f"source-{index}-edit")
                        )
                        edit.props["aria-label"] = f"Edit query for {name}"
                    if self._excel(source_id):
                        choose = (
                            ui.button(
                                icon="edit", on_click=lambda i=source_id: self.change_sheet(i)
                            )
                            .props("flat dense round size=sm")
                            .tooltip("Choose another sheet")
                            .mark(f"source-{index}-sheet")
                        )
                        choose.props["aria-label"] = f"Choose the sheet of {name}"
                    refresh = (
                        ui.button(icon="refresh", on_click=lambda i=source_id: self.read_again(i))
                        .props("flat dense round size=sm")
                        .tooltip("Read the file again")
                        .mark(f"source-{index}-refresh")
                    )
                    refresh.props["aria-label"] = f"Refresh source {name}"
                    remove = (
                        ui.button(icon="delete", on_click=lambda i=source_id: self.remove(i))
                        .props("flat dense round size=sm")
                        .tooltip("Remove the source")
                        .mark(f"source-{index}-remove")
                    )
                    remove.props["aria-label"] = f"Remove source {name}"
                ui.label(path).classes("text-xs text-grey-7 break-all")
                if problem:
                    ui.label(problem).classes("text-xs text-red-9").mark(f"source-{index}-problem")
                elif lookup is None:
                    records = f"{count} record{'' if count == 1 else 's'}"
                    if len(sources) > 1:  # beside lookup sources: say which one counts
                        records = f"Drives the records · {records}"
                    ui.label(records).classes("text-xs").mark(f"source-{index}-records")
                if lookup is not None:
                    self._lookup_fields(index, source_id)
                for warning in warnings:
                    ui.label(warning).classes("text-xs text-orange-10").mark(
                        f"source-{index}-warning"
                    )

    def _lookup_fields(self, index: int, source_id: str) -> None:
        """The key of a lookup source: "Looks up column = field" (ADR-0037)."""
        document = self.document()
        source = next(s for s in document.sources if s.id == source_id)
        columns = list(self.session().data.columns(source_id))
        candidates = {v.id: v.name for v in document.variables if v.source != source_id}
        note = ui.label().classes("text-xs").mark(f"source-{index}-lookup")

        def lookup() -> Lookup:
            found = next(s for s in self.document().sources if s.id == source_id)
            return found.lookup or Lookup()

        def describe() -> None:
            current = lookup()
            names = {v.id: v.name for v in self.document().variables}
            found = next((s for s in self.document().sources if s.id == source_id), None)
            taken = field_parameters(found) if found is not None else []
            parts = []
            if taken:  # the query runs for each record (ADR-0037)
                given = ", ".join(f":{p.name} = {names.get(p.field, '?')}" for p in taken)
                parts.append(f"Runs for each record with {given}")
            if current.complete:
                parts.append(f"Looks up {current.key_column} = {names[current.key_field]}")
            if parts:
                note.text = "; ".join(parts)
                note.classes(remove="text-red-9")
            else:
                note.text = "Choose the key column and the key field."
                note.classes(add="text-red-9")

        def make(setting: str):
            def command(value: Any) -> Command:
                changed = lookup().model_copy(update={setting: value})
                return set_lookup(self.document(), source_id, changed)

            return command

        describe()
        self._watchers.append(describe)
        with ui.row().classes("w-full no-wrap gap-2"):
            chosen = source.lookup.key_column if source.lookup else None
            if chosen is not None and chosen not in columns:  # the file changed or is missing
                columns.append(chosen)
            column = ui.select(columns, label="Key column").props("dense")
            column.classes("flex-1 min-w-0").mark(f"source-{index}-key-column")
            self._field(column, lambda: lookup().key_column, make("key_column"))
            field_select = ui.select(candidates, label="Key field").props("dense")
            field_select.classes("flex-1 min-w-0").mark(f"source-{index}-key-field")
            self._field(field_select, lambda: lookup().key_field, make("key_field"))
        case = ui.checkbox("Ignore case").props("dense").classes("text-xs")
        self._field(
            case.mark(f"source-{index}-ignore-case"),
            lambda: lookup().ignore_case,
            make("ignore_case"),
        )

    def _is_sql(self, source_id: str) -> bool:
        return any(s.id == source_id and isinstance(s, SqlSource) for s in self.document().sources)

    def _excel(self, source_id: str) -> XlsxSource | None:
        found = next((s for s in self.document().sources if s.id == source_id), None)
        return found if isinstance(found, XlsxSource) else None

    def _variables(self) -> None:
        """All fields: column fields and counters (ADR-0026, ADR-0027)."""
        session = self.session()
        document = session.document
        with ui.row().classes("w-full items-center"):
            ui.label("Fields").classes("ol-heading")
            ui.space()
            columns = [(s, c) for s in document.sources for c in session.data.columns(s.id)]
            button = ui.button("Field", icon="add").props("flat dense no-caps size=sm")
            with button.mark("add-field"), ui.menu().mark("add-field-menu"):
                for clock, text in CLOCK_NAMES.items():
                    ui.menu_item(text, on_click=lambda c=clock: self.add_clock(c)).mark(
                        f"add-field-{clock}"
                    )
                ui.menu_item("Computed field", on_click=self.add_computed).mark(
                    "add-field-computed"
                )
                if columns:
                    ui.separator()
                for source, column in columns:
                    text = column if len(document.sources) == 1 else f"{source.name}: {column}"
                    ui.menu_item(
                        text, on_click=lambda s=source.id, c=column: self.add_field(s, c)
                    ).mark(f"add-field-{column}")
            ui.button("Counter", icon="add", on_click=self.add_counter).props(
                "flat dense no-caps size=sm"
            ).mark("add-counter")
        if not document.variables:
            ui.label("No field. Fields put data and numbers into text and barcodes.").classes(
                "text-xs text-grey-7"
            )
        sources = {s.id: s.name for s in document.sources}
        for index, variable in enumerate(document.variables):
            uses = variable_uses(document, {variable.id})
            with ui.column().classes("w-full ol-field-card").mark(f"field-{index}"):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    name = ui.input().props("prefix=Name aria-label=Name").classes("flex-1 min-w-0")
                    self._field(
                        name.mark(f"field-{index}-name"),
                        lambda i=variable.id: self._variable(i).name,
                        lambda v, i=variable.id: rename_field(self.document(), i, v),
                    )
                    remove = (
                        ui.button(
                            icon="delete", on_click=lambda i=variable.id: self.remove_field(i)
                        )
                        .props("flat dense round size=sm")
                        .mark(f"field-{index}-remove")
                    )

                    def name_remove(button=remove, field_id=variable.id, used=bool(uses)):
                        button.props["aria-label"] = f"Remove field {self._variable(field_id).name}"
                        blocked = used or bool(expression_uses(self.document(), {field_id}))
                        button.set_enabled(not blocked)

                    self._watchers.append(name_remove)
                    remove.tooltip("Remove it from the label first" if uses else "Remove the field")
                if variable.expression is not None:
                    kind = "Computed from other fields"
                elif variable.clock is not None:
                    kind = f"{CLOCK_NAMES[variable.clock]}: the time the job is made"
                elif variable.counter is not None:
                    kind = "Counter"
                elif variable.source:
                    kind = f"Column {variable.column!r} of {sources.get(variable.source, '?')}"
                else:
                    kind = "Fixed value"
                if variable.prompt:
                    ui.button(
                        "Edit print input",
                        icon="edit",
                        on_click=lambda i=variable.id: self.edit_prompt(i),
                    ).props("flat dense no-caps size=sm")
                else:
                    ui.label(kind).classes("ol-note")
                used_by = ui.label().classes("ol-note").mark(f"field-{index}-uses")
                self._fields.append(
                    (_Text(used_by), lambda i=variable.id, e=uses: self._uses_text(i, e))
                )
                in_expressions = (
                    ui.label().classes("ol-note").mark(f"field-{index}-expression-name")
                )
                self._fields.append(
                    (
                        _Text(in_expressions),
                        lambda i=variable.id: (
                            f"In expressions: {self.document().expression_names()[i]}"
                        ),
                    )
                )
                if variable.expression is not None:
                    expression_input(
                        self,
                        self.document,
                        lambda i=variable.id: self._variable(i).expression,
                        lambda value, i=variable.id: SetVariable.build(
                            self.document(),
                            i,
                            "Change expression",
                            expression=value or {"text": ""},
                        ),
                        f"field-{index}-expression",
                        "=",
                        "f'{lot}-{line}'",
                    )
                if variable.clock == "date":
                    self._clock_date_field(index, variable.id)
                    continue
                if variable.clock == "time":
                    continue
                if variable.counter is None:
                    self._format_fields(index, variable)
                    if variable.source or variable.expression is not None:
                        self._required_field(index, variable.id)
                    continue
                with ui.row().classes("w-full no-wrap gap-2"):
                    for setting, label in (("start", "Start"), ("step", "Step")):
                        self._counter_number(index, variable.id, setting, label)
                with ui.row().classes("w-full no-wrap gap-2"):
                    self._counter_number(index, variable.id, "digits", "Digits")
                    self._next_number(index, variable.id)

    def _automatic_date(self, variable: Variable) -> bool:
        """The field's Excel column has dates without a fixed format (ADR-0052)."""
        state = self.session().data.sources.get(variable.source or "")
        return state is not None and variable.column in state.automatic_dates

    def _date_pattern(
        self, index: int, variable: Variable, get: Callable[[], str], make: Callable[[str], Command]
    ) -> None:
        """A preset, or a pattern of one's own with the codes of format_date."""

        def get_choice() -> str:
            return get() if get() in DATE_PATTERNS else "custom"

        def choose(choice: str) -> Command:
            # a custom pattern starts from the preset that it replaces
            return make(DATE_PATTERNS.get(get(), get()) if choice == "custom" else choice)

        choice = ui.select(DATE_CHOICES, label="Date format").props("dense")
        self._field(choice.classes("w-full").mark(f"field-{index}-pattern"), get_choice, choose)
        if _is_custom(variable.format):
            custom = ui.input("Pattern").props("dense").classes("w-full")
            self._field(custom.mark(f"field-{index}-custom"), get, make)
            custom.tooltip("%d day, %m month, %b Dec, %y or %Y year, %H:%M time")

    def _required_field(self, index: int, variable_id: str) -> None:
        box = ui.checkbox("Required").props("dense").classes("text-xs")
        self._field(
            box.mark(f"field-{index}-required"),
            lambda: self._variable(variable_id).required,
            lambda value: SetVariable.build(
                self.document(), variable_id, "Change required", required=bool(value)
            ),
        )
        box.tooltip("Skip a record when this field is empty. The Print dialog lists it.")

    def _clock_date_field(self, index: int, variable_id: str) -> None:
        def get() -> str:
            found = self._variable(variable_id).format
            return found.pattern if isinstance(found, DateFormat) else "yyyy-mm-dd"

        def make(pattern: str) -> Command:
            value = {"kind": "date", "pattern": pattern}
            return SetVariable.build(self.document(), variable_id, "Change format", format=value)

        self._date_pattern(index, self._variable(variable_id), get, make)

    def _format_fields(self, index: int, variable: Variable) -> None:
        """The value format of a field (ADR-0027)."""
        variable_id = variable.id

        def current() -> Any:
            return self._variable(variable_id).format

        def get_choice() -> str:
            found = current()
            if found is None:
                return "none"
            if isinstance(found, TextFormat):
                return "none" if found.case == "as_is" else found.case
            return found.kind

        def set_choice(choice: str) -> Command:
            found = current()
            if choice == "none":
                value = None
            elif choice in ("upper", "lower"):
                value = {"kind": "text", "case": choice}
            elif found is not None and found.kind == choice:
                value = found.model_dump()
            else:
                value = {"kind": choice}
            return SetVariable.build(self.document(), variable_id, "Change format", format=value)

        def setting(name: str) -> tuple[Callable[[], Any], Callable[[Any], Command]]:
            def get() -> Any:
                found = current()
                return getattr(found, name, None)

            def make(value: Any) -> Command:
                found = current()
                assert found is not None
                if name == "decimals":
                    value = int(value)
                changed = {**found.model_dump(), name: value}
                return SetVariable.build(
                    self.document(), variable_id, "Change format", format=changed
                )

            return get, make

        excel = self._excel(variable.source or "")
        names = FORMAT_CHOICES | ({"none": "As in Excel"} if excel else {})
        choice = ui.select(names).props("prefix=Format aria-label=Format")
        self._field(choice.classes("w-full").mark(f"field-{index}-format"), get_choice, set_choice)
        if isinstance(variable.format, NumberFormat):
            with ui.row().classes("w-full no-wrap gap-2"):
                decimals = ui.number("Decimal places", min=0, max=6, step=1, format="%d")
                self._field(
                    decimals.props("dense")
                    .classes("flex-1 min-w-0")
                    .mark(f"field-{index}-decimals"),
                    *setting("decimals"),
                )
                thousands = ui.select(THOUSANDS_CHOICES, label="Thousands")
                self._field(
                    thousands.props("dense")
                    .classes("flex-1 min-w-0")
                    .mark(f"field-{index}-thousands"),
                    *setting("thousands"),
                )
        elif isinstance(variable.format, DateFormat):
            self._date_pattern(index, variable, *setting("pattern"))
            if self._automatic_date(variable):
                note = "Excel shows these dates differently on each computer. Choose one format."
            elif self._excel(variable.source or ""):
                note = ""
            else:
                note = "The data must hold ISO dates, such as 2026-12-18."
            if note:
                ui.label(note).classes("text-xs text-grey-7").mark(f"field-{index}-date-note")

    def document(self) -> LabelDocument:
        return self.session().document

    def _variable(self, variable_id: str) -> Variable:
        return next(v for v in self.document().variables if v.id == variable_id)

    def _counter_number(self, index: int, variable_id: str, setting: str, label: str) -> None:
        minimum = 1 if setting in ("step", "digits") else 0
        widget = ui.number(label, step=1, min=minimum, format="%d").props("dense")
        widget.classes("flex-1 min-w-0").mark(f"field-{index}-{setting}")

        def get() -> int | None:
            counter = self._variable(variable_id).counter
            return getattr(counter, setting) if counter else None

        def make(value: float) -> Command:
            counter = self._variable(variable_id).counter
            assert counter is not None
            changed = {**counter.model_dump(), setting: int(value)}
            return SetVariable.build(
                self.document(), variable_id, "Change counter", counter=changed
            )

        self._field(widget, get, make)

    def _next_number(self, index: int, variable_id: str) -> None:
        """The next number is not part of the label: it is a `next` event in the label's
        state file (ADR-0036), written when the field loses focus. It is not undone."""
        widget = ui.number("Next number", step=1, min=0, format="%d").props("dense")
        widget.classes("flex-1 min-w-0").mark(f"field-{index}-next")
        theme.style_control(widget)

        def get() -> int | None:
            return self.session().state.next_values().get(variable_id)

        def commit() -> None:
            value = widget.value
            if value in (None, "") or int(value) == get():
                return
            session = self.session()
            try:
                session.state.set_next(variable_id, int(value))
            except StateError as error:
                ui.notify(f"The next number cannot be stored: {error}", type="negative")
                widget.value = get()
                return
            session.update_counters()
            widget.value = get()  # never below numbers printed before
            self.source_read()  # the editor shows the new number

        widget.on("blur", commit)
        widget.on("keydown.enter", commit)
        self._fields.append((widget, get))

    # ---- actions

    def add_field(self, source_id: str, column: str) -> None:
        name = free_name(self.document(), column)
        variable = Variable(name=name, source=source_id, column=column)
        if self._automatic_date(variable):
            variable.format = DateFormat()  # shows the setting, to choose the format
        self._run(AddVariable(variable, f'Add field "{name}"'))

    def add_clock(self, clock: str) -> None:
        name = free_name(self.document(), CLOCK_NAMES[clock])
        self._run(AddVariable(Variable(name=name, clock=clock), f'Add field "{name}"'))

    def add_computed(self) -> None:
        name = free_name(self.document(), "Computed")
        variable = Variable(name=name, expression=Expression(text="''"))
        self._run(AddVariable(variable, f'Add field "{name}"'))

    def _uses_text(self, variable_id: str, elements: list[ElementBase]) -> str:
        """ "Used by a text and the field "Code"", or "" when nothing uses it."""
        parts = [uses_text(elements)] if len(elements) > 3 else [element_name(e) for e in elements]
        parts += expression_uses(self.document(), {variable_id})
        if not parts:
            return ""
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        return f"Used by {listed}"

    def add_counter(self) -> None:
        name = free_name(self.document(), "Counter")
        self._run(AddVariable(Variable(name=name, counter=Counter()), "Add counter"))

    def remove_field(self, variable_id: str) -> None:
        document = self.document()
        variable = self._variable(variable_id)
        uses = variable_uses(document, {variable_id})
        used = ([uses_text(uses)] if uses else []) + expression_uses(document, {variable_id})
        if used:  # the button is disabled; the document may have changed since
            ui.notify(
                f'"{variable.name}" is used by {" and ".join(used)}. Remove it there first.',
                type="warning",
            )
            return
        self._run(RemoveVariables([variable_id], label=f'Remove field "{variable.name}"'))

    async def link(self) -> None:
        file = await self.pick_data()
        if file is None:
            return
        session = self.session()
        try:
            if is_excel(file):
                sheet = await self._ask_sheet(file)
                if sheet is None or session is not self.session():
                    return
                source = session.excel_source(file, sheet)
            else:
                source = session.csv_source(file)
        except SourceUnavailable as error:  # its message names the file
            ui.notify(str(error), type="negative")
            return
        except (OSError, ValueError) as error:
            ui.notify(f"{file.name} cannot be linked: {error}", type="negative")
            return
        self._run(AddSource(source, f'Link "{source.name}"'))

    async def _ask_sheet(self, file: Path, current: str | None = None) -> str | None:
        """The sheet to use. Asks when the file has more than one, or to change it."""
        sheets = await run.io_bound(excel_source.sheets, file)
        if not sheets:
            raise SourceUnavailable(f"{file.name} has no sheet with cells.")
        if len(sheets) == 1 and current is None:
            return sheets[0].name
        names = {s.name: f"{s.name} (hidden)" if s.hidden else s.name for s in sheets}
        first = next((s.name for s in sheets if not s.hidden), sheets[0].name)
        with ui.dialog() as dialog:
            frame = Frame("Choose a sheet", 420, "sheet-dialog")
        with frame.body:
            ui.label(file.name).classes("text-grey-8 break-all")
            choice = ui.radio(names, value=current if current in names else first)
            choice.props('dense aria-label="Sheet"').mark("sheet-choice")
            with frame.actions:
                ui.space()
                ui.button("Cancel", on_click=lambda: dialog.submit(None)).props("flat")
                ui.button("Use sheet", on_click=lambda: dialog.submit(choice.value)).props(
                    "color=primary"
                ).mark("sheet-ok")
        chosen = await dialog
        dialog.delete()
        return chosen

    async def change_sheet(self, source_id: str) -> None:
        session = self.session()
        source = self._excel(source_id)
        assert source is not None
        name = Path(source.path).name
        file = paths.resolve(source, session.data.document_dir)
        if file is None:
            ui.notify(f"{name} was not found.", type="negative")
            return
        try:
            sheet = await self._ask_sheet(file, source.sheet)
        except SourceUnavailable as error:
            ui.notify(str(error), type="negative")
            return
        source = self._excel(source_id) if session is self.session() else None
        if sheet is not None and source is not None and sheet != source.sheet:
            self._run(SetSource(source.model_copy(update={"sheet": sheet}), "Change sheet"))

    def read_again(self, source_id: str) -> None:
        state = self.session().data.sources.get(source_id)
        if state is not None and (state.untrusted or state.needs_password):
            self.review(source_id)
            return
        self.session().data.refresh_source(source_id)
        self.source_read()
        self.refresh()

    async def remove(self, source_id: str) -> None:
        document = self.session().document
        source = next(s for s in document.sources if s.id == source_id)
        fields = [v for v in document.variables if v.source == source_id]
        if fields:
            names = names_text([v.name for v in fields])
            used = variable_uses(document, {v.id for v in fields})
            detail = (
                f"Its fields {names} are removed too"
                if len(fields) > 1
                else (f"Its field {names} is removed too")
            )
            detail += ", also from the text and barcodes that use them." if used else "."
            gone = {v.id for v in fields}
            keyed = [s.name for s in document.sources if s.lookup and s.lookup.key_field in gone]
            if keyed:  # ADR-0037: these lookups lose their key
                which = names_text(keyed)
                detail += f" The lookup {which} then needs a new key field."
            inputs = [
                v.name
                for v in document.variables
                if v.id not in gone and v.prompt and v.prompt.remember_by in gone
            ]
            if inputs:  # ADR-0049: they lose the field of "For each"
                many = len(inputs) > 1
                detail += (
                    f" The {'inputs' if many else 'input'} {names_text(inputs)} then "
                    f"{'remember' if many else 'remembers'} one value for all labels."
                )
            with ui.dialog() as dialog:
                frame = Frame("Remove source", 510, "remove-source-dialog")
            with frame.body:
                ui.label(f'Remove the source "{source.name}"?').classes("text-base")
                ui.label(detail).classes("text-grey-8")
                with frame.actions:
                    ui.button("Remove", on_click=lambda: dialog.submit(True)).props(
                        "color=negative"
                    ).mark("remove-source-confirm")
                    ui.space()
                    ui.button("Cancel", on_click=lambda: dialog.submit(False)).props(
                        "flat autofocus"
                    ).mark("remove-source-cancel")
            confirmed = await dialog
            dialog.delete()  # a closed dialog stays on the page otherwise
            if not confirmed:
                return
        self._run(RemoveVariables([v.id for v in fields], source_id, f'Remove "{source.name}"'))

    def _make_driving(self, source_id: str) -> None:
        try:
            command = checked(self.document(), MakeDriving(source_id))
        except EditError as error:
            ui.notify(str(error), type="negative")
            return
        self._run(command)

    def _run(self, command: Command) -> None:
        self._end_merge()
        try:
            self.history().execute(command)
        except EditError as error:
            ui.notify(str(error), type="negative")


class _Text:
    """Lets `_sync` set the text of a label like a value."""

    def __init__(self, label: ui.label) -> None:
        self.label = label

    @property
    def value(self) -> str:
        return self.label.text

    @value.setter
    def value(self, text: str) -> None:
        self.label.text = text
