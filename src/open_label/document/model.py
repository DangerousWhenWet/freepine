"""The label document model (ADR-0015, format version 1).

Units: millimetres for lengths, degrees for angles, points for font sizes.
Geometry is parent-relative. An element's transform maps its local coordinates to its
parent: translate by (x, y), then rotate by `rotation` degrees clockwise about the local
origin, which is the element's top-left corner. Groups have no size and no scale (ADR-0013).

The model holds no canvas objects, OS handles or live connections.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMAT = "open-label"
FORMAT_VERSION = 1  # until the first release (ADR-0016)

Mm = Annotated[float, Field(allow_inf_nan=False)]
PositiveMm = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegativeMm = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Degrees = Annotated[float, Field(allow_inf_nan=False)]
Points = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")]
Weight = Annotated[int, Field(ge=1, le=1000)]
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Opacity = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]

ASSET_TYPES: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/svg+xml": "svg",
    "font/ttf": "ttf",
    "font/otf": "otf",
}


def new_id() -> str:
    """Return a new random element, variable or source ID."""
    return secrets.token_hex(6)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- data


class CsvSource(Model):
    """A CSV file. The path is relative to the document when possible."""

    type: Literal["csv"] = "csv"
    id: Id = Field(default_factory=new_id)
    name: str
    path: str
    absolute_path: str | None = None
    encoding: str = "utf-8"
    delimiter: Annotated[str, Field(min_length=1, max_length=1)] = ","
    has_header: bool = True


SQL_DRIVERS = ("sqlite", "postgresql", "mysql", "odbc")
ROW_LIMITS = (100, 1000, 10000, 100000)


class SqlParameter(Model):
    """A named query parameter, written `:name` in the query (ADR-0028)."""

    name: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    value: str = ""


class SqlSource(Model):
    """A SQL query (ADR-0028). The password is never stored here: it is in the system
    keyring. A SQLite path is relative to the document when possible."""

    type: Literal["sql"] = "sql"
    id: Id = Field(default_factory=new_id)
    name: str
    driver: Literal["sqlite", "postgresql", "mysql", "odbc"]
    path: str | None = None  # SQLite
    absolute_path: str | None = None
    host: str | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    database: str | None = None
    user: str | None = None
    odbc_driver: str | None = None  # ODBC: the driver name; without a server, `database` is a DSN
    options: str | None = None  # ODBC: more `key=value;` pairs for the connection string
    query: str
    parameters: list[SqlParameter] = Field(default_factory=list)
    row_limit: Literal[100, 1000, 10000, 100000] = 10000

    @model_validator(mode="after")
    def _sqlite_needs_a_path(self) -> SqlSource:
        if (self.driver == "sqlite") != (self.path is not None):
            raise ValueError("a SQLite source has a path, and only a SQLite source")
        names = [p.name for p in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError("parameter names must be unique")
        return self


Source = Annotated[CsvSource | SqlSource, Field(discriminator="type")]


MAX_COUNTER = 10**15  # whole numbers stay exact in JSON readers that use doubles


class Counter(Model):
    """A number that goes up by `step` for each record that prints (ADR-0026)."""

    start: Annotated[int, Field(ge=0, le=MAX_COUNTER)] = 1
    step: Annotated[int, Field(ge=1, le=MAX_COUNTER)] = 1
    digits: Annotated[int, Field(ge=1, le=16)] = 1  # zero padded to this many digits
    next: Annotated[int, Field(ge=0, le=MAX_COUNTER)] = 1  # the number of the next label

    def text(self, number: int) -> str:
        return str(number).zfill(self.digits)


class TextFormat(Model):
    """Letter case of a value (ADR-0027)."""

    kind: Literal["text"] = "text"
    case: Literal["as_is", "upper", "lower"] = "as_is"


class NumberFormat(Model):
    """Decimal places and a thousands separator (ADR-0027). The decimal mark is `,` when
    the thousands separator is `.`, and `.` otherwise."""

    kind: Literal["number"] = "number"
    decimals: Annotated[int, Field(ge=0, le=6)] = 0
    thousands: Literal["", ",", ".", " "] = ""


DATE_PATTERNS = {"yyyy-mm-dd": "%Y-%m-%d", "dd.mm.yyyy": "%d.%m.%Y", "mm/dd/yyyy": "%m/%d/%Y"}


class DateFormat(Model):
    """A date preset for ISO dates in the data (ADR-0027)."""

    kind: Literal["date"] = "date"
    pattern: Literal["yyyy-mm-dd", "dd.mm.yyyy", "mm/dd/yyyy"] = "yyyy-mm-dd"


ValueFormat = Annotated[TextFormat | NumberFormat | DateFormat, Field(discriminator="kind")]


class Variable(Model):
    """A named value: bound to a source column, a counter, or a fixed value."""

    id: Id = Field(default_factory=new_id)
    name: Annotated[str, Field(min_length=1)]
    source: Id | None = None
    column: str | None = None
    provisional: str = ""
    counter: Counter | None = None
    format: ValueFormat | None = None  # not for counters: they have `digits`
    clock: Literal["date", "time"] | None = None  # the time the job is made (ADR-0027)

    @model_validator(mode="after")
    def _column_needs_source(self) -> Variable:
        if (self.source is None) != (self.column is None):
            raise ValueError("source and column must be set together")
        if self.counter is not None and self.source is not None:
            raise ValueError("a counter has no source")
        if self.counter is not None and self.format is not None:
            raise ValueError("a counter has no format")
        if self.clock is not None:
            if self.source is not None or self.counter is not None:
                raise ValueError("a print date or time has no source and is not a counter")
            if self.format is not None and not (
                self.clock == "date" and isinstance(self.format, DateFormat)
            ):
                raise ValueError("only a print date has a format, and only a date format")
        return self


# ---------------------------------------------------------------- text


class TextStyle(Model):
    """The base character style of a text element."""

    family: Annotated[str, Field(min_length=1)] = "Noto Sans"  # shipped (ADR-0024)
    size: Points = 10.0
    weight: Weight = 400
    italic: bool = False
    color: Color = "#000000"


class StyleOverride(Model):
    """Per-run changes to the element style. A missing field inherits."""

    family: Annotated[str, Field(min_length=1)] | None = None
    size: Points | None = None
    weight: Weight | None = None
    italic: bool | None = None
    color: Color | None = None


class LiteralRun(Model):
    type: Literal["literal"] = "literal"
    text: str
    style: StyleOverride | None = None


class VariableRun(Model):
    """A reference to a variable. It shows the variable's current value."""

    type: Literal["variable"] = "variable"
    variable: Id
    style: StyleOverride | None = None


