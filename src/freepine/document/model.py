"""The label document model (ADR-0015, format version 1).

Units: millimetres for lengths, degrees for angles, points for font sizes.
Geometry is parent-relative. An element's transform maps its local coordinates to its
parent: translate by (x, y), then rotate by `rotation` degrees clockwise about the local
origin, which is the element's top-left corner. Groups have no size and no scale (ADR-0013).

The model holds no canvas objects, OS handles or live connections.
"""

from __future__ import annotations

import re
import secrets
import uuid
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from freepine.expressions import EvaluationError, format_date, unique_names

FORMAT = "freepine"
FORMAT_VERSION = 1  # until 1.0.0 (ADR-0051)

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


Uuid = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
]


def new_document_id() -> str:
    """A random UUID for a new label (ADR-0036)."""
    return str(uuid.uuid4())


def new_id() -> str:
    """Return a new random element, variable or source ID."""
    return secrets.token_hex(6)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- data


class Lookup(Model):
    """A lookup source gives one row per record: the row whose `key_column` equals the
    value of the field `key_field` (ADR-0037). A source without a lookup drives the
    records. A lookup without its key is incomplete: the label does not print."""

    key_column: str | None = None
    key_field: Id | None = None
    ignore_case: bool = False

    @property
    def complete(self) -> bool:
        return self.key_column is not None and self.key_field is not None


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
    lookup: Lookup | None = None  # None: the driving source


class XlsxSource(Model):
    """A sheet of an Excel file (ADR-0052). The path is as for a CSV file."""

    type: Literal["xlsx"] = "xlsx"
    id: Id = Field(default_factory=new_id)
    name: str
    path: str
    absolute_path: str | None = None
    sheet: Annotated[str, Field(min_length=1)]
    has_header: bool = True
    lookup: Lookup | None = None  # None: the driving source


SQL_DRIVERS = ("sqlite", "postgresql", "mysql", "odbc")
ROW_LIMITS = (100, 1000, 10000, 100000)


