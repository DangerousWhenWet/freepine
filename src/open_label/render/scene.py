"""Build the vector scene of a label from the document and the values of one record.

The scene is the single source for the editor canvas, the preview and PDF (ADR-0008).
It keeps the element tree, so each node can be matched to its element. Units: mm.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from open_label.data.dataset import Value
from open_label.document.model import (
    ElementBase,
    GroupElement,
    LabelDocument,
    LiteralRun,
    StyleOverride,
    TextElement,
    TextStyle,
    VariableRun,
)
from open_label.text.fonts import OUTLINE_EM, FontLibrary
from open_label.text.layout import PT_TO_MM, Span, Style, TextLayout, layout


@dataclass
class Node:
    id: str
    kind: str  # "group" or "text"
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    width: float = 0.0
    height: float = 0.0
    children: list[Node] = field(default_factory=list)
    text: TextLayout | None = None


@dataclass
class Scene:
    width: float
    height: float
    nodes: list[Node]

    def find(self, node_id: str) -> Node | None:
        stack = list(self.nodes)
        while stack:
            node = stack.pop()
            if node.id == node_id:
                return node
            stack += node.children
        return None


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


def _node(element: ElementBase, values: Mapping[str, Value], fonts: FontLibrary) -> Node | None:
    common = {"id": element.id, "x": element.x, "y": element.y, "rotation": element.rotation}
    if isinstance(element, GroupElement):
        children = [n for c in element.children if (n := _node(c, values, fonts))]
        return Node(kind="group", children=children, **common)
    if isinstance(element, TextElement):
        result = layout(
            text_spans(element, values),
            fonts,
            element.width,
            element.height,
            wrap=element.wrap,
            align=element.align,
            vertical_align=element.vertical_align,
            base=_style(element.style, None),
        )
        return Node(kind="text", width=element.width, height=element.height, text=result, **common)
    return None  # barcodes (#12) and images are not drawn yet


def build_scene(
    document: LabelDocument, values: Mapping[str, Value] | None, fonts: FontLibrary
) -> Scene:
    if values is None:
        values = provisional_values(document)
    nodes = [n for e in document.elements if (n := _node(e, values, fonts))]
    return Scene(document.label.width, document.label.height, nodes)


def canvas_data(scene: Scene, fonts: FontLibrary) -> tuple[dict, dict[str, str]]:
    """The scene as JSON-ready data for the canvas, and the glyph outlines it uses.

    A glyph is [outline key, x, y, scale, color]. The outline key is "<face>:<gid>". The
    canvas draws the outline at (x, y), scaled by `scale` (mm per outline unit).
    """
    outlines: dict[str, str] = {}

    def convert(node: Node) -> dict:
        data: dict = {
            "id": node.id,
            "type": node.kind,
            "x": node.x,
            "y": node.y,
            "rotation": node.rotation,
        }
        if node.kind == "group":
            data["children"] = [convert(c) for c in node.children]
        elif node.text is not None:
            glyphs = []
            for g in node.text.glyphs:
                key = f"{g.face}:{g.gid}"
                if key not in outlines:
                    outlines[key] = fonts.by_key(g.face).outline(g.gid)
                if outlines[key]:  # spaces have no outline
                    scale = g.size * PT_TO_MM / OUTLINE_EM
                    glyphs.append([key, round(g.x, 5), round(g.y, 5), scale, g.color])
            data.update(w=node.width, h=node.height, glyphs=glyphs)
        return data

    data = {"w": scene.width, "h": scene.height, "nodes": [convert(n) for n in scene.nodes]}
    return data, {k: v for k, v in outlines.items() if v}
