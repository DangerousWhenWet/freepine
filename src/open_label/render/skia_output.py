"""Draw a scene with Skia: PDF at actual size and raster images at device resolution."""

from __future__ import annotations

import functools
import io
import math
from collections.abc import Sequence
from itertools import groupby

import pypdf
import skia

from open_label.render.scene import Node, Scene
from open_label.text.fonts import Face, FontLibrary
from open_label.text.layout import PT_TO_MM

MM_TO_PT = 72 / 25.4


@functools.cache
def _color(hex_color: str) -> int:
    value = int(hex_color[1:], 16)
    return skia.Color((value >> 16) & 255, (value >> 8) & 255, value & 255)


def _font(face: Face, size_pt: float, antialias: bool) -> skia.Font:
    font = skia.Font(face.typeface, size_pt * PT_TO_MM)  # canvas units are mm
    font.setHinting(skia.FontHinting.kNone)
    font.setSubpixel(True)
    font.setLinearMetrics(True)
    font.setEdging(skia.Font.Edging.kAntiAlias if antialias else skia.Font.Edging.kAlias)
    return font


def _draw_node(canvas: skia.Canvas, node: Node, fonts: FontLibrary, antialias: bool) -> None:
    canvas.save()
    canvas.translate(node.x, node.y)
    canvas.rotate(node.rotation)
    if node.text is not None:
        glyphs = node.text.glyphs
        for (face_key, size, color), group in groupby(
            glyphs, key=lambda g: (g.face, g.size, g.color)
        ):
            run = list(group)
            builder = skia.TextBlobBuilder()
            builder.allocRunPos(
                _font(fonts.by_key(face_key), size, antialias),
                [g.gid for g in run],
                [skia.Point(g.x, g.y) for g in run],
            )
            paint = skia.Paint(Color=_color(color), AntiAlias=antialias)
            canvas.drawTextBlob(builder.make(), 0, 0, paint)
    if node.symbol is not None:
        _draw_barcode(canvas, node, antialias)
    for child in node.children:
        _draw_node(canvas, child, fonts, antialias)
    canvas.restore()


def _draw_barcode(canvas: skia.Canvas, node: Node, antialias: bool) -> None:
    """All dark modules as one path, so adjacent modules have no seams."""
    assert node.symbol is not None
    m, q = node.module, node.quiet_zone
    path = skia.Path()
    for row, column, length in node.symbol.runs():
        path.addRect(skia.Rect.MakeXYWH((q + column) * m, (q + row) * m, length * m, m))
    canvas.drawPath(path, skia.Paint(Color=skia.ColorBLACK, AntiAlias=antialias))


def draw(canvas: skia.Canvas, scene: Scene, fonts: FontLibrary, antialias: bool = True) -> None:
    """Draw the scene on a canvas whose units are millimetres."""
    for node in scene.nodes:
        _draw_node(canvas, node, fonts, antialias)


def to_pdf(scenes: Scene | Sequence[Scene], fonts: FontLibrary) -> bytes:
    """A PDF with one page per scene, each exactly the size of its label.

    Text stays text, with embedded font subsets. Skia rounds page sizes to whole points,
    so each label is drawn at the bottom-left of a page rounded up, and the MediaBox is
    then set to the exact label size, with its origin at (0, 0).
    """
    if isinstance(scenes, Scene):
        scenes = [scenes]
    stream = skia.DynamicMemoryWStream()
    document = skia.PDF.MakeDocument(stream, skia.PDF.Metadata({"Creator": "open-label"}))
    boxes = []
    for scene in scenes:
        width, height = scene.width * MM_TO_PT, scene.height * MM_TO_PT
        page_width, page_height = math.ceil(width), math.ceil(height)
        canvas = document.beginPage(page_width, page_height)
        canvas.translate(0, page_height - height)  # the label at the bottom-left corner
        canvas.scale(MM_TO_PT, MM_TO_PT)
        draw(canvas, scene, fonts)
        document.endPage()
        boxes.append((0, 0, width, height))
    document.close()

    reader = pypdf.PdfReader(io.BytesIO(stream.detachAsData().bytes()))
    writer = pypdf.PdfWriter(clone_from=reader)
    for page, box in zip(writer.pages, boxes, strict=True):
        page.mediabox = pypdf.generic.RectangleObject([round(v, 4) for v in box])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def to_png(scene: Scene, fonts: FontLibrary, dpi: float, antialias: bool = True) -> bytes:
    """A PNG of the label on white. Without anti-aliasing, pixels are black or white."""
    scale = dpi / 25.4
    surface = skia.Surface(max(1, round(scene.width * scale)), max(1, round(scene.height * scale)))
    with surface as canvas:
        canvas.clear(skia.ColorWHITE)
        canvas.scale(scale, scale)
        draw(canvas, scene, fonts, antialias)
    return surface.makeImageSnapshot().encodeToData().bytes()