class SqlParameter(Model):
    """A named query parameter, written `:name` in the query (ADR-0028)."""

    name: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    value: str = ""
    # The value comes from this field instead (ADR-0037): a prompted field for a driving
    # source, or a field of the driving source for a lookup. It is always passed as a
    # parameter, never put into the query text.
    field: Id | None = None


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
    # PostgreSQL and MySQL (ADR-0053). None: encrypted when the server offers it
    encryption: Literal["off", "required", "verified"] | None = None
    query: str
    parameters: list[SqlParameter] = Field(default_factory=list)
    row_limit: Literal[100, 1000, 10000, 100000] = 10000
    lookup: Lookup | None = None  # None: the driving source

    @model_validator(mode="after")
    def _sqlite_needs_a_path(self) -> SqlSource:
        if (self.driver == "sqlite") != (self.path is not None):
            raise ValueError("a SQLite source has a path, and only a SQLite source")
        if self.encryption is not None and self.driver not in ("postgresql", "mysql"):
            raise ValueError("only a PostgreSQL or MySQL source has an encryption setting")
        names = [p.name for p in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError("parameter names must be unique")
        return self


Source = Annotated[CsvSource | XlsxSource | SqlSource, Field(discriminator="type")]


def field_parameters(source: Source) -> list[SqlParameter]:
    """The SQL parameters that take a field's value (ADR-0037)."""
    return [p for p in getattr(source, "parameters", []) if p.field is not None]


def joins(source: Source) -> bool:
    """A lookup source that can find rows: it has a key column and a key field, or its
    query takes field values, so that it runs for each record (ADR-0037)."""
    lookup = source.lookup
    return lookup is not None and (lookup.complete or bool(field_parameters(source)))


def field_inputs(field_ids: Iterable[str], fields: dict) -> set[str]:
    """These fields and every field that their expressions use, through computed fields
    (ADR-0040). Unknown IDs are kept; a cycle ends."""
    found: set[str] = set()
    waiting = list(field_ids)
    while waiting:
        field_id = waiting.pop()
        if field_id in found:
            continue
        found.add(field_id)
        variable = fields.get(field_id)
        if variable is not None and variable.expression is not None:
            waiting.extend(variable.expression.refs.values())
    return found


def source_needs(source: Source, fields: dict) -> list[str]:
    """The sources whose values a lookup needs first: the source of its key field and of
    the fields its parameters take (ADR-0037), also through computed fields (ADR-0040)."""
    used = [source.lookup.key_field] if source.lookup and source.lookup.key_field else []
    used += [p.field for p in getattr(source, "parameters", []) if p.field]
    reached = field_inputs(used, fields)
    return [fields[f].source for f in reached if f in fields and fields[f].source is not None]


MAX_COUNTER = 10**15  # whole numbers stay exact in JSON readers that use doubles


class Counter(Model):
    """A number that goes up by `step` for each record that prints (ADR-0026)."""

    start: Annotated[int, Field(ge=0, le=MAX_COUNTER)] = 1
    step: Annotated[int, Field(ge=1, le=MAX_COUNTER)] = 1
    digits: Annotated[int, Field(ge=1, le=16)] = 1  # zero padded to this many digits
    # Before ADR-0036 the label kept the number of the next label. A file that still has
    # it: the value becomes a `next` event when the label's state file is made. It is
    # left out at the next save after that.
    next: Annotated[int, Field(ge=0, le=MAX_COUNTER)] | None = None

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


DATE_PATTERNS = {
    "yyyy-mm-dd": "%Y-%m-%d",
    "dd.mm.yyyy": "%d.%m.%Y",
    "mm/dd/yyyy": "%m/%d/%Y",
    "dd/mm/yyyy": "%d/%m/%Y",
    "dd mmm yyyy": "%d %b %Y",
}
MAX_DATE_PATTERN = 100


class DateFormat(Model):
    """A date format for ISO dates in the data (ADR-0027) and Excel dates (ADR-0052).
    `pattern`: a preset, or a pattern with the codes of format_date, such as "%d %b %Y"."""

    kind: Literal["date"] = "date"
    pattern: Annotated[str, Field(max_length=MAX_DATE_PATTERN)] = "yyyy-mm-dd"

    @field_validator("pattern")
    @classmethod
    def _known(cls, pattern: str) -> str:
        if pattern not in DATE_PATTERNS:
            if "%" not in pattern:
                raise ValueError("A date pattern needs a code such as %Y, %m or %d.")
            try:
                format_date(datetime(2026, 12, 18), pattern)
            except EvaluationError as error:
                raise ValueError(str(error).removeprefix("format_date: ")) from error
        return pattern

    @property
    def codes(self) -> str:
        """The pattern with the codes of format_date."""
        return DATE_PATTERNS.get(self.pattern, self.pattern)


ValueFormat = Annotated[TextFormat | NumberFormat | DateFormat, Field(discriminator="kind")]


class Expression(Model):
    """An expression (ADR-0040): its text and the field IDs of the names that it uses. The
    IDs decide: a name that no longer matches its ID is rewritten, not followed."""

    text: Annotated[str, Field(max_length=2000)]
    refs: dict[str, Id] = Field(default_factory=dict)


class Choice(Model):
    """One value of a `choice` input, with an optional caption."""

    value: str
    caption: str = ""


INPUTS = ("text", "number", "date", "choice", "checkbox")
MAX_TEXT_INPUT = 1000


def _limit(kind: str, text: str) -> Decimal | date:
    if kind == "number":
        try:
            number = Decimal(text)
        except InvalidOperation:
            number = Decimal("NaN")
        if not number.is_finite():
            raise ValueError(f"{text!r} is not a number")
        return number
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{text!r} is not a date like 2026-12-20") from None


class Prompt(Model):
    """A value entered when the label prints (ADR-0041). Keys that do not apply to the
    input type stay unset."""

    input: Literal["text", "number", "date", "choice", "checkbox"]
    caption: str = ""  # empty: the field name
    help: str = ""
    group: str = ""
    required: bool = True
    min: str | None = None  # number or ISO date, for number and date
    max: str | None = None
    decimals: Annotated[int, Field(ge=0, le=10)] | None = None  # number
    max_length: Annotated[int, Field(ge=1, le=MAX_TEXT_INPUT)] | None = None  # text; 200
    pattern: Annotated[str, Field(min_length=1, max_length=200)] | None = None  # text
    choices: list[Choice] = Field(default_factory=list)  # choice
    on_value: str | None = None  # checkbox; "true"
    off_value: str | None = None  # checkbox; "false"
    default: Expression | None = None
    remember: bool = False  # the last value entered on this computer is the default
    # One remembered value for each value of this field, not one for all (ADR-0049)
    remember_by: Id | None = None
    per_label: bool = False  # asked before each label, not once for the job

    @property
    def has_default(self) -> bool:
        """A default shows in the form: the expression, or a checkbox's unchecked value."""
        return self.default is not None or self.input == "checkbox"

    @property
    def length_limit(self) -> int:
        return self.max_length if self.max_length is not None else 200

    @property
    def checked_value(self) -> str:
        return self.on_value if self.on_value is not None else "true"

    @property
    def unchecked_value(self) -> str:
        return self.off_value if self.off_value is not None else "false"

    @model_validator(mode="after")
    def _keys_fit_the_input(self) -> Prompt:
        kind = self.input
        allowed = {
            "min": kind in ("number", "date"),
            "max": kind in ("number", "date"),
            "decimals": kind == "number",
            "max_length": kind == "text",
            "pattern": kind == "text",
            "on_value": kind == "checkbox",
            "off_value": kind == "checkbox",
        }
        for key, ok in allowed.items():
            if not ok and getattr(self, key) is not None:
                raise ValueError(f"a {kind} input has no {key}")
        if self.choices and kind != "choice":
            raise ValueError(f"a {kind} input has no choices")
        if kind == "choice":
            values = [c.value for c in self.choices]
            if not values:
                raise ValueError("a choice input needs at least one choice")
            if len(set(values)) != len(values):
                raise ValueError("the values of a choice input must differ")
        low = None if self.min is None else _limit(kind, self.min)
        high = None if self.max is None else _limit(kind, self.max)
        if low is not None and high is not None and low > high:
            raise ValueError("min is larger than max")
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(f"the pattern is not a regular expression: {error}") from None
        if kind == "checkbox" and self.checked_value == self.unchecked_value:
            raise ValueError("the checked and unchecked values must differ")
        if self.remember_by is not None and not self.remember:
            raise ValueError("remember_by needs remember")
        return self


class Variable(Model):
    """A named value: bound to a source column, a counter, a print date or time, a prompt,
    or a fixed value."""

    id: Id = Field(default_factory=new_id)
    name: Annotated[str, Field(min_length=1)]
    source: Id | None = None
    column: str | None = None
    provisional: str = ""
    counter: Counter | None = None
    format: ValueFormat | None = None  # not for counters: they have `digits`
    clock: Literal["date", "time"] | None = None  # the time the job is made (ADR-0027)
    prompt: Prompt | None = None  # entered when the label prints (ADR-0041)
    expression: Expression | None = None  # a computed field (ADR-0040)
    # A record where the value is empty is skipped (#113). Only for a column or a computed
    # field: a prompt has its own `required`.
    required: bool = False

    @model_validator(mode="after")
    def _column_needs_source(self) -> Variable:
        if self.expression is not None and (
            self.source is not None
            or self.counter is not None
            or self.clock is not None
            or self.prompt is not None
        ):
            raise ValueError(
                "a computed field has no source, counter, print date or time, or prompt"
            )
        if self.prompt is not None and (
            self.source is not None or self.counter is not None or self.clock is not None
        ):
            raise ValueError("a prompted field has no source, counter or print date or time")
        if self.required and self.source is None and self.expression is None:
            raise ValueError("only a column or a computed field can be required")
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


def _per_label(variable: Variable) -> bool:
    return variable.prompt is not None and variable.prompt.per_label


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
    visible_when: Expression | None = None  # prints only when true (ADR-0040)
    locked: bool = False  # not selected or moved on the canvas (ADR-0042)
    do_not_print: bool = False  # shown in the editor only (ADR-0042)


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
    # Shrink to fit (ADR-0047): each record uses the largest size that fits the box, from
    # the style's size down to this size. Runs with their own size shrink in proportion.
    shrink_min: Points | None = None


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


def image_name_key(name: str) -> str:
    """How names of embedded images are compared: without letter case and without the
    extension of an image file (ADR-0043)."""
    return re.sub(r"\.(png|jpe?g|svg)$", "", name.strip().casefold())


class EmbeddedImages(Model):
    """Images stored in the label, each with a name. `name` selects one (ADR-0043)."""

    kind: Literal["embedded"] = "embedded"
    images: dict[Annotated[str, Field(min_length=1, max_length=200)], Sha256] = Field(
        default_factory=dict
    )
    name: Expression

    @model_validator(mode="after")
    def _different_names(self) -> EmbeddedImages:
        keys = [image_name_key(n) for n in self.images]
        if "" in keys:
            raise ValueError("an image needs a name")
        for name, key in zip(self.images, keys, strict=True):
            if keys.count(key) > 1:
                raise ValueError(f"more than one image has the name {name!r}")
        return self


class FolderImages(Model):
    """Image files in one folder. `name` is a path inside it (ADR-0043). The folder is
    relative to the document when possible."""

    kind: Literal["folder"] = "folder"
    folder: Annotated[str, Field(min_length=1)]
    absolute_folder: str | None = None
    name: Expression


class ImageElement(ElementBase):
    """A raster or SVG image: one stored asset, or one chosen for each record."""

    type: Literal["image"] = "image"
    width: PositiveMm
    height: PositiveMm
    asset: Sha256 | None = None
    source: Annotated[EmbeddedImages | FolderImages, Field(discriminator="kind")] | None = None
    fit: Literal["contain", "cover", "stretch"] | None = None  # None: see `fitting`

    @model_validator(mode="after")
    def _one_image(self) -> ImageElement:
        if (self.asset is None) == (self.source is None):
            raise ValueError("an image needs either an asset or a source")
        return self

    @property
    def fitting(self) -> str:
        """How the image fills its box."""
        return self.fit or ("contain" if self.source is not None else "stretch")

    def assets(self) -> set[str]:
        """The assets that the element uses."""
        if isinstance(self.source, EmbeddedImages):
            return set(self.source.images.values())
        return {self.asset} if self.asset is not None else set()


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


MAX_COLUMNS, MAX_ROWS = 26, 100


def cell_name(row: int, column: int) -> str:
    """The name of a cell for the user: B2 is the second column of the second row."""
    return f"{chr(ord('A') + column)}{row + 1}"


class TableColumn(Model):
    width: PositiveMm


class TableRow(Model):
    height: PositiveMm


class TableCell(Model):
    """A cell with content, a span or a setting of its own (ADR-0038). None: the value of
    the table applies. Rows and columns count from 0."""

    row: Annotated[int, Field(ge=0, lt=MAX_ROWS)]
    column: Annotated[int, Field(ge=0, lt=MAX_COLUMNS)]
    row_span: Annotated[int, Field(ge=1, le=MAX_ROWS)] = 1
    column_span: Annotated[int, Field(ge=1, le=MAX_COLUMNS)] = 1
    runs: list[Run] = Field(default_factory=list)
    style: StyleOverride | None = None
    align: Literal["left", "center", "right"] | None = None
    vertical_align: Literal["top", "middle", "bottom"] | None = None
    padding: NonNegativeMm | None = None
    fill: Color | None = None
    # Whether the lines at its sides are drawn. A line needs both of its cells.
    top: bool = True
    right: bool = True
    bottom: bool = True
    left: bool = True

    @property
    def key(self) -> tuple[int, int]:
        return self.row, self.column

    @property
    def last_row(self) -> int:
        return self.row + self.row_span - 1

    @property
    def last_column(self) -> int:
        return self.column + self.column_span - 1

    @property
    def merged(self) -> bool:
        return self.row_span > 1 or self.column_span > 1

    @property
    def plain(self) -> bool:
        """It has nothing that needs to be stored."""
        return self == TableCell(row=self.row, column=self.column)


class TableElement(ElementBase):
    """Fixed columns and rows of text cells (ADR-0038). The size of the table is the sum of
    its columns and rows."""

    type: Literal["table"] = "table"
    columns: Annotated[list[TableColumn], Field(min_length=1, max_length=MAX_COLUMNS)]
    rows: Annotated[list[TableRow], Field(min_length=1, max_length=MAX_ROWS)]
    style: TextStyle = Field(default_factory=TextStyle)
    align: Literal["left", "center", "right"] = "left"
    vertical_align: Literal["top", "middle", "bottom"] = "middle"
    padding: NonNegativeMm = 0.5
    shrink_min: Points | None = None  # shrink to fit, for each cell (ADR-0047)
    outer: Stroke = Field(default_factory=lambda: Stroke(width=0.3))
    row_lines: Stroke = Field(default_factory=lambda: Stroke(width=0.2))
    column_lines: Stroke = Field(default_factory=lambda: Stroke(width=0.2))
    cells: list[TableCell] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cells_fit(self) -> TableElement:
        taken: set[tuple[int, int]] = set()
        for cell in self.cells:
            if cell.last_row >= len(self.rows) or cell.last_column >= len(self.columns):
                raise ValueError(f"the cell {cell_name(*cell.key)} is outside the table")
            for row in range(cell.row, cell.last_row + 1):
                for column in range(cell.column, cell.last_column + 1):
                    if (row, column) in taken:
                        raise ValueError(f"two cells use the place {cell_name(row, column)}")
                    taken.add((row, column))
        return self

    @property
    def width(self) -> float:
        return sum(c.width for c in self.columns)

    @property
    def height(self) -> float:
        return sum(r.height for r in self.rows)

    def cell_at(self, row: int, column: int) -> TableCell | None:
        """The stored cell that covers a place."""
        return next(
            (
                c
                for c in self.cells
                if c.row <= row <= c.last_row and c.column <= column <= c.last_column
            ),
            None,
        )

    def cell_box(self, cell: TableCell) -> tuple[float, float, float, float]:
        """x, y, width and height of a cell in the table."""
        return (
            sum(c.width for c in self.columns[: cell.column]),
            sum(r.height for r in self.rows[: cell.row]),
            sum(c.width for c in self.columns[cell.column : cell.last_column + 1]),
            sum(r.height for r in self.rows[cell.row : cell.last_row + 1]),
        )

    def cell_text(self, cell: TableCell) -> TextElement:
        """The text of a cell as a text box, inside the padding. It shares the runs."""
        padding = cell.padding if cell.padding is not None else self.padding
        x, y, width, height = self.cell_box(cell)
        own = cell.style.model_dump(exclude_none=True) if cell.style is not None else {}
        return TextElement.model_construct(
            id=self.id,
            x=x + padding,
            y=y + padding,
            width=max(0.01, width - 2 * padding),
            height=max(0.01, height - 2 * padding),
            style=self.style.model_copy(update=own),
            align=cell.align or self.align,
            vertical_align=cell.vertical_align or self.vertical_align,
            wrap=True,
            runs=cell.runs,
            shrink_min=self.shrink_min,
        )


def text_boxes(element: ElementBase) -> list[TextElement]:
    """The text boxes of an element: a text itself, or the cells of a table."""
    if isinstance(element, TextElement):
        return [element]
    if isinstance(element, TableElement):
        return [element.cell_text(c) for c in element.cells]
    return []


class GroupElement(ElementBase):
    """Children in stacking order, back to front."""

    type: Literal["group"] = "group"
    children: list[Element] = Field(default_factory=list)


Element = Annotated[
    TextElement
    | BarcodeElement
    | ImageElement
    | ShapeElement
    | LineElement
    | TableElement
    | GroupElement,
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


# ---------------------------------------------------------------- printing


class Condition(Model):
    """A filter condition on a field's value as text, after its format, without letter
    case (ADR-0039)."""

    field: Id
    op: Literal["equals", "not_equals", "contains", "empty", "not_empty"]
    value: str = ""

    @model_validator(mode="after")
    def _value_fits_op(self) -> Condition:
        if self.op in ("empty", "not_empty") and self.value:
            raise ValueError(f"the condition {self.op!r} has no value")
        return self


class PrintSettings(Model):
    """How the label prints (ADR-0039, ADR-0041). Ranges and checked rows are never
    stored: they belong to one job."""

    quantity_field: Id | None = None  # each record prints this field's value of copies
    filter: list[Condition] = Field(default_factory=list)  # the default filter of a job
    # The form order. A listed field that is not prompted is skipped and keeps its place.
    form: list[Id] = Field(default_factory=list)
    print_when_complete: bool = False  # Enter in the last valid input prints
    # Labels with per-label inputs: send each one when it is complete (None is the same),
    # or hold them and send them as one job after a review (ADR-0049)
    per_label_output: Literal["each", "together"] | None = None

    def empty(self) -> bool:
        return self == PrintSettings()


class LabelDocument(Model):
    """One label design (ADR-0001)."""

    format: Literal["freepine"] = FORMAT
    format_version: Literal[1] = FORMAT_VERSION
    # Made when the label is created; never changes, also not on Save (ADR-0036). A file
    # without one gets one when it is opened, and keeps it from the next save.
    document_id: Uuid = Field(default_factory=new_document_id)
    media: Media
    sources: list[Source] = Field(default_factory=list)
    variables: list[Variable] = Field(default_factory=list)
    elements: list[Element] = Field(default_factory=list)
    assets: list[Asset] = Field(default_factory=list)
    guides: Guides = Field(default_factory=Guides)
    include_fonts: bool = False  # save the faces the label uses in the file (ADR-0024)
    fonts: list[IncludedFont] = Field(default_factory=list)
    print: PrintSettings | None = None  # left out of the file when not set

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

        self._check_expressions()
        self._check_sources()
        self._check_remembered()
        self._check_print()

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
            for box in text_boxes(element):
                refs += [r.variable for r in box.runs if isinstance(r, VariableRun)]
            if isinstance(element, BarcodeElement):
                refs = [p.variable for p in element.data if isinstance(p, VariablePart)]
            elif isinstance(element, ImageElement) and not element.assets() <= set(hashes):
                raise ValueError(f"element {element.id!r} refers to an unlisted asset")
            for ref in refs:
                if ref not in variable_ids:
                    raise ValueError(f"element {element.id!r} refers to unknown variable {ref!r}")

    def expression_names(self) -> dict[str, str]:
        """Each field's name in expressions, unique, by field ID (ADR-0040)."""
        names = unique_names([v.name for v in self.variables])
        return dict(zip((v.id for v in self.variables), names, strict=True))

    def expressions(self) -> Iterator[tuple[str, Expression]]:
        """Every expression with a description of its place: computed fields, conditions
        of elements, names of images, and defaults of prompts."""
        for variable in self.variables:
            if variable.expression is not None:
                yield f"the field {variable.name!r}", variable.expression
            if variable.prompt is not None and variable.prompt.default is not None:
                yield f"the default of {variable.name!r}", variable.prompt.default
        for element in self.walk():
            if element.visible_when is not None:
                yield f"the condition of element {element.id!r}", element.visible_when
            if isinstance(element, ImageElement) and element.source is not None:
                yield f"the image name of element {element.id!r}", element.source.name

    def _check_expressions(self) -> None:
        fields = {v.id: v for v in self.variables}
        for place, expression in self.expressions():
            for name, field_id in expression.refs.items():
                if field_id not in fields:
                    raise ValueError(
                        f"{place} uses {name!r}, which refers to unknown field {field_id!r}"
                    )
        state: dict[str, bool] = {}  # False: being visited, True: done

        def visit(variable: Variable) -> None:
            state[variable.id] = False
            for used in variable.expression.refs.values() if variable.expression else ():
                if state.get(used) is False:
                    raise ValueError(f"the computed field {fields[used].name!r} uses itself")
                if used not in state:
                    visit(fields[used])
            state[variable.id] = True

        for variable in self.variables:
            if variable.id not in state:
                visit(variable)

    def _check_remembered(self) -> None:
        """The key fields of remembered values (ADR-0049)."""
        fields = {v.id: v for v in self.variables}
        sources = {s.id: s for s in self.sources}

        def reach(field_id: str, prompts: bool) -> set[str]:
            """The field and every field that its value comes from. With `prompts`, also
            those that fill in a prompted field: its default and its own key."""
            found: set[str] = set()
            waiting = [field_id]
            while waiting:
                variable = fields.get(waiting.pop())
                if variable is None or variable.id in found:
                    continue
                found.add(variable.id)
                if variable.expression is not None:
                    waiting.extend(variable.expression.refs.values())
                source = sources.get(variable.source) if variable.source else None
                if source is not None:
                    waiting += [p.field for p in field_parameters(source)]
                    if source.lookup is not None and source.lookup.key_field:
                        waiting.append(source.lookup.key_field)
                if prompts and variable.prompt is not None:
                    if variable.prompt.default is not None:
                        waiting.extend(variable.prompt.default.refs.values())
                    if variable.prompt.remember_by is not None:
                        waiting.append(variable.prompt.remember_by)
            return found

        driving = self.driving()
        for variable in self.variables:
            key_id = variable.prompt.remember_by if variable.prompt is not None else None
            if key_id is None:
                continue
            key = fields.get(key_id)
            if key is None:
                raise ValueError(
                    f"the remembered values of {variable.name!r} refer to unknown field {key_id!r}"
                )
            refused = f"{variable.name!r} cannot be remembered for each {key.name!r}"
            if variable.id in reach(key_id, True):
                raise ValueError(f"{refused}: that field depends on it")
            inputs = [fields[f] for f in reach(key_id, False)]
            if any(v.counter is not None or v.clock is not None for v in inputs):
                raise ValueError(f"{refused}: that field changes with each print")
            if not _per_label(variable) and any(
                _per_label(v) or (driving is not None and v.source == driving.id) for v in inputs
            ):
                raise ValueError(
                    f"{refused}: that field can differ between labels, and {variable.name!r} is "
                    "asked once per job"
                )

    def driving(self) -> Source | None:
        """The source that gives the records, or None: then the label has one record."""
        return next((s for s in self.sources if s.lookup is None), None)

    def driving_inputs(self) -> list[str]:
        """The prompted fields that the driving source's query takes (ADR-0037, #326): the
        records come from the values that the print form gives them."""
        driving = self.driving()
        if driving is None:
            return []
        prompted = {v.id for v in self.variables if v.prompt is not None}
        used = [p.field for p in field_parameters(driving) if p.field in prompted]
        return list(dict.fromkeys(used))

    def lookup_order(self) -> list[Source]:
        """The complete lookup sources, each after the sources that its key comes from."""
        fields = {v.id: v for v in self.variables}
        waiting = [s for s in self.sources if joins(s)]
        # sources whose fields are known: the driving source, and lookups without a key
        # (their fields keep their provisional values)
        done: set[str] = {s.id for s in self.sources if not joins(s)}
        order = []
        while waiting:
            ready = [s for s in waiting if set(source_needs(s, fields)) <= done]
            if not ready:  # a cycle: _check_sources refuses it
                break
            for source in ready:
                order.append(source)
                done.add(source.id)
                waiting.remove(source)
        return order

    def incomplete_lookups(self) -> list[str]:
        """Messages for lookup sources without a key: the label does not print."""
        return [
            f'Choose the key column and the key field of the lookup source "{s.name}".'
            for s in self.sources
            if s.lookup is not None and not joins(s)
        ]

    def _check_sources(self) -> None:
        if sum(s.lookup is None for s in self.sources) > 1:
            raise ValueError("only one source can drive the records; the others are lookups")
        fields = {v.id: v for v in self.variables}
        for source in self.sources:
            lookup = source.lookup
            if lookup is None or lookup.key_field is None:
                continue
            if lookup.key_field not in fields:
                name, key = source.name, lookup.key_field
                raise ValueError(f"the lookup source {name!r} refers to unknown field {key!r}")
            inputs = field_inputs([lookup.key_field], fields)
            if any(fields[f].source == source.id for f in inputs):
                raise ValueError(f"the lookup source {source.name!r} cannot use its own field")
        for source in self.sources:
            for parameter in getattr(source, "parameters", []):
                if parameter.field is None:
                    continue
                used = fields.get(parameter.field)
                if used is None:
                    raise ValueError(
                        f"the parameter :{parameter.name} refers to unknown field "
                        f"{parameter.field!r}"
                    )
                inputs = [fields[f] for f in field_inputs([used.id], fields)]
                if source.lookup is None and any(v.source or v.counter for v in inputs):
                    raise ValueError(
                        f"the parameter :{parameter.name} of the driving source cannot use "
                        f"{used.name!r}: it changes with the records"
                    )
                if source.lookup is None and any(_per_label(v) for v in inputs):
                    raise ValueError(  # the records are read once for the job (#335)
                        f"the parameter :{parameter.name} of the driving source cannot use "
                        f"{used.name!r}: it is asked for each label, and the records are read "
                        "once for the job"
                    )
                if any(v.source == source.id for v in inputs):
                    raise ValueError(
                        f"the parameter :{parameter.name} cannot use a field of its own source"
                    )
        if len(self.lookup_order()) != sum(joins(s) for s in self.sources):
            raise ValueError("the lookup sources depend on each other in a cycle")

    def dependent_fields(self, inputs: set[str]) -> tuple[dict[str, set[str]], set[str]]:
        """Find the prompts behind each lookup, including keys set by earlier lookups."""
        fields = {v.id: v for v in self.variables}
        dependencies = {}

        def prompts(keys):
            found = set()
            for key in field_inputs(keys, fields):
                if key in inputs:
                    found.add(key)
                found.update(dependencies.get(key, ()))
            return found

        for source in self.lookup_order():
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

    def per_label_fields(self) -> set[str]:
        """Fields that can change between labels, including indirect dependencies."""
        inputs = {v.id for v in self.variables if _per_label(v)}
        if not inputs:
            return set()
        dependencies, _ = self.dependent_fields(inputs)
        return inputs.union(dependencies)

    def _check_print(self) -> None:
        # The records to skip are known before the first label is asked for (#113).
        for variable in self.variables:
            if variable.required and variable.id in self.per_label_fields():
                raise ValueError(
                    f"{variable.name!r} cannot be required: it depends on an input that is "
                    "asked for each label"
                )
        settings = self.print
        if settings is None:
            return
        variables = {v.id: v for v in self.variables}

        def known(variable_id: str, use: str) -> Variable:
            if variable_id not in variables:
                raise ValueError(f"the {use} refers to unknown field {variable_id!r}")
            return variables[variable_id]

        # Per-label values cannot change the selection, the filter or the quantity (ADR-0041).
        per_label = self.per_label_fields()
        if settings.quantity_field is not None:
            quantity = known(settings.quantity_field, "quantity")
            if quantity.id in per_label:
                raise ValueError("the quantity field cannot be asked for each label")
        for condition in settings.filter:
            tested = known(condition.field, "filter")
            if tested.id in per_label:
                raise ValueError(
                    f"the filter cannot test {tested.name!r}: it is asked for each label"
                )
        if len(set(settings.form)) != len(settings.form):
            raise ValueError("the form lists a field twice")
        for variable_id in settings.form:  # a field that is not prompted keeps its place
            known(variable_id, "form")

    def prompted(self) -> list[Variable]:
        """The prompted fields in form order: those in `print.form` first, then the others
        in field order."""
        prompted = {v.id: v for v in self.variables if v.prompt is not None}
        order = [i for i in (self.print.form if self.print else []) if i in prompted]
        order += [i for i in prompted if i not in order]
        return [prompted[i] for i in order]

    @model_validator(mode="before")
    @classmethod
    def _roles(cls, data: Any) -> Any:
        """A file from before ADR-0037 can have several sources without roles: the first
        drives the records, the others become lookups without a key."""
        if isinstance(data, dict) and isinstance(data.get("sources"), list):
            sources = data["sources"]
            seen = False
            changed = []
            for source in sources:
                if isinstance(source, dict) and "lookup" not in source:
                    if seen:
                        source = {**source, "lookup": {}}
                    seen = True
                changed.append(source)
            data = {**data, "sources": changed}
        return data

    @model_validator(mode="after")
    def _check(self) -> LabelDocument:
        self.check()
        return self
