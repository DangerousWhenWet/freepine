"""Build the vector scene of a label from the document and the values of one record.

The scene is the single source for the editor canvas, the preview and PDF (ADR-0008).
It keeps the element tree, so each node can be matched to its element. Units: mm.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace

from freepine.barcode.encode import GS1, BarcodeError, Symbol, encode, snap_module
from freepine.barcode.encode import Text as SymbolText
from freepine.barcode.gs1 import zint_data as gs1_zint_data
from freepine.data.computed import Expressions
from freepine.data.dataset import Value
from freepine.document.model import (
    AiPart,
    BarcodeElement,
    ElementBase,
    GroupElement,
    ImageElement,
    LabelDocument,
    LineElement,
    LiteralPart,
    LiteralRun,
    ShapeElement,
    StyleOverride,
    TableElement,
    TextElement,
    TextStyle,
    VariablePart,
    VariableRun,
    cell_name,
)
from freepine.render.chosen import ImageSource, choose
from freepine.render.geometry import (
    GeometryError,
    Op,
    line_ops,
    rectangle_path,
    shape_ops,
    table_lines,
)
from freepine.text.fonts import OUTLINE_EM, FontLibrary
from freepine.text.layout import PT_TO_MM, Span, Style, TextLayout, layout
from freepine.text.missing import missing_in


@dataclass
class Node:
    """A scene node. Barcode nodes include the quiet zone; their modules start at
    (quiet_zone * module, quiet_zone * module)."""

    id: str
    kind: str  # "group", "text", "barcode", "shape", "line", "image" or "table"
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    width: float = 0.0
    height: float = 0.0
    children: list[Node] = field(default_factory=list)
    text: TextLayout | None = None
    symbol: Symbol | None = None
    module: float = 0.0  # mm, after snapping to printer dots
    quiet_zone: int = 0  # modules
    data: str = ""
    error: str | None = None  # why the element cannot be drawn; the editor shows it
    # Text: (family, family used instead) for each family that is not available (#103)
    missing: list[tuple[str, str]] = field(default_factory=list)
    ops: list[Op] = field(default_factory=list)  # shapes and lines (geometry.py)
    end: tuple[float, float] | None = None  # a line's end point, local
    image: ImageSource | None = None
    # A table (ADR-0038) has a "cell" node for each cell, which is clipped to its box and
    # draws `ops` below its text, and then a "lines" node.
    overflows: bool = False  # the text of a cell does not fit
    fit: str = "stretch"  # how the image fills its box (ADR-0043)
    hidden: bool = False  # its condition is false: the editor shows it faded (ADR-0040)
    no_print: bool = False  # "do not print": the editor marks it (ADR-0042)
    locked: bool = False  # itself or a group around it (ADR-0042)

    @property
    def text_overflows(self) -> bool:
        """Compare the current record's laid-out lines with the local box in mm."""
        if self.kind == "table":
            return any(c.overflows for c in self.children)
        if self.kind != "text" or self.text is None:
            return False
        return self.text.height > self.height + 1e-6 or any(
            line.width > self.width + 1e-6 for line in self.text.lines
        )


@dataclass
class Scene:
    width: float
    height: float
    nodes: list[Node]
    corner_radius: float = 0.0  # of the label, for the editor's paper

    def walk(self) -> Iterator[Node]:
        stack = list(self.nodes)
        while stack:
            node = stack.pop()
            yield node
            stack += node.children

    def find(self, node_id: str) -> Node | None:
        return next((node for node in self.walk() if node.id == node_id), None)


def provisional_values(document: LabelDocument) -> dict[str, Value]:
    """Values for a document without live data: every variable shows its provisional value."""
    return {
        v.id: Value(v.provisional, provisional=v.source is not None) for v in document.variables
    }


def _style(base: TextStyle, override: StyleOverride | None) -> Style:
    o = override or StyleOverride()
    return Style(
        family=o.family if o.family is not None else base.family,
        size=o.size if o.size is not None else base.size,
        weight=o.weight if o.weight is not None else base.weight,
        italic=o.italic if o.italic is not None else base.italic,
        color=o.color if o.color is not None else base.color,
    )


def text_spans(element: TextElement, values: Mapping[str, Value]) -> list[Span]:
    """The runs of a text element as styled text. A variable shows its value for the record."""
    spans = []
    for index, run in enumerate(element.runs):
        if isinstance(run, LiteralRun):
            text = run.text
        else:
            assert isinstance(run, VariableRun)
            value = values.get(run.variable)
            text = value.text if value is not None else ""
        spans.append(Span(text, _style(element.style, run.style), index))
    return spans


