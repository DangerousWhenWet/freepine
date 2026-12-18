"""Draw a scene with Skia: PDF at actual size and raster images at device resolution."""

from __future__ import annotations

import functools
import io
import math
from collections.abc import Sequence
from itertools import groupby

import pypdf
import skia

from open_label.render import images
from open_label.render.geometry import MITER_LIMIT, Command, Op
from open_label.render.scene import Node, Scene
from open_label.text.fonts import Face, FontLibrary
from open_label.text.layout import PT_TO_MM

MM_TO_PT = 72 / 25.4


@functools.cache
def _color(hex_color: str) -> int:
    value = int(hex_color[1:], 16)
    return skia.Color((value >> 16) & 255, (value >> 8) & 255, value & 255)


def _with_opacity(hex_color: str, opacity: float) -> int:
    return skia.ColorSetA(_color(hex_color), round(opacity * 255))


def _path(commands: list[Command]) -> skia.Path:
    path = skia.Path()
    for command in commands:
        kind = command[0]
        if kind == "M":
            path.moveTo(command[1], command[2])
        elif kind == "L":
            path.lineTo(command[1], command[2])
        elif kind == "C":
            path.cubicTo(*command[1:7])
        else:
            path.close()
    return path


def _draw_op(canvas: skia.Canvas, op: Op, antialias: bool) -> None:
    """One operation from geometry.py, the same way the editor canvas draws it."""
    if op.path is not None:
        path = _path(op.path)
    elif op.segments is not None:
        path = skia.Path()
        s = op.segments
        for i in range(0, len(s), 4):
            path.moveTo(s[i], s[i + 1])
            path.lineTo(s[i + 2], s[i + 3])
    else:
        assert op.dots is not None
        path = skia.Path()
        for i in range(0, len(op.dots), 2):
            path.addCircle(op.dots[i], op.dots[i + 1], op.radius)
    canvas.save()
    if op.clip is not None:
        canvas.clipPath(_path(op.clip), doAntiAlias=antialias)
    if op.fill is not None:
        paint = skia.Paint(Color=_with_opacity(op.fill, op.opacity), AntiAlias=antialias)
        canvas.drawPath(path, paint)
    if op.stroke is not None:
        paint = skia.Paint(
            Color=_with_opacity(op.stroke, op.opacity),
            AntiAlias=antialias,
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=op.width,
            StrokeCap=skia.Paint.kRound_Cap if op.cap == "round" else skia.Paint.kButt_Cap,
            StrokeJoin=skia.Paint.kRound_Join if op.join == "round" else skia.Paint.kMiter_Join,
            StrokeMiter=MITER_LIMIT,
        )
        if op.dash:
            paint.setPathEffect(skia.DashPathEffect.Make(op.dash, 0))
        canvas.drawPath(path, paint)
    canvas.restore()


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
    for op in node.ops:
        _draw_op(canvas, op, antialias)
    if node.image is not None:
        source = node.image
        images.draw(
            canvas,
            source.sha256,
            source.media_type,
            source.data,
            node.width,
            node.height,
            antialias,
        )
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

    Text stays text, with embedded font subsets.
    """
    if isinstance(scenes, Scene):
        scenes = [scenes]
    return pages_to_pdf([(s.width, s.height, [(s, IDENTITY)]) for s in scenes], fonts)


IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def pages_to_pdf(
    pages: Sequence[tuple[float, float, Sequence[tuple[Scene, Sequence[float]]]]],
    fonts: FontLibrary,
    dots_dpi: float | None = None,
) -> bytes:
    """A PDF with one page per entry: (page width, page height, [(scene, transform)]).

    Sizes are in mm. A transform maps a scene's mm to the page's mm, both with the
    origin at the top left (Skia matrix values: scale_x, skew_x, trans_x, skew_y, scale_y,
    trans_y). The page clips what falls outside it.

    With `dots_dpi`, each page is drawn as black and white dots at that resolution
    (render/dots.py, ADR-0023): one image whose pixels are the printer's dots, from the
    page's top-left corner.

    Skia rounds page sizes to whole points, so each page is drawn at the bottom-left of a
    page rounded up, and the MediaBox is then set to the exact size, origin (0, 0).
    """
    stream = skia.DynamicMemoryWStream()
    document = skia.PDF.MakeDocument(stream, skia.PDF.Metadata({"Creator": "OpenLabel"}))
    boxes = []
    for page_w, page_h, placed in pages:
        width, height = page_w * MM_TO_PT, page_h * MM_TO_PT
        rounded_w, rounded_h = math.ceil(width), math.ceil(height)
        canvas = document.beginPage(rounded_w, rounded_h)
        canvas.translate(0, rounded_h - height)  # the page at the bottom-left corner
        canvas.scale(MM_TO_PT, MM_TO_PT)
        canvas.clipRect(skia.Rect.MakeWH(page_w, page_h))
        if dots_dpi is not None:
            from open_label.render.dots import dots_image, page_dots

            image = dots_image(page_dots(page_w, page_h, placed, fonts, dots_dpi))
            size = 25.4 / dots_dpi
            canvas.drawImageRect(
                image,
                skia.Rect.MakeWH(image.width() * size, image.height() * size),
                skia.SamplingOptions(skia.FilterMode.kNearest),
            )
        for scene, transform in placed if dots_dpi is None else ():
            canvas.save()
            canvas.concat(skia.Matrix.MakeAll(*transform, 0, 0, 1))
            draw(canvas, scene, fonts)
            canvas.restore()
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
