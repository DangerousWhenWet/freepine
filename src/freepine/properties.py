"""The Properties panel (ADR-0004): fields for the selected element, or for the label.

Every change is a command in the document history. The panel builds its fields once for a
selection and an element shape (for example the number and kinds of text runs). After a
history change it only updates the field values, so a field keeps its focus and caret
while the user types. Changes from one field while it has focus merge into one undo step.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from nicegui import ui

from freepine import theme
from freepine.barcode import gs1
from freepine.barcode.encode import (
    DEFAULT_QUIET_ZONES,
    GS1,
    LINEAR,
    SYMBOLOGIES,
    WIDE_BARS,
    snap_module,
)
from freepine.document.model import (
    AiPart,
    BarcodeElement,
    ElementBase,
    GroupElement,
    ImageElement,
    LabelDocument,
    LineElement,
    ShapeElement,
    TableElement,
    TextElement,
    VariablePart,
    VariableRun,
)
from freepine.editing.commands import (
    Command,
    EditError,
    History,
    SetIncludeFonts,
    SetMedia,
    SetProperties,
)
from freepine.editing.elements import FLAG_LABELS
from freepine.expression_input import expression_input
from freepine.image_fields import ImageFields
from freepine.image_fields import shape_of as image_shape
from freepine.media.library import LibraryError, MediaLibrary, describe, use_entry
from freepine.media_dialog import ask_media_name, entry_options
from freepine.render import images
from freepine.render.scene import Scene
from freepine.table_fields import TableFields
from freepine.text.embedding import candidates
from freepine.text.fonts import default_library
from freepine.units import DECIMALS, MM, Unit

SYMBOLOGY_NAMES = SYMBOLOGIES
WIDE_RATIOS = {2.0: "2 : 1", 2.5: "2.5 : 1", 3.0: "3 : 1"}
# Starting sizes when the symbology changes between 2D and 1D (ADR-0029).
MODULE_2D, NARROW_1D = 0.5, 0.33
ERROR_CORRECTION_NAMES = {
    "L": "L: 7 % recovery",
    "M": "M: 15 % recovery",
    "Q": "Q: 25 % recovery",
    "H": "H: 30 % recovery",
}
AZTEC_ERROR_CORRECTION_NAMES = {"L": "10 %", "M": "23 %", "Q": "36 %", "H": "50 %"}
MEDIA_KINDS = {"tape": "Tape", "roll": "Roll (die-cut or continuous)", "sheet": "Sheet"}
SLOT_ORDERS = {"rows": "Row by row", "columns": "Column by column"}
GENERIC_FAMILIES = ["sans-serif", "serif", "monospace"]
BOLD = 700
REGULAR = 400


NOT_IN_LIBRARY = ""


class BoundFields:
    """Fields bound to the document through commands: a field shows a value from the
    document and makes a command when the user changes it. Call `_sync()` after every
    history change."""

    def __init__(self, history: Callable[[], History]) -> None:
        self.history = history
        self._fields: list[tuple[Any, Callable[[], Any]]] = []
        self._watchers: list[Callable[[], None]] = []  # run after each sync
        self._syncing = False
        self._merge_key: int | None = None
        self._typing = TypingBurst()

    def _clear_fields(self) -> None:
        self._merge_key = None
        self._fields = []
        self._watchers = []

    def _sync(self) -> None:
        self._syncing = True
        try:
            for widget, get in self._fields:
                value = get()
                if widget.value != value:
                    widget.value = value
            for watcher in self._watchers:
                watcher()
        finally:
            self._syncing = False

    def _commit(
        self,
        widget: Any,
        make: Callable[[Any], Command],
        value: Any,
        old: Any = None,
    ) -> None:
        """Run the command for a new field value. Invalid values mark the field.

        Text fields make one undo step per typing burst (ADR-0018); other fields make one
        step while they have focus."""
        if self._syncing:
            return
        if isinstance(widget, ui.number) and value in (None, ""):
            return  # the user is still typing
        try:
            command = make(value)
        except EditError as error:
            if hasattr(widget, "error"):
                widget.error = str(error)
            else:
                ui.notify(str(error), type="negative")
            return
        if hasattr(widget, "error"):
            widget.error = None
        if isinstance(widget, ui.input):
            merge = self._typing.continues(widget.id, old or "", value or "", _now())
        else:
            merge = widget.id == self._merge_key
        self.history().execute(command, merge=merge)
        self._merge_key = widget.id

    def _end_merge(self) -> None:
        self._merge_key = None
        self._typing.end()

    def _field(self, widget: Any, get: Callable[[], Any], make: Callable[[Any], Command]) -> Any:
        theme.style_control(widget)
        if hasattr(widget, "without_auto_validation"):
            widget.without_auto_validation()  # the command checks the value
        widget.on_value_change(lambda e: self._commit(widget, make, e.value, get()))
        widget.on("blur", self._end_merge)
        self._fields.append((widget, get))
        return widget


class PropertiesPanel(BoundFields):
    """Build with `build()` inside a container. Call `show(ids)` when the selection changes
    and `refresh()` after every history change."""

    def __init__(
        self,
        document: Callable[[], LabelDocument],
        history: Callable[[], History],
        scene: Callable[[], Scene | None],
        families: Callable[[], list[str]],
        assets: Callable[[], Mapping[str, bytes]] = dict,
        library: Callable[[], MediaLibrary | None] = lambda: None,
        dpi: Callable[[], float | None] = lambda: None,
        unit: Callable[[], Unit] = lambda: MM,
        files: Any = None,  # the app's DocumentFiles, to pick images and folders
        document_dir: Callable[[], Path | None] = lambda: None,
    ) -> None:
        super().__init__(history)
        self.files = files
        self.table = TableFields(self)
        self.document_dir = document_dir
        self.unit = unit  # for all lengths in the fields; the document stays in mm (#241)
        self.dpi = dpi  # of the printer the editor shows (ADR-0029)
        self.document = document
        self.library = library
        self.assets = assets
        self.scene = scene
        self.families = families
        self.ids: list[str] = []
        self.container: ui.column | None = None
        self._shape: tuple | None = None
        self._family_options: list[str] | None = None

    # ------------------------------------------------------------ state

    def build(self, quick_fields: ui.row | None = None) -> None:
        self.quick_fields = quick_fields
        self.container = ui.column().classes("w-full ol-inspector").mark("properties")
        self.refresh()

    def show(self, ids: list[str]) -> None:
        self.ids = list(ids)
        self.refresh()

    def element(self) -> ElementBase | None:
        if len(self.ids) != 1:
            return None
        return self.document().find(self.ids[0])

    def shape(self) -> tuple:
        """What the fields depend on. The fields are built again when it changes."""
        return (self.unit(), *self._document_shape())

    def _document_shape(self) -> tuple:
        document = self.document()
        present = [i for i in self.ids if document.find(i) is not None]
        variables = tuple((v.id, v.name) for v in document.variables)
        element = self.element()
        if element is None:
            media = document.media
            library = self.library()
            stock = None
            if library is not None:
                entry = library.entry_for(media)
                stock = (
                    entry.id if entry else None,
                    entry is not None and entry.builtin,
                    library.differs(media),
                    tuple(entry_options(library).items()),
                    library.problem,
                )
            return ("none", len(present), media.kind, media.columns > 1, stock)
        parts: tuple = ()
        if isinstance(element, TextElement):
            parts = tuple(r.type for r in element.runs)
        elif isinstance(element, BarcodeElement):
            parts = (element.symbology, *(p.type for p in element.data))
        elif isinstance(element, ShapeElement):
            parts = (element.shape, element.fill.kind, element.fill.hatch.pattern)
        elif isinstance(element, ImageElement):
            parts = image_shape(element)
        elif isinstance(element, TableElement):
            parts = self.table.shape()
        return (element.id, element.type, parts, variables)

    def refresh(self) -> None:
        if self.container is None:
            return
        shape = self.shape()
        if shape != self._shape:
            self._shape = shape
            self._clear_fields()
            self.container.clear()
            with self.container:
                self._build_fields()
            if self.quick_fields is not None:
                self.quick_fields.clear()
                with self.quick_fields:
                    self._quick_fields()
        self._sync()

    # ------------------------------------------------------------ changes

    def _change_symbology(self, symbology: str) -> Command:
        """A change between a 2D and a 1D symbology also sets a starting module size and
        quiet zone: a 0.5 mm module is too wide for bars, and 1D quiet zones are built in."""
        element = self.element()
        changes: dict[str, Any] = {"symbology": symbology}
        if isinstance(element, BarcodeElement) and (element.symbology in LINEAR) != (
            symbology in LINEAR
        ):
            changes["module_size"] = NARROW_1D if symbology in LINEAR else MODULE_2D
            changes["quiet_zone"] = DEFAULT_QUIET_ZONES.get(symbology, 0)
        return self._set("Change symbology", **changes)

    def _set(self, label: str, **changes: Any) -> Command:
        element = self.element()
        if element is None:
            raise EditError("Nothing is selected.")
        return SetProperties.build(self.document(), element.id, label, **changes)

    def _attr(self, name: str) -> Callable[[], Any]:
        return lambda: getattr(self.element(), name, None)

    def _length(
        self,
        label: str | None,
        get: Callable[[], float | None],
        make: Callable[[float], Command],
        step: float = 0.1,
        decimals: int = 2,
        minimum: float | None = None,
        plain: bool = False,
    ) -> ui.number:
        """An input for a length. `get`, `make`, `step`, `decimals` and `minimum` are in mm;
        the user sees the chosen unit. `plain`: no unit and no fixed decimals."""
        unit = self.unit()
        if minimum is not None and unit is not MM:
            minimum = 0  # the arrows count from the minimum; the document checks the value
        widget = ui.number(
            label,
            step=unit.step(step),
            min=minimum,
            format=None if plain else f"%.{unit.places(decimals)}f",
        )
        if not plain:
            widget.props(f'suffix="{unit.suffix}"')

        def shown() -> float | None:
            length = get()
            if length is None:
                return None
            typed = widget.value
            if typed is not None and unit.to_mm(typed) == round(length, DECIMALS):
                return typed  # do not write over what the user types: 33 dots are 4.6567 mm
            value = unit.from_mm(length)
            return round(value, unit.places(decimals)) if plain and unit is not MM else value

        return self._field(widget, shown, lambda v: make(unit.to_mm(float(v))))

    def _number(
        self,
        label: str,
        name: str,
        suffix: str = "mm",
        step: float = 0.1,
        decimals: int = 2,
        minimum: float | None = None,
    ) -> ui.number:
        compact = name in {"x", "y", "width", "height", "rotation"}
        title = None if compact else label
        make = lambda v: self._set(f"Change {label.lower()}", **{name: v})  # noqa: E731
        if suffix == "mm":
            widget = self._length(title, self._attr(name), make, step, decimals, minimum)
        else:
            widget = ui.number(title, step=step, min=minimum, format=f"%.{decimals}f")
            widget.props(f'suffix="{suffix}"')
            self._field(widget, self._attr(name), make)
        widget.props("dense").classes("flex-1 min-w-0").mark(f"prop-{name}")
        if compact:
            prefix = {"Width": "W", "Height": "H"}.get(label, label)
            widget.props(f'prefix="{prefix}" aria-label="{label}"')
        return widget

    # ------------------------------------------------------------ fields

    def _quick_fields(self) -> None:
        """Bind the contextual toolbar and inspector in the same sync pass."""
        element = self.element()
        if element is None:
            if len(self.ids) > 1:
                ui.label(f"{len(self.ids)} selected").classes("font-bold")
            else:
                ui.label("Label").classes("font-bold")
                media = ui.label()

                def describe() -> None:
                    stock = self.document().media
                    size = self.unit().size(stock.width, stock.height)
                    media.text = f"{stock.kind.capitalize()}  {size}"

                self._watchers.append(describe)
            return
        ui.label(element.type.capitalize()).classes("font-bold")
        ui.separator().props("vertical inset")
        if isinstance(element, TextElement):
            family = ui.select(list(self._family_options or []), with_input=True)
            family.props('aria-label="Text font"').classes("ol-family").mark("quick-family")

            def current_family() -> str:
                name = self.element().style.family
                if name not in family.options:
                    family.set_options([*family.options, name])
                return name

            self._field(family, current_family, lambda v: self._set_style(family=v))
            size = (
                ui.number(step=0.5, min=0.5)
                .props('suffix=pt aria-label="Text size"')
                .classes("ol-size")
                .mark("quick-size")
            )
            self._field(size, self._style("size"), lambda v: self._set_style(size=v))
            bold = (
                ui.checkbox("")
                .props("dense checked-icon=format_bold unchecked-icon=format_bold aria-label=Bold")
                .tooltip("Bold")
                .mark("quick-bold")
            )
            self._field(
                bold,
                lambda: self.element().style.weight >= 600,
                lambda v: self._set_style(weight=BOLD if v else REGULAR),
            )
            italic = (
                ui.checkbox("")
                .props(
                    "dense checked-icon=format_italic unchecked-icon=format_italic "
                    "aria-label=Italic"
                )
                .tooltip("Italic")
                .mark("quick-italic")
            )
            self._field(italic, self._style("italic"), lambda v: self._set_style(italic=v))
            align = (
                ui.select({"left": "Left", "center": "Center", "right": "Right"})
                .props('aria-label="Text alignment"')
                .classes("ol-align")
                .mark("quick-align")
            )
            self._field(align, self._attr("align"), lambda v: self._set("Align", align=v))
        elif isinstance(element, BarcodeElement):
            code = (
                ui.select(SYMBOLOGY_NAMES)
                .props("aria-label=Symbology")
                .classes("ol-family")
                .mark("quick-code")
            )
            self._field(code, self._attr("symbology"), self._change_symbology)
            module = self._length(
                None,
                self._attr("module_size"),
                lambda v: self._set("Change module", module_size=v),
                step=0.05,
                decimals=3,
                minimum=0.01,
            )
            module.props("prefix=Module aria-label=Module").classes("ol-module")
            module.mark("quick-module")
            if element.symbology == "qr":
                level = (
                    ui.select(
                        {k: v.removesuffix(" recovery") for k, v in ERROR_CORRECTION_NAMES.items()}
                    )
                    .props('aria-label="Error correction"')
                    .classes("ol-level")
                    .mark("quick-level")
                )
                self._field(
                    level,
                    self._attr("error_correction"),
                    lambda v: self._set("Change error correction", error_correction=v),
                )
        elif not isinstance(element, LineElement):
            for name in ("x", "y", "rotation"):
                make = lambda v, key=name: self._set(f"Change {key}", **{key: v})  # noqa: E731
                if name == "rotation":
                    field = self._field(ui.number(step=1), self._attr(name), make)
                else:
                    field = self._length(None, self._attr(name), make, step=1, plain=True)
                field.props(f"prefix={name.capitalize()} aria-label={name}")
                field.classes("ol-geometry").mark("quick-" + name)

    def _build_fields(self) -> None:
        element = self.element()
        self.container.classes(remove="text-inspector")
        if isinstance(element, TextElement):
            self.container.classes("text-inspector")
        if element is None:
            if len(self.ids) > 1:
                ui.label(f"{len(self.ids)} elements selected.").classes("text-grey-7")
            else:
                self._label_fields()
            return
        kind = {
            "text": "Text",
            "barcode": SYMBOLOGY_NAMES.get(getattr(element, "symbology", ""), "Barcode"),
            "group": "Group",
            "image": "Image",
            "table": "Table",
            "shape": getattr(element, "shape", "").capitalize(),
            "line": "Line",
        }.get(element.type, element.type)
        ui.label(kind).classes("ol-heading").mark("prop-kind")
        if isinstance(element, TextElement):
            self._text_fields(element)
        elif isinstance(element, ImageElement):
            ui.separator()
            ImageFields(self, self._image_fields).build(element)
        elif isinstance(element, TableElement):
            self.container.classes("text-inspector")
            self.table.build()
        elif isinstance(element, ShapeElement):
            self._shape_fields(element)
        elif isinstance(element, LineElement):
            self._line_fields()
        elif isinstance(element, BarcodeElement):
            self._barcode_fields(element)
        elif isinstance(element, GroupElement):
            count = len(element.children)
            noun = "element" if count == 1 else "elements"
            ui.label(f"{count} {noun}. Double-click to edit the group.").classes("ol-note")
        if isinstance(element, LineElement):
            theme.section("Endpoints")
        elif isinstance(element, GroupElement):
            theme.section("Position and rotation")
        else:
            theme.section("Position and size")
        self._geometry_fields(element)
        self._condition_field()
        self._name_field()
        ui.label(f"ID {element.id}").classes("ol-note").mark("prop-id")

    def _condition_field(self) -> None:
        """The element prints only when its condition is true (ADR-0040)."""
        theme.section("Lock and print")
        with ui.row().classes("w-full items-center gap-4"):
            for flag, text in (("locked", "Locked"), ("do_not_print", "Do not print")):
                box = ui.checkbox(text).props("dense").mark(f"prop-{flag.replace('_', '-')}")
                self._field(
                    box,
                    lambda f=flag: bool(getattr(self.element(), f, False)),
                    lambda on, f=flag: self._set(FLAG_LABELS[(f, bool(on))], **{f: bool(on)}),
                )
        expression_input(
            self,
            self.document,
            lambda: getattr(self.element(), "visible_when", None),
            lambda value: self._set("Change condition", visible_when=value),
            "prop-condition",
            "Print when",
            "Always",
        )
        ui.label("For example market == 'EU'. The Data panel shows the field names.").classes(
            "ol-note"
        )

    def _name_field(self) -> None:
        name = (
            ui.input()
            .props("clearable prefix=Name aria-label=Name")
            .classes("w-full")
            .mark("prop-name")
        )
        self._field(
            name,
            lambda: self.element().name or "",
            lambda v: self._set("Rename", name=(v or "").strip() or None),
        )

    def _geometry_fields(self, element: ElementBase) -> None:
        if isinstance(element, LineElement):
            self._line_points()
        else:
            with ui.row().classes("w-full no-wrap gap-2"):
                self._number("X", "x")
                self._number("Y", "y")
        if isinstance(element, TextElement | ImageElement | ShapeElement):
            with ui.row().classes("w-full no-wrap gap-2"):
                self._number("Width", "width", minimum=0.01)
                self._number("Height", "height", minimum=0.01)
        elif isinstance(element, BarcodeElement):
            size = ui.label().classes("ol-note").mark("prop-size")
            self._fields.append((_TextProxy(size), self._barcode_size))
            prints = ui.label().classes("ol-note").mark("prop-prints")
            self._fields.append((_TextProxy(prints), self._barcode_prints))
        if not isinstance(element, LineElement):  # a line turns with its end points
            self._number("Rotation", "rotation", suffix="°", step=1, decimals=1)

    def _media_value(self, name: str) -> Callable[[], Any]:
        return lambda: getattr(self.document().media, name)

    def _set_media(self, **changes: Any) -> Command:
        return SetMedia.build(self.document(), **changes)

    def _media_number(
        self, label: str, name: str, *, minimum: float = 0, whole: bool = False
    ) -> ui.number:
        get = self._media_value(name)
        if whole:
            widget = ui.number(label, step=1, min=minimum, format="%d")
            self._field(widget, get, lambda v: self._set_media(**{name: int(v)}))
        else:
            widget = self._length(
                label, get, lambda v: self._set_media(**{name: v}), minimum=minimum
            )
        return widget.props("dense").classes("flex-1 min-w-0").mark(f"media-{name}")

    def _page_number(self, label: str, name: str) -> ui.number:
        def get() -> float | None:
            page = self.document().media.page
            return getattr(page, name) if page else None

        def make(value: float) -> Command:
            page = self.document().media.page
            return self._set_media(page={**page.model_dump(), name: value})

        widget = self._length(label, get, make, minimum=0)
        return widget.props("dense").classes("flex-1 min-w-0").mark(f"media-page-{name}")

    def _library_fields(self, library: MediaLibrary) -> None:
        """Choose media from the library, save the media to it, and show changes from it."""
        media = self.document().media
        entry = library.entry_for(media)
        options = entry_options(library)
        if entry is None:
            options = {NOT_IN_LIBRARY: "Not in the library", **options}
        with ui.row().classes("w-full items-center no-wrap gap-1"):
            choice = ui.select(options, label="From the library", with_input=True)
            theme.style_control(choice)
            choice.classes("flex-1 min-w-0").mark("media-library")
            self._fields.append((choice, lambda: entry.id if entry else NOT_IN_LIBRARY))
            choice.on_value_change(lambda e: self._use_entry(e.value))
            ui.button(icon="bookmark_add", on_click=self._save_to_library).props(
                'flat round dense aria-label="Save media to library"'
            ).tooltip("Save this media to your library").mark("media-save")
        if library.problem:
            ui.label(library.problem).classes("text-xs text-negative").mark("media-library-problem")
        if entry is not None and library.differs(media):
            ui.label("This label's media differs from the library entry.").classes(
                "text-xs text-grey-8"
            ).mark("media-differs")
            with ui.row().classes("w-full gap-1"):
                ui.button(
                    "Use library version", on_click=lambda: self._use_entry(entry.id, True)
                ).props("flat dense no-caps size=sm").mark("media-revert")
                if not entry.builtin:
                    ui.button("Update library", on_click=self._update_library).props(
                        "flat dense no-caps size=sm"
                    ).mark("media-update")

    def _use_entry(self, entry_id: str, again: bool = False) -> None:
        library = self.library()
        document = self.document()
        if self._syncing or library is None or entry_id == NOT_IN_LIBRARY:
            return
        if entry_id == document.media.library_id and not again:
            return
        entry = library.get(entry_id)
        if entry is None:
            return
        new = use_entry(document.media, entry)
        self.history().execute(
            SetMedia(new, document.media.model_copy(deep=True), "Use library media")
        )
        self._merge_key = None

    async def _save_to_library(self) -> None:
        library = self.library()
        if library is None:
            return
        media = self.document().media
        name = await ask_media_name(media.name or describe(media))
        if name is None:
            return
        try:
            entry = library.add(media, name)
        except LibraryError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f'Saved "{entry.name}" to your media library.')  # before the panel rebuilds
        new = media.model_copy(update={"name": entry.name, "library_id": entry.id})
        self.history().execute(SetMedia(new, media.model_copy(deep=True), "Save media to library"))
        self._merge_key = None

    def _update_library(self) -> None:
        library = self.library()
        media = self.document().media
        try:
            entry = library.replace(media.library_id, media)
        except LibraryError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f'Updated "{entry.name}" in your media library.')
        self.refresh()

    def _label_fields(self) -> None:
        media = self.document().media
        ui.label("Label").classes("ol-heading").mark("prop-kind")
        library = self.library()
        if library is not None:
            self._library_fields(library)
        kind = ui.select(MEDIA_KINDS, label="Media").props("dense").classes("w-full")
        self._field(
            kind.mark("media-kind"), self._media_value("kind"), lambda v: self._set_media(kind=v)
        )
        tape = media.kind == "tape"
        with ui.row().classes("w-full no-wrap gap-2"):
            self._media_number("Length" if tape else "Width", "width", minimum=0.01)
            self._media_number("Tape width" if tape else "Height", "height", minimum=0.01)
        with ui.row().classes("w-full no-wrap gap-2"):
            self._media_number("Corner radius", "corner_radius")
            if not tape:
                self._media_number("Columns", "columns", minimum=1, whole=True)
        if media.kind == "sheet":
            theme.section("Sheet")
            with ui.row().classes("w-full no-wrap gap-2"):
                self._page_number("Page width", "width")
                self._page_number("Page height", "height")
            with ui.row().classes("w-full no-wrap gap-2"):
                self._media_number("Rows", "rows", minimum=1, whole=True)
                ui.element("div").classes("flex-1")
        if media.kind == "sheet" or media.columns > 1:
            theme.section("Placement")
            with ui.row().classes("w-full no-wrap gap-2"):
                self._media_number("Left margin", "margin_left")
                self._media_number("Top margin", "margin_top")
            with ui.row().classes("w-full no-wrap gap-2"):
                self._media_number("Horizontal pitch", "pitch_x", minimum=0.01)
                self._media_number("Vertical pitch", "pitch_y", minimum=0.01)
            order = ui.select(SLOT_ORDERS, label="Slot order").props("dense").classes("w-full")
            self._field(
                order.mark("media-slot_order"),
                self._media_value("slot_order"),
                lambda v: self._set_media(slot_order=v),
            )
        theme.section("Document")
        self._include_fonts_fields()
        ui.label("Select an element to edit it.").classes("ol-note")

    def _include_fonts_fields(self) -> None:
        """The option to save the label's fonts in the file, and what it leaves out."""
        include = ui.checkbox("Include fonts in this file").props("dense").mark("include-fonts")
        self._field(
            include,
            lambda: self.document().include_fonts,
            lambda v: SetIncludeFonts(bool(v), self.document().include_fonts),
        )
        note = ui.label().classes("text-xs text-grey-8").mark("include-fonts-note")

        def show() -> None:
            document = self.document()
            lines = []
            if document.include_fonts:
                found = candidates(document, default_library())
                kept = [c.name for c in found if c.refusal is None]
                if kept:
                    lines.append(f"Saved in the file: {', '.join(kept)}.")
                lines += [f"Not saved: {c.name}, because {c.refusal}." for c in found if c.refusal]
                if not found:
                    lines.append(
                        "There are no fonts to save: the label uses only shipped or generic fonts."
                    )
            note.text = " ".join(lines)
            note.set_visibility(bool(lines))

        self._watchers.append(show)

    # ---- text

    def _style(self, name: str) -> Callable[[], Any]:
        return lambda: getattr(self.element().style, name)

    def _set_style(self, **changes: Any) -> Command:
        style = {**self.element().style.model_dump(), **changes}
        return self._set("Change text style", style=style)

    def _text_fields(self, element: TextElement) -> None:
        theme.section("Content")
        self._runs(element)
        overflow = ui.label().classes("text-xs text-brown-9").mark("text-overflow")

        def show_overflow() -> None:
            scene = self.scene()
            node = scene.find(element.id) if scene else None
            smallest = self.element().shrink_min
            overflow.text = (
                f"Text extends beyond this box even at {smallest:g} pt. Enlarge the box or "
                "lower the smallest size."
                if smallest is not None
                else "Text extends beyond this box. Enlarge it or reduce the font size."
            )
            overflow.set_visibility(bool(node and node.text_overflows))

        self._watchers.append(show_overflow)
        theme.section("Typography")

        if self._family_options is None:
            self._family_options = GENERIC_FAMILIES + self.families()
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            family = ui.select(self._family_options, with_input=True, new_value_mode="add-unique")
            family.props("aria-label=Font").classes("flex-1 min-w-0").mark("prop-family")
            size = ui.number(step=0.5, min=0.5, format="%.1f")
            size.props('aria-label=Size suffix="pt"').classes("w-20").mark("prop-font-size")
            self._field(size, self._style("size"), lambda v: self._set_style(size=v))

        def current_family() -> str:
            # A family that is not installed is not in the list: add it, so it shows.
            value = self.element().style.family
            if value not in family.options:
                family.set_options([*family.options, value])
            return value

        self._field(family, current_family, lambda v: self._set_style(family=v))
        note = ui.label().classes("text-xs text-red-9").mark("prop-family-missing")

        def show_missing() -> None:
            scene = self.scene()
            node = scene.find(element.id) if scene is not None else None
            missing = node.missing if node is not None else []
            note.text = " ".join(
                f'"{family}" is not installed. {used} is used instead.' for family, used in missing
            )
            note.set_visibility(bool(missing))

        self._watchers.append(show_missing)
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            bold = ui.checkbox("Bold").props("dense").mark("prop-bold")
            self._field(
                bold,
                lambda: self.element().style.weight >= 600,
                lambda v: self._set_style(weight=BOLD if v else REGULAR),
            )
            italic = ui.checkbox("Italic").props("dense").mark("prop-italic")
            self._field(italic, self._style("italic"), lambda v: self._set_style(italic=v))
            wrap = ui.checkbox("Wrap lines").props("dense").mark("prop-wrap")
            self._field(wrap, self._attr("wrap"), lambda v: self._set("Change wrapping", wrap=v))

        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            # ADR-0047: each record uses the largest size that fits, down to the smallest
            shrink = ui.checkbox("Shrink to fit").props("dense").mark("prop-shrink")
            shrink.tooltip("Each record uses the largest size that fits the box")
            self._field(
                shrink,
                lambda: self.element().shrink_min is not None,
                lambda v: self._set(
                    "Shrink to fit",
                    shrink_min=round(min(6.0, self.element().style.size / 2), 1) if v else None,
                ),
            )
            smallest = ui.number(step=0.5, min=0.5, format="%.1f")
            smallest.props('aria-label="Smallest size" prefix="min" suffix="pt"')
            smallest.classes("w-24").mark("prop-shrink-min").tooltip("Smallest size")
            self._field(
                smallest,
                self._attr("shrink_min"),
                lambda v: self._set("Smallest size", shrink_min=float(v) if v else None),
            )

            def show_smallest() -> None:
                smallest.set_visibility(self.element().shrink_min is not None)

            self._watchers.append(show_smallest)

        color = theme.color_control().mark("prop-color")
        self._field(color, self._style("color"), lambda v: self._set_style(color=v.lower()))

        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            align = ui.toggle({"left": "Left", "center": "Center", "right": "Right"}).mark(
                "prop-align"
            )
            self._field(align, self._attr("align"), lambda v: self._set("Align", align=v))
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            valign = ui.toggle({"top": "Top", "middle": "Middle", "bottom": "Bottom"}).mark(
                "prop-vertical-align"
            )
            self._field(
                valign,
                self._attr("vertical_align"),
                lambda v: self._set("Align", vertical_align=v),
            )

    def select_literal(self) -> None:
        """Select the placeholder once the new text box and its tab have mounted."""
        if self.container is not None:
            ui.run_javascript(
                f"""setTimeout(() => {{
                    const field = getHtmlElement({self.container.id})?.querySelector('textarea');
                    field?.focus();
                    field?.select();
                }})"""
            )

    def _text_box(self) -> Any:
        """The element whose runs are edited: for a table, the text of the chosen cell."""
        element = self.element()
        return self.table.text_box() if isinstance(element, TableElement) else element

    def _set_runs(self, label: str, runs: list[dict[str, Any]]) -> Command:
        if isinstance(self.element(), TableElement):
            return self.table.set_runs(label, runs)
        return self._set(label, runs=runs)

    def _runs(self, element: TextElement) -> None:
        """One row per run: literal text or a data field, with bold and italic."""
        variables = {v.id: v.name for v in self.document().variables}
        for index, run in enumerate(element.runs):
            with ui.row().classes("w-full no-wrap gap-1 items-center").mark(f"run-{index}"):
                if isinstance(run, VariableRun):
                    widget = theme.binding(variables)
                    get = lambda i=index: self._text_box().runs[i].variable  # noqa: E731
                    make = lambda v, i=index: self._set_run(i, variable=v)  # noqa: E731
                else:
                    widget = ui.textarea().props("autogrow rows=1 aria-label=Text placeholder=Text")
                    get = lambda i=index: self._text_box().runs[i].text  # noqa: E731
                    make = lambda v, i=index: self._set_run(i, text=v)  # noqa: E731
                widget.classes("flex-1 min-w-0").mark(f"run-{index}-value")
                self._field(widget, get, make)
                for name, icon in (("bold", "format_bold"), ("italic", "format_italic")):
                    self._run_toggle(index, name, icon)
                ui.button(
                    icon="close", on_click=lambda i=index: self._edit_runs("Delete text", i)
                ).props(
                    f'flat dense round size=sm aria-label="Remove text run {index + 1}"'
                ).tooltip("Remove").mark(f"run-{index}-remove")
        with ui.row().classes("gap-1"):
            ui.button(
                "Text", icon="add", on_click=lambda: self._edit_runs("Add text", None, "literal")
            ).props("flat dense no-caps size=sm").mark("add-text-run")
            field_button = (
                ui.button(
                    "Field",
                    icon="add",
                    on_click=lambda: self._edit_runs("Add field", None, "variable"),
                )
                .props("flat dense no-caps size=sm")
                .mark("add-field-run")
            )
            if not variables:
                field_button.disable()
                field_button.tooltip("The document has no data fields.")

    def _run_toggle(self, index: int, name: str, icon: str) -> None:
        def active() -> bool:
            element = self._text_box()
            run, base = element.runs[index], element.style
            override = run.style
            if name == "bold":
                weight = override.weight if override and override.weight else base.weight
                return weight >= 600
            return override.italic if override and override.italic is not None else base.italic

        def flip() -> None:
            element = self._text_box()
            base = element.style
            on = not active()
            if name == "bold":
                value = BOLD if on else REGULAR
                change = {"weight": None if value == base.weight else value}
            else:
                change = {"italic": None if on == base.italic else on}
            try:
                self.history().execute(self._set_run(index, style=change))
            except EditError as error:
                ui.notify(str(error), type="negative")

        button = ui.button(icon=icon, on_click=flip, color=None).props("flat dense round size=sm")
        button.props(f'aria-label="{name.capitalize()} for run {index + 1}"').tooltip(
            name.capitalize()
        )
        button.classes("ol-run-style").mark(f"run-{index}-{name}")
        self._fields.append((_ToggleProxy(button), active))

    def _set_run(self, index: int, **changes: Any) -> Command:
        runs = [r.model_dump() for r in self._text_box().runs]
        if "style" in changes:
            style = {**(runs[index]["style"] or {}), **changes.pop("style")}
            style = {k: v for k, v in style.items() if v is not None}
            runs[index]["style"] = style or None
        runs[index].update(changes)
        return self._set_runs("Edit text", runs)

    def _edit_runs(self, label: str, remove: int | None, add: str | None = None) -> None:
        element = self._text_box()
        if isinstance(element, TextElement):
            items, field = [r.model_dump() for r in element.runs], "runs"
        else:
            items, field = [p.model_dump() for p in element.data], "data"
        if remove is not None:
            del items[remove]
        if add == "literal":
            items.append({"type": "literal", "text": ""})
        elif add == "ai":
            items.append({"type": "ai", "ai": "01" if not items else "10"})
        elif add == "variable":
            items.append({"type": "variable", "variable": self.document().variables[0].id})
        try:
            if field == "runs":
                self.history().execute(self._set_runs(label, items))
            else:
                self.history().execute(self._set(label, data=items))
        except EditError as error:
            ui.notify(str(error), type="negative")

    # ---- barcode

    def _barcode_prints(self) -> str:
        """The module or narrow bar after rounding to the dots of the printer."""
        element, dpi = self.element(), self.dpi()
        if not isinstance(element, BarcodeElement) or not dpi:
            return ""
        printed = snap_module(element.module_size, dpi)
        what = "Narrow bar" if element.symbology in LINEAR else "Module"
        dots = round(printed * dpi / 25.4)
        unit = "dot" if dots == 1 else "dots"
        shown = self._text_unit()
        size = f"{shown.fixed(printed, 3)} {shown.suffix}"
        return f"{what} prints as {size} ({dots} {unit} at {dpi:g} dpi)"

    def _text_unit(self) -> Unit:
        """The unit for the size notes of a barcode: they give the dots as well."""
        unit = self.unit()
        return MM if unit.key == "dots" else unit

    def _barcode_size(self) -> str:
        scene = self.scene()
        node = scene.find(self.ids[0]) if scene and self.ids else None
        if node is None:
            return ""
        note = " (placeholder: the data cannot be encoded)" if node.error else ""
        unit = self._text_unit()
        size = f"{unit.fixed(node.width)} x {unit.fixed(node.height)} {unit.suffix}"
        return f"Size {size}, with quiet zone{note}"

    def _barcode_fields(self, element: BarcodeElement) -> None:
        ui.separator()
        symbology = ui.select(SYMBOLOGY_NAMES, label="Symbology").props("dense").classes("w-full")
        symbology.mark("prop-symbology")
        self._field(symbology, self._attr("symbology"), self._change_symbology)
        theme.section("Data")
        self._parts(element)
        linear = element.symbology in LINEAR
        with ui.row().classes("w-full no-wrap gap-2"):
            self._number(
                "Narrow bar" if linear else "Module",
                "module_size",
                step=0.05,
                decimals=3,
                minimum=0.01,
            )
            quiet = ui.number(
                "Extra quiet zone" if linear else "Quiet zone", step=1, min=0, max=100, format="%d"
            )
            quiet.props('dense suffix="modules"').classes("flex-1 min-w-0")
            quiet.mark("prop-quiet_zone")
            self._field(
                quiet,
                self._attr("quiet_zone"),
                lambda v: self._set("Change quiet zone", quiet_zone=int(v)),
            )
        if linear:
            with ui.row().classes("w-full no-wrap gap-2 items-center"):
                self._number("Bar height", "bar_height", step=1, decimals=2, minimum=0.1)
                shown = ui.checkbox("Text").props("dense").mark("prop-show_text")
                self._field(
                    shown,
                    self._attr("show_text"),
                    lambda v: self._set("Change barcode text", show_text=v),
                )
            if element.symbology in WIDE_BARS:
                ratio = ui.select(WIDE_RATIOS, label="Wide to narrow")
                ratio.props("dense").classes("w-full").mark("prop-wide_ratio")
                self._field(
                    ratio,
                    self._attr("wide_ratio"),
                    lambda v: self._set("Change bar ratio", wide_ratio=float(v)),
                )
        if element.symbology == "pdf417":
            columns = ui.number("Data columns", step=1, min=0, max=30, format="%d")
            columns.props('dense hint="0: automatic"').classes("w-full").mark("prop-data_columns")
            self._field(
                columns,
                self._attr("data_columns"),
                lambda v: self._set("Change data columns", data_columns=int(v)),
            )
        if element.symbology == "aztec":
            level = ui.select(AZTEC_ERROR_CORRECTION_NAMES, label="Error correction")
            level.props("dense").classes("w-full").mark("prop-error_correction")
            self._field(
                level,
                self._attr("error_correction"),
                lambda v: self._set("Change error correction", error_correction=v),
            )
        if element.symbology == "qr":
            level = ui.select(ERROR_CORRECTION_NAMES, label="Error correction")
            level.props("dense").classes("w-full").mark("prop-error_correction")
            self._field(
                level,
                self._attr("error_correction"),
                lambda v: self._set("Change error correction", error_correction=v),
            )
        elif element.symbology == "datamatrix":
            rect = ui.checkbox("Allow rectangular symbols").props("dense")
            rect.mark("prop-allow_rectangle")
            self._field(
                rect,
                self._attr("allow_rectangle"),
                lambda v: self._set("Change symbol shape", allow_rectangle=v),
            )

    # ---- images

    def _image_info(self, element: ImageElement) -> images.ImageInfo | None:
        data = self.assets().get(element.asset)
        try:
            return images.inspect(data) if data is not None else None
        except images.ImageError:
            return None

    def _image_fields(self, element: ImageElement) -> None:
        entry = next((a for a in self.document().assets if a.sha256 == element.asset), None)
        info = self._image_info(element)
        ui.label(entry.name if entry else "Missing image").classes("ol-heading").mark(
            "prop-image-name"
        )
        if info is None:
            ui.label("The image data is missing or cannot be read.").classes(
                "text-xs text-negative"
            )
            return
        size = (
            "SVG"
            if info.media_type == "image/svg+xml"
            else f"{info.width:g} \u00d7 {info.height:g} pixels"
        )
        ui.label(size).classes("ol-note").mark("prop-image-size")

        def restore() -> None:
            current = self.element()
            height = round(current.width / info.aspect, 4)
            try:
                self.history().execute(self._set("Restore aspect ratio", height=height))
            except EditError as error:
                ui.notify(str(error), type="negative")

        ui.button("Restore aspect ratio", icon="aspect_ratio", on_click=restore).props(
            "flat dense no-caps"
        ).mark("prop-image-aspect")

    # ---- shapes and lines

    def _number_field(
        self,
        label: str,
        marker: str,
        get: Callable[[], Any],
        make: Callable[[Any], Command],
        suffix: str = "mm",
        step: float = 0.1,
        decimals: int = 2,
        minimum: float | None = None,
        maximum: float | None = None,
    ) -> ui.number:
        if suffix == "mm":
            widget = self._length(label, get, make, step, decimals, minimum)
        else:
            widget = ui.number(label, step=step, min=minimum, max=maximum, format=f"%.{decimals}f")
            widget.props(f'suffix="{suffix}"')
            self._field(widget, get, make)
        return widget.props("dense").classes("flex-1 min-w-0").mark(marker)

    def _set_paint(self, part: str, label: str, **changes: Any) -> Command:
        """Change fields of the element's fill or stroke."""
        value = {**getattr(self.element(), part).model_dump(), **changes}
        return self._set(label, **{part: value})

    def _set_hatch(self, **changes: Any) -> Command:
        fill = self.element().fill.model_dump()
        fill["hatch"] = {**fill["hatch"], **changes}
        return self._set("Change fill", fill=fill)

    def _paint(self, part: str, name: str) -> Callable[[], Any]:
        return lambda: getattr(getattr(self.element(), part), name)

    def _percent(self, part: str) -> ui.number:
        return self._number_field(
            "Opacity",
            f"prop-{part}-opacity",
            lambda: round(getattr(self.element(), part).opacity * 100),
            lambda v: self._set_paint(part, f"Change {part}", opacity=round(v / 100, 4)),
            suffix="%",
            step=5,
            decimals=0,
            minimum=0,
            maximum=100,
        )

    def _color(self, part: str) -> None:
        color = theme.color_control()
        color.mark(f"prop-{part}-color")
        self._field(
            color,
            self._paint(part, "color"),
            lambda v: self._set_paint(part, f"Change {part}", color=v.lower()),
        )

    def _shape_fields(self, element: ShapeElement) -> None:
        if element.shape == "rectangle":
            self._number("Corner radius", "corner_radius", minimum=0)
        elif element.shape == "polygon":
            sides = ui.number("Sides", step=1, min=3, max=12, format="%d")
            sides.props("dense").classes("w-full").mark("prop-sides")
            self._field(
                sides, self._attr("sides"), lambda v: self._set("Change sides", sides=int(v))
            )

        theme.section("Fill")
        kind = ui.toggle({"none": "None", "solid": "Solid", "hatch": "Hatch"})
        kind.mark("prop-fill-kind")
        self._field(
            kind,
            self._paint("fill", "kind"),
            lambda v: self._set_paint("fill", "Change fill", kind=v),
        )
        if element.fill.kind != "none":
            self._color("fill")
            self._percent("fill")
        if element.fill.kind == "hatch":
            pattern = ui.toggle({"lines": "Lines", "cross": "Cross", "dots": "Dots"})
            pattern.mark("prop-hatch-pattern")
            self._field(
                pattern,
                lambda: self.element().fill.hatch.pattern,
                lambda v: self._set_hatch(pattern=v),
            )
            with ui.row().classes("w-full no-wrap gap-2"):
                hatch = lambda name: lambda: getattr(self.element().fill.hatch, name)  # noqa: E731
                self._number_field(
                    "Spacing",
                    "prop-hatch-spacing",
                    hatch("spacing"),
                    lambda v: self._set_hatch(spacing=v),
                    minimum=0.2,
                )
                self._number_field(
                    "Dot size" if element.fill.hatch.pattern == "dots" else "Line width",
                    "prop-hatch-width",
                    hatch("width"),
                    lambda v: self._set_hatch(width=v),
                    step=0.05,
                    minimum=0.01,
                )
            if element.fill.hatch.pattern != "dots":
                self._number_field(
                    "Angle",
                    "prop-hatch-angle",
                    hatch("angle"),
                    lambda v: self._set_hatch(angle=v),
                    suffix="°",
                    step=15,
                    decimals=0,
                )
        self._stroke_fields("Outline")

    def _stroke_fields(self, title: str) -> None:
        theme.section(title)
        with ui.row().classes("w-full no-wrap gap-2"):
            self._number_field(
                "Width",
                "prop-stroke-width",
                self._paint("stroke", "width"),
                lambda v: self._set_paint("stroke", "Change outline", width=v),
                step=0.05,
                minimum=0,
            )
            self._percent("stroke")
        self._color("stroke")
        pattern = ui.toggle({"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"})
        pattern.mark("prop-stroke-pattern")
        self._field(
            pattern,
            self._paint("stroke", "pattern"),
            lambda v: self._set_paint("stroke", "Change outline", pattern=v),
        )

    def _line_end(self) -> tuple[float, float]:
        line = self.element()
        angle = math.radians(line.rotation)
        cos, sin = math.cos(angle), math.sin(angle)
        return line.x + line.dx * cos - line.dy * sin, line.y + line.dx * sin + line.dy * cos

    def _move_line_point(self, which: str, axis: int, value: float) -> Command:
        """Move the start or end point in the parent's coordinates. The other stays."""
        line = self.element()
        start, end = [line.x, line.y], list(self._line_end())
        (start if which == "start" else end)[axis] = value
        angle = math.radians(line.rotation)
        cos, sin = math.cos(angle), math.sin(angle)
        vx, vy = end[0] - start[0], end[1] - start[1]
        return self._set(
            "Move end point",
            x=round(start[0], 4),
            y=round(start[1], 4),
            dx=round(vx * cos + vy * sin, 4),
            dy=round(-vx * sin + vy * cos, 4),
        )

    def _line_points(self) -> None:
        for which, title in (("start", "Start"), ("end", "End")):
            with ui.row().classes("w-full no-wrap gap-2"):
                for axis, name in enumerate("XY"):

                    def get(which: str = which, axis: int = axis) -> float:
                        line = self.element()
                        return round(
                            ([line.x, line.y] if which == "start" else self._line_end())[axis], 4
                        )

                    self._number_field(
                        f"{title} {name}",
                        f"prop-{which}-{name.lower()}",
                        get,
                        lambda v, which=which, axis=axis: self._move_line_point(which, axis, v),
                    )

    def _line_fields(self) -> None:
        self._stroke_fields("Stroke")
        theme.section("Arrowheads")
        with ui.row().classes("w-full no-wrap gap-2 items-center"):
            for name, text in (("start_arrow", "Start"), ("end_arrow", "End")):
                box = ui.checkbox(text).props("dense").mark(f"prop-{name}")
                self._field(
                    box,
                    self._attr(name),
                    lambda v, name=name: self._set("Change arrowheads", **{name: v}),
                )
            self._number("Size", "arrow_size", step=0.5, minimum=0.1)

    def _parts(self, element: BarcodeElement) -> None:
        variables = {v.id: v.name for v in self.document().variables}
        for index, part in enumerate(element.data):
            with ui.row().classes("w-full no-wrap gap-1 items-center").mark(f"part-{index}"):
                if isinstance(part, VariablePart):
                    widget = theme.binding(variables)
                    get = lambda i=index: self.element().data[i].variable  # noqa: E731
                    make = lambda v, i=index: self._set_part(i, variable=v)  # noqa: E731
                elif isinstance(part, AiPart):
                    names = {ai: f"({ai}) {gs1.NAMED[ai].name}" for ai in gs1.NAMED}
                    if part.ai not in names:
                        names[part.ai] = gs1.name(part.ai)
                    widget = ui.select(
                        names, label="AI", with_input=True, new_value_mode="add-unique"
                    ).props("dense")
                    get = lambda i=index: self.element().data[i].ai  # noqa: E731
                    make = lambda v, i=index: self._set_part(i, ai=str(v))  # noqa: E731
                else:
                    widget = ui.input().props("aria-label=Text placeholder=Text")
                    get = lambda i=index: self.element().data[i].text  # noqa: E731
                    make = lambda v, i=index: self._set_part(i, text=v)  # noqa: E731
                widget.classes("flex-1 min-w-0").mark(f"part-{index}-value")
                self._field(widget, get, make)
                ui.button(
                    icon="close", on_click=lambda i=index: self._edit_runs("Delete data", i)
                ).props(
                    f'flat dense round size=sm aria-label="Remove barcode part {index + 1}"'
                ).tooltip("Remove").mark(f"part-{index}-remove")
        with ui.row().classes("gap-1"):
            ui.button(
                "Text", icon="add", on_click=lambda: self._edit_runs("Add data", None, "literal")
            ).props("flat dense no-caps size=sm").mark("add-text-part")
            field_button = (
                ui.button(
                    "Field",
                    icon="add",
                    on_click=lambda: self._edit_runs("Add field", None, "variable"),
                )
                .props("flat dense no-caps size=sm")
                .mark("add-field-part")
            )
            if not variables:
                field_button.disable()
                field_button.tooltip("The document has no data fields.")
            if element.symbology in GS1:
                ui.button(
                    "AI", icon="add", on_click=lambda: self._edit_runs("Add AI", None, "ai")
                ).props("flat dense no-caps size=sm").tooltip(
                    "Add a GS1 application identifier. The parts after it are its value."
                ).mark("add-ai-part")

    def _set_part(self, index: int, **changes: Any) -> Command:
        data = [p.model_dump() for p in self.element().data]
        data[index].update(changes)
        return self._set("Edit data", data=data)