def barcode_data(element: BarcodeElement, values: Mapping[str, Value]) -> str:
    """The text to encode: literal parts and the values of variable parts.

    For GS1 symbologies, each AI part starts an element string, and the data is in zint's
    bracket syntax. Without AI parts, the text itself is the GS1 data, such as
    `(01)09501101530003(17)270131`. Other symbologies encode an AI part as `(ai)`.
    Raises BarcodeError for GS1 data that does not start with an AI part.
    """
    gs1_items: list[tuple[str, list[str]]] = []
    out: list[str] = []
    gs1 = element.symbology in GS1 and any(isinstance(p, AiPart) for p in element.data)
    for part in element.data:
        if isinstance(part, AiPart):
            if gs1:
                gs1_items.append((part.ai, []))
            else:
                out.append(f"({part.ai})")
            continue
        if isinstance(part, LiteralPart):
            text = part.text
        else:
            assert isinstance(part, VariablePart)
            value = values.get(part.variable)
            text = value.text if value is not None else ""
        if not gs1:
            out.append(text)
        elif gs1_items:
            gs1_items[-1][1].append(text)
        elif text.strip():
            raise BarcodeError("GS1 data starts with an application identifier (AI).")
    if gs1:
        return gs1_zint_data([(ai, "".join(texts)) for ai, texts in gs1_items])
    return "".join(out)


IMAGE_ROUTE = "/_freepine/image"  # served by app.py from the open document's assets
PLACEHOLDER_MODULES = 21  # size of a barcode that cannot be encoded, in modules


def _barcode(
    element: BarcodeElement, values: Mapping[str, Value], dpi: float | None, fonts: FontLibrary
) -> Node:
    module = snap_module(element.module_size, dpi)
    bar_height = snap_module(element.bar_height, dpi)  # whole dots too (ADR-0029)
    node = Node(
        id=element.id,
        kind="barcode",
        x=element.x,
        y=element.y,
        rotation=element.rotation,
        module=module,
        quiet_zone=element.quiet_zone,
    )
    try:
        node.data = data = barcode_data(element, values)
        node.symbol = encode(
            element.symbology,
            data,
            error_correction=element.error_correction,
            allow_rectangle=element.allow_rectangle,
            bar_height=round(bar_height / module, 6),
            show_text=element.show_text,
            wide_ratio=element.wide_ratio,
            narrow_dots=round(module * dpi / 25.4) if dpi else None,
            data_columns=element.data_columns,
        )
        columns, rows = node.symbol.width, node.symbol.height
    except BarcodeError as error:
        node.error = str(error)
        columns = rows = PLACEHOLDER_MODULES
    node.width = (columns + 2 * element.quiet_zone) * module
    node.height = (rows + 2 * element.quiet_zone) * module
    if node.symbol is not None and node.symbol.texts:
        node.text = _symbol_text(node.symbol.texts, module, element.quiet_zone, fonts)
    return node


def _symbol_text(
    texts: Sequence[SymbolText], module: float, quiet_zone: int, fonts: FontLibrary
) -> TextLayout:
    """The readable line of a 1D symbol as glyphs in node coordinates (mm)."""
    lines = []
    for item in texts:
        size = item.size * module / PT_TO_MM  # em height in modules, to pt
        placed = layout([Span(item.text, Style(size=size))], fonts, 1000.0, wrap=False)
        (line,) = placed.lines
        anchor = (quiet_zone + item.x) * module
        left = {"left": anchor, "center": anchor - line.width / 2, "right": anchor - line.width}
        dx = left[item.align] - line.x
        dy = (quiet_zone + item.y) * module - line.baseline
        glyphs = [replace(g, x=g.x + dx, y=g.y + dy) for g in line.glyphs]
        lines.append(replace(line, x=line.x + dx, baseline=line.baseline + dy, glyphs=glyphs))
    return TextLayout(" ".join(t.text for t in texts), lines, 0.0)