Run = Annotated[LiteralRun | VariableRun, Field(discriminator="type")]


class LiteralPart(Model):
    type: Literal["literal"] = "literal"
    text: str


class VariablePart(Model):
    type: Literal["variable"] = "variable"
    variable: Id


class AiPart(Model):
    """Starts a GS1 element string: the parts after it, up to the next AI part, are its
    value (ADR-0029). Only GS1 symbologies use it."""

    type: Literal["ai"] = "ai"
    ai: Annotated[str, Field(pattern=r"^\d{2,4}$")]


Part = Annotated[LiteralPart | VariablePart | AiPart, Field(discriminator="type")]


# ---------------------------------------------------------------- elements


class ElementBase(Model):
    type: str
    id: Id = Field(default_factory=new_id)
    name: str | None = None
    x: Mm = 0.0
    y: Mm = 0.0
    rotation: Degrees = 0.0


class TextElement(ElementBase):
    """A text box. Runs share baselines and wrap together."""

    type: Literal["text"] = "text"
    width: PositiveMm
    height: PositiveMm
    style: TextStyle = Field(default_factory=TextStyle)
    align: Literal["left", "center", "right"] = "left"
    vertical_align: Literal["top", "middle", "bottom"] = "top"
    wrap: bool = True
    runs: list[Run] = Field(default_factory=list)


class BarcodeElement(ElementBase):
    """A barcode. Its size follows from the data, the module size and the quiet zone.

    The element box includes the quiet zone. Symbology options apply only to their
    symbology: `error_correction` to QR Code and Aztec, `allow_rectangle` to Data Matrix,
    `data_columns` to PDF417,
    `bar_height` and `show_text` to 1D symbols, `wide_ratio` to Code 39 and ITF-14.
    For 1D symbols, `module_size` is the narrow bar, and the quiet zones of the standard
    are always included: `quiet_zone` adds to them (ADR-0029).
    """

    type: Literal["barcode"] = "barcode"
    symbology: Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
    data: list[Part] = Field(default_factory=list)
    module_size: PositiveMm = 0.5
    quiet_zone: Annotated[int, Field(ge=0, le=100)] = 4  # modules
    error_correction: Literal["L", "M", "Q", "H"] = "M"
    allow_rectangle: bool = False
    bar_height: PositiveMm = 10.0
    show_text: bool = True
    wide_ratio: Annotated[float, Field(ge=2.0, le=3.0)] = 3.0
    data_columns: Annotated[int, Field(ge=0, le=30)] = 0  # PDF417; 0: automatic


