"""Draw a scene with Skia: PDF at actual size and raster images at device resolution."""

from __future__ import annotations

import functools
import io
import math
from collections.abc import Sequence
from itertools import groupby

import pypdf
import skia

from freepine.render import images
from freepine.render.geometry import MITER_LIMIT, Command, Op
from freepine.render.scene import Node, Scene
from freepine.text.fonts import Face, FontLibrary
from freepine.text.layout import PT_TO_MM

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


Contour = tuple[list[tuple[str, list[float]]], bool]  # [(verb, device points)], closed


def _device_contours(op: Op, matrix: skia.Matrix) -> list[Contour]:
    """The op's path in device pixels, as contours of ("L" or "C", points) after a start
    point stored as ("M", [x, y])."""

    def to_device(xs: Sequence[float]) -> list[float]:
        out: list[float] = []
        for i in range(0, len(xs), 2):
            point = matrix.mapXY(xs[i], xs[i + 1])
            out += [point.x(), point.y()]
        return out

    contours: list[Contour] = []
    if op.segments is not None:
        s = op.segments
        return [([("M", to_device(s[i : i + 2])), ("L", to_device(s[i + 2 : i + 4]))], False)
                for i in range(0, len(s), 4)]  # fmt: skip
    assert op.path is not None
    for command in op.path:
        kind = command[0]
        if kind == "M":
            contours.append(([("M", to_device(command[1:3]))], False))
        elif kind in ("L", "C"):
            contours[-1][0].append((kind, to_device(command[1:])))
        elif contours:
            contours[-1] = (contours[-1][0], True)
    return contours


def _contour_path(contours: list[Contour]) -> skia.Path:
    path = skia.Path()
    for parts, closed in contours:
        for verb, p in parts:
            if verb == "M":
                path.moveTo(*p)
            elif verb == "L":
                path.lineTo(*p)
            else:
                path.cubicTo(*p)
        if closed:
            path.close()
    return path


def _snap_stroke(contours: list[Contour], dots: int) -> list[Contour]:
    """Straight contours with their points on the dot grid: on dot centres for an odd
    width, on dot edges for an even one, so a line covers exactly `dots` dots."""
    shift = 0.5 if dots % 2 else 0.0
    out: list[Contour] = []
    for parts, closed in contours:
        if all(verb != "C" for verb, _ in parts):
            parts = [(verb, [round(v - shift) + shift for v in p]) for verb, p in parts]
        out.append((parts, closed))
    return out


def _snap_fill(contours: list[Contour]) -> list[Contour]:
    """Each contour stretched a little so that its bounds are on dot edges and at least
    one dot wide and high. Rectangles fill exactly whole dots; nothing thin disappears."""
    out: list[Contour] = []
    for parts, closed in contours:
        xs = [v for _, p in parts for v in p[0::2]]
        ys = [v for _, p in parts for v in p[1::2]]
        maps = []
        for values in (xs, ys):
            low, high = min(values), max(values)
            start = math.floor(low + 0.5) if high - low >= 1 else math.floor((low + high) / 2)
            end = max(start + 1, math.floor(high + 0.5))
            span = high - low
            maps.append((low, span, start, end))

        def fit(v: float, m: tuple[float, float, int, int]) -> float:
            low, span, start, end = m
            return start + (v - low) / span * (end - start) if span else (start + end) / 2

        out.append(
            (
                [(verb, [fit(v, maps[i % 2]) for i, v in enumerate(p)]) for verb, p in parts],
                closed,
            )
        )
    return out


def _draw_op_snapped(canvas: skia.Canvas, op: Op) -> None:
    """An op for a black-only printer (#81): drawn in device pixels, without smoothing,
    with strokes a whole number of dots wide and no feature thinner than one dot."""
    matrix = canvas.getTotalMatrix()
    scale = math.sqrt(
        abs(matrix.getScaleX() * matrix.getScaleY() - matrix.getSkewX() * matrix.getSkewY())
    )
    canvas.save()
    if op.clip is not None:
        canvas.clipPath(_path(op.clip), doAntiAlias=False)
    canvas.resetMatrix()
    if op.dots is not None:
        radius = max(0.5, op.radius * scale)
        path = skia.Path()
        for i in range(0, len(op.dots), 2):
            point = matrix.mapXY(op.dots[i], op.dots[i + 1])
            # A dot of one pixel's size sits on a pixel centre.
            path.addCircle(math.floor(point.x()) + 0.5, math.floor(point.y()) + 0.5, radius)
        if op.fill is not None:
            canvas.drawPath(path, skia.Paint(Color=_with_opacity(op.fill, op.opacity)))
        canvas.restore()
        return
    contours = _device_contours(op, matrix)
    if op.fill is not None:
        paint = skia.Paint(Color=_with_opacity(op.fill, op.opacity))
        canvas.drawPath(_contour_path(_snap_fill(contours)), paint)
    if op.stroke is not None:
        dots = max(1, round(op.width * scale))
        paint = skia.Paint(
            Color=_with_opacity(op.stroke, op.opacity),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=dots,
            StrokeCap=skia.Paint.kRound_Cap if op.cap == "round" else skia.Paint.kButt_Cap,
            StrokeJoin=skia.Paint.kRound_Join if op.join == "round" else skia.Paint.kMiter_Join,
            StrokeMiter=MITER_LIMIT,
        )
        if op.dash:
            paint.setPathEffect(skia.DashPathEffect.Make([d * scale for d in op.dash], 0))
        canvas.drawPath(_contour_path(_snap_stroke(contours, dots)), paint)
    canvas.restore()