def _image(element: ImageElement, document: LabelDocument, assets: Mapping[str, bytes]) -> Node:
    node = Node(
        id=element.id,
        kind="image",
        x=element.x,
        y=element.y,
        rotation=element.rotation,
        width=element.width,
        height=element.height,
        fit=element.fitting,
    )
    if element.source is not None:
        return node  # build_scene chooses the image
    assert element.asset is not None
    entry = next((a for a in document.assets if a.sha256 == element.asset), None)
    data = assets.get(element.asset)
    if entry is None or data is None:
        node.error = "The image data is missing."
    else:
        node.image = ImageSource(element.asset, entry.media_type, data)
    return node


def _table(element: TableElement, values: Mapping[str, Value], fonts: FontLibrary) -> Node:
    node = Node(
        id=element.id,
        kind="table",
        x=element.x,
        y=element.y,
        rotation=element.rotation,
        width=element.width,
        height=element.height,
    )
    missing: dict[tuple[str, str], None] = {}
    for cell in element.cells:
        x, y, width, height = element.cell_box(cell)
        place = f"{element.id}/{cell_name(*cell.key)}"  # not an element ID
        child = Node(id=place, kind="cell", x=x, y=y, width=width, height=height)
        if cell.fill is not None:
            child.ops = [Op(path=rectangle_path(0, 0, width, height), fill=cell.fill)]
        if cell.runs:
            box = element.cell_text(cell)
            text = text_layout(box, text_spans(box, values), fonts)
            child.overflows = not _fits(text, box)
            dx, dy = box.x - x, box.y - y
            for line in text.lines:
                line.x, line.baseline = line.x + dx, line.baseline + dy
                line.glyphs = [replace(g, x=g.x + dx, y=g.y + dy) for g in line.glyphs]
            child.text = text
            missing |= dict.fromkeys(missing_in(box, fonts))
        node.children.append(child)
    node.children.append(Node(id=f"{element.id}/lines", kind="lines", ops=table_lines(element)))
    node.missing = list(missing)
    return node


SHRINK_STEP = 0.1  # pt: the sizes that shrink to fit tries (ADR-0047)


def text_layout(element: TextElement, spans: Sequence[Span], fonts: FontLibrary) -> TextLayout:
    """Lay out a text element's spans in its box. With shrink to fit, the largest size
    from the style's size down to `shrink_min` that fits; at the smallest size, text that
    still does not fit overflows."""
    base = _style(element.style, None)

    def at(scale: float) -> TextLayout:
        def scaled(style: Style) -> Style:
            return replace(style, size=style.size * scale) if scale != 1 else style

        return layout(
            [replace(s, style=scaled(s.style)) for s in spans],
            fonts,
            element.width,
            element.height,
            wrap=element.wrap,
            align=element.align,
            vertical_align=element.vertical_align,
            base=scaled(base),
        )

    full = at(1.0)
    if element.shrink_min is None or element.shrink_min >= base.size or _fits(full, element):
        return full
    # The text fits at size step `low` (or nothing does) and not at step `high`. Fit grows
    # with a smaller size, apart from rare wrapping cases: a binary search is enough.
    low = max(1, math.ceil(element.shrink_min / SHRINK_STEP - 1e-9))
    high = math.floor(base.size / SHRINK_STEP + 1e-9)
    if high <= low:
        return at(low * SHRINK_STEP / base.size)
    best = at(low * SHRINK_STEP / base.size)
    if not _fits(best, element):
        return best  # it overflows even at the smallest size
    while high - low > 1:
        middle = (low + high) // 2
        result = at(middle * SHRINK_STEP / base.size)
        if _fits(result, element):
            low, best = middle, result
        else:
            high = middle
    return best


def _fits(result: TextLayout, element: TextElement) -> bool:
    return result.height <= element.height + 1e-6 and all(
        line.width <= element.width + 1e-6 for line in result.lines
    )


def _node(
    element: ElementBase,
    values: Mapping[str, Value],
    fonts: FontLibrary,
    dpi: float | None,
    document: LabelDocument | None = None,
    assets: Mapping[str, bytes] | None = None,
    shown: Shown | None = None,
    locked: bool = False,
) -> Node | None:
    shown = shown or Shown()
    if shown.drops(element.id):  # ADR-0040, ADR-0042
        return None
    locked = locked or element.locked
    node = _visible_node(element, values, fonts, dpi, document, assets, shown, locked)
    if node is not None:
        node.hidden = element.visible_when is not None and element.id in shown.conditional
        node.no_print = element.do_not_print
        node.locked = locked
    return node