class ImageElement(ElementBase):
    """A raster or SVG image stored as an asset."""

    type: Literal["image"] = "image"
    width: PositiveMm
    height: PositiveMm
    asset: Sha256


class Hatch(Model):
    """A vector fill pattern, anchored at the element's origin (ADR-0019).

    `lines` and `cross` use `angle` (degrees clockwise from the x axis); `cross` adds the
    lines at a right angle. `spacing` is the distance between lines or dot centres;
    `width` is the line width or the dot diameter.
    """

    pattern: Literal["lines", "cross", "dots"] = "lines"
    angle: Degrees = 45.0
    spacing: Annotated[float, Field(ge=0.2, le=100, allow_inf_nan=False)] = 1.0
    width: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] = 0.2


class Fill(Model):
    kind: Literal["none", "solid", "hatch"] = "none"
    color: Color = "#000000"
    opacity: Opacity = 1.0
    hatch: Hatch = Field(default_factory=Hatch)


class Stroke(Model):
    """A shape's outline. A width of 0 draws no outline."""

    width: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0.3
    color: Color = "#000000"
    opacity: Opacity = 1.0
    pattern: Literal["solid", "dashed", "dotted"] = "solid"


class ShapeElement(ElementBase):
    """A closed shape that fits its box. The stroke lies inside the box (ADR-0019).

    `corner_radius` applies to rectangles, `sides` to regular polygons.
    """

    type: Literal["shape"] = "shape"
    shape: Literal["rectangle", "ellipse", "polygon"]
    width: PositiveMm
    height: PositiveMm
    corner_radius: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.0
    sides: Annotated[int, Field(ge=3, le=12)] = 6
    fill: Fill = Field(default_factory=Fill)
    stroke: Stroke = Field(default_factory=Stroke)


class LineElement(ElementBase):
    """A line from the element origin (x, y) to (dx, dy) in its local coordinates.

    The stroke is centred on the line. Arrowheads are `arrow_size` long and as wide.
    """

    type: Literal["line"] = "line"
    dx: Mm = 10.0
    dy: Mm = 0.0
    stroke: Stroke = Field(default_factory=Stroke)
    start_arrow: bool = False
    end_arrow: bool = False
    arrow_size: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] = 2.0


class GroupElement(ElementBase):
    """Children in stacking order, back to front."""

    type: Literal["group"] = "group"
    children: list[Element] = Field(default_factory=list)


Element = Annotated[
    TextElement | BarcodeElement | ImageElement | ShapeElement | LineElement | GroupElement,
    Field(discriminator="type"),
]
GroupElement.model_rebuild()


# ---------------------------------------------------------------- document


class PageSize(Model):
    width: PositiveMm
    height: PositiveMm


FIT = 1e-6  # mm of rounding allowed when a sheet layout is checked against its page


class Media(Model):
    """The label stock a design is printed on: a grid of label slots (ADR-0017).

    `width` and `height` are the size of one label, which is the size of the design.
    Tape: `height` is the tape width and `width` is the label length along the tape.
    Placement uses the left and top margins and the pitch (label size plus gap).
    """

    name: str = ""
    library_id: str | None = None  # the library entry this copy came from
    kind: Literal["tape", "roll", "sheet"] = "roll"
    width: PositiveMm
    height: PositiveMm
    corner_radius: NonNegativeMm = 0.0
    columns: Annotated[int, Field(ge=1, le=100)] = 1
    rows: Annotated[int, Field(ge=1, le=1000)] | None = None  # sheets only
    page: PageSize | None = None  # sheets only
    margin_left: NonNegativeMm = 0.0
    margin_top: NonNegativeMm = 0.0
    pitch_x: PositiveMm | None = None  # default: the label width
    pitch_y: PositiveMm | None = None  # default: the label height
    slot_order: Literal["rows", "columns"] = "rows"

    @model_validator(mode="after")
    def _check(self) -> Media:
        if self.pitch_x is None:
            self.pitch_x = self.width
        if self.pitch_y is None:
            self.pitch_y = self.height
        if self.corner_radius > min(self.width, self.height) / 2:
            raise ValueError("The corner radius is more than half the label size.")
        if self.pitch_x < self.width - FIT or self.pitch_y < self.height - FIT:
            raise ValueError("The pitch is less than the label size: labels would overlap.")
        if self.kind == "sheet":
            if self.rows is None or self.page is None:
                raise ValueError("A sheet needs a page size and a number of rows.")
            right = self.margin_left + (self.columns - 1) * self.pitch_x + self.width
            bottom = self.margin_top + (self.rows - 1) * self.pitch_y + self.height
            if right > self.page.width + FIT or bottom > self.page.height + FIT:
                raise ValueError("The labels do not fit on the page.")
        else:
            if self.rows is not None or self.page is not None:
                raise ValueError(f"A {self.kind} has no page size or rows.")
            if self.kind == "tape" and self.columns != 1:
                raise ValueError("Tape has one column.")
        return self