def _draw_op(canvas: skia.Canvas, op: Op, antialias: bool, snap: bool = False) -> None:
    """One operation from geometry.py, the same way the editor canvas draws it. With
    `snap`, it is fitted to the device's dots instead (_draw_op_snapped)."""
    if snap:
        _draw_op_snapped(canvas, op)
        return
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


@functools.cache
def _outlined(face: Face) -> bool:
    """True when the face's licence does not permit a font subset in a PDF (ADR-0024)."""
    from freepine.text.embedding import fs_type, pdf_refusal

    return pdf_refusal(fs_type(face.typeface)) is not None


def _draw_outlines(canvas: skia.Canvas, font: skia.Font, run: list, paint: skia.Paint) -> None:
    """Glyphs as filled paths instead of text."""
    for glyph in run:
        path = font.getPath(glyph.gid)
        if path is not None:
            path.offset(glyph.x, glyph.y)
            canvas.drawPath(path, paint)


def _draw_node(
    canvas: skia.Canvas,
    node: Node,
    fonts: FontLibrary,
    antialias: bool,
    snap: bool = False,
    pdf: bool = False,
) -> None:
    canvas.save()
    canvas.translate(node.x, node.y)
    canvas.rotate(node.rotation)
    if node.kind == "cell":  # a table cell: its fill is below the text, and both are clipped
        canvas.clipRect(skia.Rect.MakeWH(node.width, node.height), doAntiAlias=antialias)
        for op in node.ops:
            _draw_op(canvas, op, antialias, snap)
    if node.text is not None:
        glyphs = node.text.glyphs
        for (face_key, size, color), group in groupby(
            glyphs, key=lambda g: (g.face, g.size, g.color)
        ):
            run = list(group)
            face = fonts.by_key(face_key)
            font = _font(face, size, antialias)
            paint = skia.Paint(Color=_color(color), AntiAlias=antialias)
            if pdf and _outlined(face):
                _draw_outlines(canvas, font, run, paint)
                continue
            builder = skia.TextBlobBuilder()
            builder.allocRunPos(font, [g.gid for g in run], [skia.Point(g.x, g.y) for g in run])
            canvas.drawTextBlob(builder.make(), 0, 0, paint)
    if node.symbol is not None:
        _draw_barcode(canvas, node, antialias)
    for op in node.ops if node.kind != "cell" else ():
        _draw_op(canvas, op, antialias, snap)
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
            node.fit,
        )
    for child in node.children:
        _draw_node(canvas, child, fonts, antialias, snap, pdf)
    canvas.restore()


def _draw_barcode(canvas: skia.Canvas, node: Node, antialias: bool) -> None:
    """All dark modules as one path, so adjacent modules have no seams."""
    assert node.symbol is not None
    m, q = node.module, node.quiet_zone
    path = skia.Path()
    for x, y, w, h in node.symbol.rectangles():
        path.addRect(skia.Rect.MakeXYWH((q + x) * m, (q + y) * m, w * m, h * m))
    canvas.drawPath(path, skia.Paint(Color=skia.ColorBLACK, AntiAlias=antialias))


def draw(
    canvas: skia.Canvas,
    scene: Scene,
    fonts: FontLibrary,
    antialias: bool = True,
    snap: bool = False,
    pdf: bool = False,
) -> None:
    """Draw the scene on a canvas whose units are millimetres. With `snap`, the canvas is
    a device bitmap: shapes and lines are fitted to its pixels, without smoothing (#81).
    With `pdf`, text in a face whose licence does not permit a PDF subset is drawn as
    outlines (ADR-0024)."""
    for node in scene.nodes:
        _draw_node(canvas, node, fonts, antialias and not snap, snap, pdf)


def to_pdf(scenes: Scene | Sequence[Scene], fonts: FontLibrary) -> bytes:
    """A PDF with one page per scene, each exactly the size of its label.

    Text stays text, with embedded font subsets, except in faces whose licence does not
    permit that: they become outlines (ADR-0024).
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
    document = skia.PDF.MakeDocument(stream, skia.PDF.Metadata({"Creator": "Freepine"}))
    boxes = []
    for page_w, page_h, placed in pages:
        width, height = page_w * MM_TO_PT, page_h * MM_TO_PT
        rounded_w, rounded_h = math.ceil(width), math.ceil(height)
        canvas = document.beginPage(rounded_w, rounded_h)
        canvas.translate(0, rounded_h - height)  # the page at the bottom-left corner
        canvas.scale(MM_TO_PT, MM_TO_PT)
        canvas.clipRect(skia.Rect.MakeWH(page_w, page_h))
        if dots_dpi is not None:
            from freepine.render.dots import dots_image, page_dots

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
            draw(canvas, scene, fonts, pdf=True)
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