@dataclass(frozen=True)
class Shown:
    """Which elements a scene leaves out. `hidden` do not print: a false condition or "do
    not print", also through a group. `conditional` are hidden by a condition only. The
    editor keeps them (`keep_hidden`, `keep_unprinted`) and marks them."""

    hidden: Mapping[str, str] = field(default_factory=dict)
    conditional: Mapping[str, str] = field(default_factory=dict)
    keep_hidden: bool = False
    keep_unprinted: bool = False
    left_out: Collection[str] = ()  # hidden while editing, with their children (ADR-0042)

    def drops(self, element_id: str) -> bool:
        if element_id in self.left_out:
            return True
        if element_id not in self.hidden:
            return False
        if element_id in self.conditional:
            return not self.keep_hidden
        return not self.keep_unprinted


def _visible_node(
    element: ElementBase,
    values: Mapping[str, Value],
    fonts: FontLibrary,
    dpi: float | None,
    document: LabelDocument | None,
    assets: Mapping[str, bytes] | None,
    shown: Shown,
    locked: bool,
) -> Node | None:
    common = {"id": element.id, "x": element.x, "y": element.y, "rotation": element.rotation}
    if isinstance(element, GroupElement):
        children = [
            n
            for c in element.children
            if (n := _node(c, values, fonts, dpi, document, assets, shown, locked))
        ]
        return Node(kind="group", children=children, **common)
    if isinstance(element, BarcodeElement):
        return _barcode(element, values, dpi, fonts)
    if isinstance(element, TextElement):
        result = text_layout(element, text_spans(element, values), fonts)
        node = Node(kind="text", width=element.width, height=element.height, text=result, **common)
        node.missing = missing_in(element, fonts)
        return node
    if isinstance(element, ShapeElement):
        node = Node(kind="shape", width=element.width, height=element.height, **common)
        try:
            node.ops = shape_ops(
                element.shape,
                element.width,
                element.height,
                element.fill,
                element.stroke,
                corner_radius=element.corner_radius,
                sides=element.sides,
            )
        except GeometryError as error:
            node.error = str(error)
            node.ops = shape_ops(
                element.shape,
                element.width,
                element.height,
                element.fill.model_copy(update={"kind": "none"}),
                element.stroke,
                corner_radius=element.corner_radius,
                sides=element.sides,
            )
        return node
    if isinstance(element, LineElement):
        ops = line_ops(
            element.dx,
            element.dy,
            element.stroke,
            element.start_arrow,
            element.end_arrow,
            element.arrow_size,
        )
        return Node(kind="line", ops=ops, end=(element.dx, element.dy), **common)
    if isinstance(element, TableElement):
        return _table(element, values, fonts)
    if isinstance(element, ImageElement) and document is not None:
        return _image(element, document, assets or {})
    return None


def build_scene(
    document: LabelDocument,
    values: Mapping[str, Value] | None,
    fonts: FontLibrary,
    dpi: float | None = None,
    assets: Mapping[str, bytes] | None = None,
    keep_hidden: bool = False,
    keep_unprinted: bool = False,
    left_out: Collection[str] = (),
) -> Scene:
    """Build the scene for one record. With `dpi`, barcode modules snap to whole dots.
    For the editor: `keep_unprinted` keeps elements marked "do not print" (ADR-0042), and
    `keep_hidden` keeps elements whose condition is false, marked `hidden` (ADR-0040).
    `left_out` elements are not drawn at all (hidden while editing).

    `assets` holds the bytes of the document's images by SHA-256 (DocumentPackage.assets).
    For images from a folder it is an `ImageFiles`, which knows the document's folder.
    """
    if values is None:
        values = provisional_values(document)
    assets = {} if assets is None else assets  # an empty ImageFiles still has a folder
    expressions = Expressions(document)
    values = expressions.resolve(values)  # after counters and print times (ADR-0040)
    shown = Shown(
        expressions.hidden(values),
        expressions.hidden(values, conditions_only=True),
        keep_hidden,
        keep_unprinted,
        left_out,
    )
    nodes = [
        n for e in document.elements if (n := _node(e, values, fonts, dpi, document, assets, shown))
    ]
    media = document.media
    scene = Scene(media.width, media.height, nodes, media.corner_radius)
    for element in expressions.image_elements:  # ADR-0043
        node = scene.find(element.id)
        if node is not None:
            chosen = choose(element, expressions, values, assets)
            node.image, node.error = chosen.image, chosen.problem or None
    return scene