class Asset(Model):
    """An asset stored in the document file as `assets/<sha256>.<ext>`."""

    sha256: Sha256
    media_type: Literal["image/png", "image/jpeg", "image/svg+xml", "font/ttf", "font/otf"]
    name: str

    @property
    def entry_name(self) -> str:
        return f"assets/{self.sha256}.{ASSET_TYPES[self.media_type]}"


class Axis(Model):
    """One axis of a variable font's design position, for example ("wght", 700)."""

    tag: Annotated[str, Field(pattern=r"^[\x20-\x7e]{4}$")]
    value: float


class IncludedFont(Model):
    """A font face stored in the file (ADR-0024). It is used when the family is not
    installed."""

    family: Annotated[str, Field(min_length=1)]
    weight: Weight
    italic: bool
    asset: Sha256  # a font/ttf or font/otf entry in `assets`
    variation: list[Axis] = Field(default_factory=list)  # empty for a static font


class Guides(Model):
    """Editor guide lines in mm from the label's top-left corner. Not printed."""

    vertical: list[Mm] = Field(default_factory=list)  # x positions
    horizontal: list[Mm] = Field(default_factory=list)  # y positions


class LabelDocument(Model):
    """One label design (ADR-0001)."""

    format: Literal["open-label"] = FORMAT
    format_version: Literal[1] = FORMAT_VERSION
    media: Media
    sources: list[Source] = Field(default_factory=list)
    variables: list[Variable] = Field(default_factory=list)
    elements: list[Element] = Field(default_factory=list)
    assets: list[Asset] = Field(default_factory=list)
    guides: Guides = Field(default_factory=Guides)
    include_fonts: bool = False  # save the faces the label uses in the file (ADR-0024)
    fonts: list[IncludedFont] = Field(default_factory=list)

    def walk(self) -> Iterator[ElementBase]:
        """Yield every element, depth first, in stacking order."""

        def visit(elements: list) -> Iterator[ElementBase]:
            for element in elements:
                yield element
                if isinstance(element, GroupElement):
                    yield from visit(element.children)

        return visit(self.elements)

    def find(self, element_id: str) -> ElementBase | None:
        return next((e for e in self.walk() if e.id == element_id), None)

    def check(self) -> None:
        """Check references and ID uniqueness. Raise ValueError on the first problem."""
        seen: set[str] = set()
        ids = [s.id for s in self.sources] + [v.id for v in self.variables]
        ids += [e.id for e in self.walk()]
        for item_id in ids:
            if item_id in seen:
                raise ValueError(f"duplicate ID {item_id!r}")
            seen.add(item_id)

        source_ids = {s.id for s in self.sources}
        for variable in self.variables:
            if variable.source is not None and variable.source not in source_ids:
                raise ValueError(
                    f"variable {variable.name!r} refers to unknown source {variable.source!r}"
                )

        hashes = [a.sha256 for a in self.assets]
        if len(set(hashes)) != len(hashes):
            raise ValueError("an asset is listed twice")
        font_assets = {a.sha256 for a in self.assets if a.media_type.startswith("font/")}
        for font in self.fonts:
            if font.asset not in font_assets:
                raise ValueError(f"included font {font.family!r} refers to an unlisted font asset")

        variable_ids = {v.id for v in self.variables}
        for element in self.walk():
            refs: list[str] = []
            if isinstance(element, TextElement):
                refs = [r.variable for r in element.runs if isinstance(r, VariableRun)]
            elif isinstance(element, BarcodeElement):
                refs = [p.variable for p in element.data if isinstance(p, VariablePart)]
            elif isinstance(element, ImageElement) and element.asset not in hashes:
                raise ValueError(f"element {element.id!r} refers to an unlisted asset")
            for ref in refs:
                if ref not in variable_ids:
                    raise ValueError(f"element {element.id!r} refers to unknown variable {ref!r}")

    @model_validator(mode="after")
    def _check(self) -> LabelDocument:
        self.check()
        return self
