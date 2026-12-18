"""Render the spike cases to PDF (vector, Skia), PNG (Skia raster) and SVG (glyph outlines).

Usage: python render.py OUTDIR
"""

import functools
import json
import sys
import time
from pathlib import Path

import skia
import uharfbuzz as hb
from cases import CASES
from fontTools.pens.svgPathPen import SVGPathPen
from layout import PT_TO_MM, box_height, layout

MM_TO_PT = 72 / 25.4
MARGIN = 2.0  # mm around each box


@functools.cache
def typeface(path: str) -> skia.Typeface:
    return skia.Typeface.MakeFromFile(path)


def skia_font(path: str, size_pt: float, *, aliased: bool = False) -> skia.Font:
    f = skia.Font(typeface(path), size_pt * PT_TO_MM)  # canvas units are mm
    f.setHinting(skia.FontHinting.kNone)
    f.setSubpixel(True)
    f.setLinearMetrics(True)
    f.setEdging(skia.Font.Edging.kAlias if aliased else skia.Font.Edging.kAntiAlias)
    return f


def draw(canvas: skia.Canvas, lines, *, aliased: bool = False) -> None:
    paint = skia.Paint(Color=skia.ColorBLACK, AntiAlias=not aliased)
    for line in lines:
        # one blob run per (font, size) group of consecutive glyphs
        groups: list[list] = []
        for g in line.glyphs:
            if groups and (groups[-1][0].font_path, groups[-1][0].size_pt) == (
                g.font_path,
                g.size_pt,
            ):
                groups[-1].append(g)
            else:
                groups.append([g])
        for grp in groups:
            font = skia_font(grp[0].font_path, grp[0].size_pt, aliased=aliased)
            builder = skia.TextBlobBuilder()
            builder.allocRunPos(font, [g.gid for g in grp], [skia.Point(g.x, g.y) for g in grp])
            blob = builder.make()
            canvas.drawTextBlob(blob, 0, 0, paint)


def case_size(lines, runs, width):
    return width + 2 * MARGIN, box_height(lines, runs) + 2 * MARGIN


def frame(canvas, width, height):
    p = skia.Paint(Color=skia.Color(200, 0, 0), Style=skia.Paint.kStroke_Style, StrokeWidth=0.05)
    canvas.drawRect(skia.Rect.MakeXYWH(0, 0, width, height), p)


def svg_for(lines, w, h) -> str:
    """Glyph outlines as SVG paths, positioned in mm: what the browser canvas would draw."""
    parts = []
    for line in lines:
        for g in line.glyphs:
            font, upem = _hb(g.font_path)
            pen = SVGPathPen(None)
            font.draw_glyph_with_pen(g.gid, pen)
            k = g.size_pt * PT_TO_MM / upem
            if pen.getCommands():
                parts.append(
                    f'<path transform="translate({g.x:.4f},{g.y:.4f}) scale({k:.6f},{-k:.6f})" '
                    f'd="{pen.getCommands()}"/>'
                )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
        f'viewBox="{-MARGIN} {-MARGIN} {w} {h}">{"".join(parts)}</svg>'
    )


@functools.cache
def _hb(path):
    face = hb.Face(hb.Blob.from_file_path(path))
    return hb.Font(face), face.upem


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    stream = skia.FILEWStream(str(out / "cases.pdf"))
    doc = skia.PDF.MakeDocument(stream)
    for name, (runs, width) in CASES.items():
        t0 = time.perf_counter()
        lines = layout(runs, width)
        t_layout = time.perf_counter() - t0
        w, h = case_size(lines, runs, width)

        # PDF page at actual size
        with doc.page(w * MM_TO_PT, h * MM_TO_PT) as c:
            c.scale(MM_TO_PT, MM_TO_PT)
            c.translate(MARGIN, MARGIN)
            frame(c, width, h - 2 * MARGIN)
            draw(c, lines)

        # raster at 180 dpi, no anti-aliasing (thermal printer) and 8x for inspection
        for dpi, aliased, suffix in [(180, True, "180dpi"), (1440, False, "1440dpi")]:
            s = dpi / 25.4
            surf = skia.Surface(round(w * s), round(h * s))
            with surf as c:
                c.clear(skia.ColorWHITE)
                c.scale(s, s)
                c.translate(MARGIN, MARGIN)
                if not aliased:
                    frame(c, width, h - 2 * MARGIN)
                draw(c, lines, aliased=aliased)
            surf.makeImageSnapshot().save(str(out / f"{name}_{suffix}.png"), skia.kPNG)

        (out / f"{name}.svg").write_text(svg_for(lines, w, h))
        report[name] = {
            "box_width_mm": width,
            "layout_ms": round(t_layout * 1000, 2),
            "lines": [
                {
                    "text": "".join(r.text for r in runs)[ln.start : ln.end],
                    "baseline_mm": round(ln.baseline, 4),
                    "width_mm": round(ln.width, 4),
                    "glyphs": [
                        [Path(g.font_path).stem, g.gid, round(g.x, 4), round(g.y, 4), g.cluster]
                        for g in ln.glyphs
                    ],
                }
                for ln in lines
            ],
        }
    doc.close()
    (out / "layout.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    for name, r in report.items():
        print(f"{name:24s} {r['layout_ms']:7.2f} ms  " + " | ".join(l["text"] for l in r["lines"]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
