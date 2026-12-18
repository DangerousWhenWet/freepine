"""Build the test scene for spike #5 from the spike #4 layout engine.

Run with the spike #4 venv: python make_scene.py > scene.json
Units: mm. Element x/y are the top-left corner in parent coordinates. Rotation in degrees
around the element origin (top-left).
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "04-text-layout"))

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from layout import PT_TO_MM, Run, Style, box_height, layout

NOTO = "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"
NOTO_B = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"
glyphs: dict[str, str] = {}
_fonts: dict[str, tuple] = {}


def outline(path: str, gid: int) -> str:
    key = f"{Path(path).stem}:{gid}"
    if key not in glyphs:
        if path not in _fonts:
            face = hb.Face(hb.Blob.from_file_path(path))
            _fonts[path] = (hb.Font(face), face.upem)
        font, _ = _fonts[path]
        pen = SVGPathPen(None)
        font.draw_glyph_with_pen(gid, pen)
        glyphs[key] = pen.getCommands()
    return key


def text_element(eid, x, y, runs, width, **kw):
    lines = layout(runs, width)
    out = []
    for ln in lines:
        for g in ln.glyphs:
            key = outline(g.font_path, g.gid)
            upem = _fonts[g.font_path][1]
            if glyphs[key]:
                out.append([key, round(g.x, 4), round(g.y, 4), g.size_pt * PT_TO_MM / upem])
    caret_lines = [
        {"baseline": ln.baseline, "carets": [[i, round(cx, 4)] for i, cx in ln.carets]}
        for ln in lines
    ]
    size = runs[0].style.size_pt * PT_TO_MM
    return {
        "id": eid,
        "type": "text",
        "x": x,
        "y": y,
        "rotation": 0,
        "scaleX": 1,
        "scaleY": 1,
        "w": width,
        "h": round(box_height(lines, runs), 4),
        "glyphs": out,
        "lines": caret_lines,
        "ascent": size * 1.07,
        "descent": size * 0.29,
        **kw,
    }


def qr_element(eid, x, y, size_mm, n=25, seed=1):
    """Fake QR-like matrix (finder patterns + random modules) as one path in mm."""
    rnd = random.Random(seed)
    m = size_mm / n
    cells = set()
    for i in range(n):
        for j in range(n):
            finder = any(
                0 <= i - fi < 7 and 0 <= j - fj < 7 for fi, fj in [(0, 0), (0, n - 7), (n - 7, 0)]
            )
            if finder:
                a, b = (i - (n - 7) if i >= n - 7 else i), (j - (n - 7) if j >= n - 7 else j)
                ring = max(abs(a - 3), abs(b - 3))
                if ring in (0, 1, 3):
                    cells.add((i, j))
            elif rnd.random() < 0.5:
                cells.add((i, j))
    d = "".join(f"M{j * m:.4f} {i * m:.4f}h{m:.4f}v{m:.4f}h{-m:.4f}z" for i, j in sorted(cells))
    return {
        "id": eid,
        "type": "path",
        "x": x,
        "y": y,
        "rotation": 0,
        "scaleX": 1,
        "scaleY": 1,
        "w": size_mm,
        "h": size_mm,
        "d": d,
    }


def rect(eid, x, y, w, h, **kw):
    return {
        "id": eid,
        "type": "rect",
        "x": x,
        "y": y,
        "rotation": 0,
        "scaleX": 1,
        "scaleY": 1,
        "w": w,
        "h": h,
        "stroke": 0.3,
        "radius": 1.5,
        **kw,
    }


def group(eid, x, y, children, **kw):
    return {
        "id": eid,
        "type": "group",
        "x": x,
        "y": y,
        "rotation": 0,
        "scaleX": 1,
        "scaleY": 1,
        "children": children,
        **kw,
    }


def label(prefix: str, n: int):
    """One 62 x 29 mm label: title text, a nested group (frame + caption + QR), a rotated tag."""
    return [
        text_element(
            f"{prefix}title",
            3,
            2.5,
            [Run("Part Number: ", Style(NOTO_B, 9)), Run(f"PN-{4217 + n:06d}-A", Style(NOTO, 9))],
            36,
        ),
        group(
            f"{prefix}grp",
            40,
            3,
            [
                rect(f"{prefix}frame", 0, 0, 19, 23),
                qr_element(f"{prefix}qr", 2, 2, 15, seed=n),
                group(
                    f"{prefix}inner",
                    1,
                    17.5,
                    [
                        text_element(
                            f"{prefix}cap", 0, 0, [Run("scan for docs", Style(NOTO, 6))], 17
                        ),
                    ],
                ),
            ],
        ),
        text_element(
            f"{prefix}desc",
            3,
            12,
            [Run("M3x8 socket head cap screw, A2 stainless, ISO 4762", Style(NOTO, 7))],
            34,
        ),
        {
            **text_element(f"{prefix}tag", 5, 26, [Run("BIN 14", Style(NOTO_B, 8))], 20),
            "rotation": -8,
        },
    ]


single = {"w": 62, "h": 29, "elements": label("", 0)}
sheet_elems = []
for r in range(10):
    for c in range(3):
        k = r * 3 + c
        sheet_elems.append(group(f"L{k}", 5 + c * 66, 10 + r * 30, label(f"L{k}_", k)))
sheet = {"w": 205, "h": 315, "elements": sheet_elems}
json.dump({"glyphs": glyphs, "scenes": {"label": single, "sheet": sheet}}, sys.stdout)