def canvas_data(scene: Scene, fonts: FontLibrary) -> tuple[dict, dict[str, str]]:
    """The scene as JSON-ready data for the canvas, and the glyph outlines it uses.

    A glyph is [outline key, x, y, scale, color]. The outline key is "<face>:<gid>". The
    canvas draws the outline at (x, y), scaled by `scale` (mm per outline unit).
    """
    outlines: dict[str, str] = {}

    def glyph_data(node: Node) -> list:
        glyphs: list = []
        for g in node.text.glyphs if node.text is not None else []:
            key = f"{g.face}:{g.gid}"
            if key not in outlines:
                outlines[key] = fonts.by_key(g.face).outline(g.gid)
            if outlines[key]:  # spaces have no outline
                scale = g.size * PT_TO_MM / OUTLINE_EM
                glyphs.append([key, round(g.x, 5), round(g.y, 5), scale, g.color])
        return glyphs

    def convert(node: Node) -> dict:
        data: dict = {
            "id": node.id,
            "type": node.kind,
            "x": node.x,
            "y": node.y,
            "rotation": node.rotation,
        }
        if node.hidden:
            data["hidden"] = True
        if node.no_print:
            data["noPrint"] = True
        if node.locked:
            data["locked"] = True
        if node.kind == "group":
            data["children"] = [convert(c) for c in node.children]
        elif node.kind == "barcode":
            data.update(w=node.width, h=node.height, module=node.module, quiet=node.quiet_zone)
            if node.symbol is not None:
                data["bars"] = [[round(v, 5) for v in r] for r in node.symbol.rectangles()]
                data["glyphs"] = glyph_data(node)
            else:
                data["error"] = node.error
        elif node.kind == "shape":
            data.update(w=node.width, h=node.height, ops=[op_data(op) for op in node.ops])
            if node.error:
                data["error"] = node.error
        elif node.kind == "table":
            data.update(w=node.width, h=node.height)
            data["cells"] = [
                {
                    "name": c.id.rpartition("/")[2],
                    "x": c.x,
                    "y": c.y,
                    "w": c.width,
                    "h": c.height,
                    "ops": [op_data(op) for op in c.ops],
                    "glyphs": glyph_data(c),
                }
                for c in node.children
                if c.kind == "cell"
            ]
            data["ops"] = [op_data(op) for op in node.children[-1].ops]
            if node.missing:
                data["missing"] = [family for family, _ in node.missing]
        elif node.kind == "image":
            data.update(w=node.width, h=node.height)
            if node.image is None:
                data["error"] = node.error
            elif node.image.media_type == "image/svg+xml" or node.fit != "stretch":
                # Skia draws these for the canvas too (images.canvas_png)
                data["src"] = (
                    f"{IMAGE_ROUTE}/{node.image.sha256}.png?w={node.width:g}&h={node.height:g}"
                )
                if node.fit != "stretch":
                    data["src"] += f"&fit={node.fit}"
            else:
                data["src"] = f"{IMAGE_ROUTE}/{node.image.sha256}"
        elif node.kind == "line":
            assert node.end is not None
            data.update(dx=node.end[0], dy=node.end[1], ops=[op_data(op) for op in node.ops])
        elif node.text is not None:
            data.update(w=node.width, h=node.height, glyphs=glyph_data(node))
            if node.missing:
                data["missing"] = [family for family, _ in node.missing]
        return data

    data = {
        "w": scene.width,
        "h": scene.height,
        "r": scene.corner_radius,
        "nodes": [convert(n) for n in scene.nodes],
    }
    return data, {k: v for k, v in outlines.items() if v}


def _rounded(values) -> list:
    return [round(v, 5) if isinstance(v, float) else v for v in values]


def op_data(op: Op) -> dict:
    """A drawing operation as JSON-ready data for the canvas. Defaults are left out."""
    data: dict = {}
    if op.path is not None:
        data["path"] = [_rounded(command) for command in op.path]
    if op.segments is not None:
        data["segments"] = _rounded(op.segments)
    if op.dots is not None:
        data["dots"] = _rounded(op.dots)
        data["radius"] = op.radius
    if op.clip is not None:
        data["clip"] = [_rounded(command) for command in op.clip]
    for name in ("fill", "stroke"):
        if getattr(op, name) is not None:
            data[name] = getattr(op, name)
    if op.stroke is not None:
        data.update(width=op.width, cap=op.cap, join=op.join, dash=op.dash)
    if op.opacity != 1:
        data["opacity"] = op.opacity
    return data