def _now() -> float:
    return time.monotonic()


class TypingBurst:
    """Decides whether a text change continues the current typing burst (ADR-0018).

    A burst is one kind of edit (typing or deleting) at a continuing caret position, in
    one field, with pauses shorter than `PAUSE` seconds. A caret move shows as an edit at
    another position; replacing a selection always starts a new burst.
    """

    PAUSE = 1.0

    def __init__(self) -> None:
        self.end()

    def end(self) -> None:
        self._field: int | None = None
        self._kind: str | None = None
        self._caret = -1
        self._time = 0.0

    def continues(self, field: int, old: str, new: str, now: float) -> bool:
        start = 0
        while start < min(len(old), len(new)) and old[start] == new[start]:
            start += 1
        tail = 0
        while (
            tail < min(len(old), len(new)) - start
            and old[len(old) - 1 - tail] == new[len(new) - 1 - tail]
        ):
            tail += 1
        removed = old[start : len(old) - tail]
        inserted = new[start : len(new) - tail]
        if inserted and not removed:
            kind, at, caret = "type", start, start + len(inserted)
        elif removed and not inserted:
            # Backspace removes just before the caret; Delete just after it.
            kind, caret = "delete", start
            at = start if self._caret == start else start + len(removed)
        else:
            kind, at, caret = "replace", -2, start + len(inserted)
        result = (
            kind != "replace"
            and field == self._field
            and kind == self._kind
            and at == self._caret
            and now - self._time < self.PAUSE
        )
        self._field, self._kind, self._caret, self._time = field, kind, caret, now
        return result


class _ToggleProxy:
    """Lets `_sync` drive a toggle button's look like a value."""

    def __init__(self, button: ui.button) -> None:
        self.button = button
        self._value: bool | None = None

    @property
    def value(self) -> bool | None:
        return self._value

    @value.setter
    def value(self, on: bool) -> None:
        self._value = on
        self.button.props["aria-pressed"] = str(on).lower()


class _TextProxy:
    """Lets `_sync` set the text of a label like a value."""

    def __init__(self, label: ui.label) -> None:
        self.label = label

    @property
    def value(self) -> str:
        return self.label.text

    @value.setter
    def value(self, text: str) -> None:
        self.label.text = text
