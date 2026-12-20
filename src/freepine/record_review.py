"""Record selection and by-record preflight for both print entry points."""

from collections.abc import Callable

from nicegui import ui

from freepine.document.model import Condition, LabelDocument, PrintSettings
from freepine.printing.planner import Job
from freepine.printing.selection import Selection, checked, rechecked

OPS = {
    "equals": "Equals",
    "not_equals": "Does not equal",
    "contains": "Contains",
    "empty": "Is empty",
    "not_empty": "Is not empty",
}
MODES = {"current": "This record", "all": "All", "ranges": "Ranges", "checked": "Checked"}


def column(key, title):
    return dict(name=key, label=title, field=key, align="left")


class RecordReview:
    def __init__(self, changed: Callable, reload_data: Callable):
        self.changed = changed
        self.checked = {}
        self.filters = []
        self.snapshot = None
        self.source_rows = None
        self.syncing = False
        with ui.column().classes("w-full gap-2") as self.controls:
            with ui.row().classes("items-center w-full"):
                self.mode = (
                    ui.toggle(MODES, value="current").props("no-caps dense").mark("record-mode")
                )
                self.mode.on_value_change(self._change)
                self.ranges = (
                    ui.input(placeholder="3-7, 12")
                    .props('dense outlined aria-label="Record ranges"')
                    .classes("w-36")
                    .mark("record-ranges")
                )
                self.ranges.on_value_change(self._change)
                ui.space()
                ui.button("Read again", icon="refresh", on_click=reload_data).props(
                    "flat dense"
                ).mark("records-reload")
            with ui.row().classes("items-center w-full gap-2"):
                self.quantity = (
                    ui.select({}, label="Quantity per record", on_change=self._change)
                    .props("dense outlined")
                    .classes("w-60")
                    .mark("quantity-field")
                )
                self.defaults = (
                    ui.button(
                        "Use quantity and filters as label defaults",
                        on_click=lambda: self.save(self.settings()),
                    )
                    .props("flat dense")
                    .mark("save-print-defaults")
                )
            self.filters_box = ui.column().classes("gap-1 w-full")
            with ui.row().classes("items-center w-full gap-2"):
                self.search = (
                    ui.input(placeholder="Search records")
                    .props('outlined dense clearable aria-label="Search records"')
                    .classes("flex-1")
                    .mark("record-search")
                )
                self.add = (
                    ui.button("Filter", icon="add", on_click=self.add_filter)
                    .props("flat dense")
                    .mark("add-filter")
                )
                self.count = ui.label().mark("record-count")
            with ui.element("div").classes("ol-record-grid") as self.grid:
                self.table = (
                    ui.table(
                        columns=[],
                        rows=[],
                        row_key="row",
                        selection="multiple",
                        pagination=12,
                        on_select=self._check,
                    )
                    .classes("ol-records w-full")
                    .props("flat dense bordered")
                    .mark("records-table")
                )
                self.table.bind_filter_from(
                    self.search, "value", backward=lambda value: value or ""
                )
            self.note = ui.label().classes("text-xs").mark("records-note")
        with ui.column().classes("w-full gap-2") as self.results:
            self.total = ui.label().classes("font-medium").mark("preflight-total")
            self.audit = (
                ui.table(
                    columns=[
                        column("row", "Record"),
                        column("quantity", "Quantity"),
                        column("check", "Check"),
                        column("result", "Result"),
                        column("why", "Details"),
                    ],
                    rows=[],
                    row_key="row",
                    pagination=20,
                )
                .classes("ol-records w-full")
                .props("dense flat bordered")
                .mark("preflight-table")
            )
            for key, normal in [("check", "OK"), ("result", "Print")]:
                self.audit.add_slot(
                    "body-cell-" + key,
                    """<q-td :props="props" :class="props.value !== '"""
                    + normal
                    + """' ? 'ol-exception' : ''">{{ props.value }}</q-td>""",
                )
            self.audit.add_slot(
                "body-cell-why",
                '<q-td :props="props" style="white-space:normal;min-width:200px">'
                "{{props.value}}</q-td>",
            )

    def settings(self):
        return self.original.model_copy(
            update={"quantity_field": self.quantity.value or None, "filter": list(self.filters)}
        )

    def new_records(self):
        """A new query starts at the first record. Keep filters and quantity settings."""
        self.syncing = True
        self.checked = {}
        self.snapshot = self.source_rows = None
        self.mode.value = "current"
        self.ranges.value = self.search.value = ""
        self.table.selected = []
        self.note.text = "Tick rows to switch to Checked. Search only changes which rows you see."
        self.syncing = False

    def reset(self, doc: LabelDocument, save):
        self.new_records()
        self.syncing = True
        self.filters = list(doc.print.filter if doc.print else [])
        per_label = doc.per_label_fields()
        self.names = {v.id: v.name for v in doc.variables if v.id not in per_label}
        self.save = save
        self.original = doc.print or PrintSettings()
        self.quantity.set_options(
            {"": "Use Copies", **self.names}, value=self.original.quantity_field or ""
        )
        self.defaults.set_visibility(save is not None)
        self.add.set_enabled(bool(self.names))
        self._filters()
        self.syncing = False

    def add_filter(self):
        self.filters.append(Condition(field=next(iter(self.names)), op="contains", value=""))
        self._filters()
        self.changed()

    def _filters(self):
        self.filters_box.clear()
        with self.filters_box:
            for i, c in enumerate(self.filters):
                with ui.row().classes("items-center w-full gap-2"):
                    ui.select(
                        self.names,
                        value=c.field,
                        on_change=lambda e, n=i: self._edit(n, field=e.value),
                    ).props('outlined dense aria-label="Filter field"').classes("flex-1").mark(
                        f"filter-{i}-field"
                    )
                    ui.select(
                        OPS, value=c.op, on_change=lambda e, n=i: self._edit(n, op=e.value)
                    ).props('outlined dense aria-label="Comparison"').classes("w-40")
                    if c.op not in ("empty", "not_empty"):
                        ui.input(
                            value=c.value, on_change=lambda e, n=i: self._edit(n, value=e.value)
                        ).props('outlined dense aria-label="Filter value"').classes("flex-1").mark(
                            f"filter-{i}-value"
                        )
                    ui.button(icon="close", on_click=lambda n=i: self._edit(n)).props(
                        'round flat dense aria-label="Remove filter"'
                    )

    def _edit(self, index, **changes):
        if changes:
            if changes.get("op") in ("empty", "not_empty"):
                changes["value"] = ""
            self.filters[index] = self.filters[index].model_copy(update=changes)
        else:
            self.filters.pop(index)
        if not changes or "op" in changes:
            self._filters()
        self.changed()

    def _change(self):
        if not self.syncing:
            self.changed()

    def _check(self, event):
        if self.syncing or not self.snapshot:
            return
        self.checked = checked(self.snapshot, [row["row"] - 1 for row in event.selection])
        if self.mode.value != "checked":
            self.mode.value = "checked"
        else:
            self.changed()

    def selection(self, current):
        return Selection(
            self.mode.value, current, self.ranges.value, self.checked, tuple(self.filters)
        )

    def rematch(self, snapshot):
        self.source_rows = None
        self.checked, lost = rechecked(self.checked, snapshot)
        self.note.text = (
            f"{lost} checked records could no longer be matched." if lost else "Data refreshed."
        )

    def display(self, job: Job, view: str):
        self.snapshot = job.snapshot
        self.quantity.set_enabled(not job.counted)
        self.quantity.set_visibility(not job.counted)
        plans = job.record_plans()
        if view == "records":
            self.syncing = True
            self.ranges.set_visibility(self.mode.value == "ranges")
            self.count.text = f"{len(plans)} selected"
            if self.source_rows is None:
                fields = [v for v in job.document.variables if v.source]
                self.table.columns = [column("row", "Record")] + [
                    column(f"v{i}", v.name) for i, v in enumerate(fields)
                ]
                rows = []
                for r in range(
                    self.snapshot.count if job.document.driving_inputs() else self.snapshot.size
                ):
                    values = self.snapshot.values(r)
                    rows.append(
                        {
                            "row": r + 1,
                            **{
                                f"v{i}": values[v.id].text if v.id in values else ""
                                for i, v in enumerate(fields)
                            },
                        }
                    )
                self.table.rows = rows
                self.source_rows = rows
            self.table.selected = [r for r in self.source_rows if r["row"] - 1 in self.checked]
            self.table.update()
            self.syncing = False
        elif view == "preflight":
            totals = job.totals()
            self.total.text = (
                f"{totals.selected} selected · {totals.printing} printing · "
                f"{totals.zero} zero · {totals.skipped} skipped"
            )
            self.audit.rows = [
                dict(
                    row=p.record + 1,
                    quantity=p.raw_quantity if p.raw_quantity is not None else p.quantity,
                    check="OK" if p.check.value == "ok" else p.check.value.title(),
                    result={"print": "Print", "zero": "Zero quantity", "skip": "Skip"}[
                        p.result.value
                    ],
                    why=" ".join(r.message for r in p.reasons),
                )
                for p in plans
            ]
            self.audit.update()
