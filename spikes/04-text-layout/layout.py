"""Spike #4: minimal text layout in Python (HarfBuzz shaping + UAX #14 line breaking).

Not production code. Units: millimetres. Font size in points.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field

import uharfbuzz as hb
from uniseg.linebreak import line_break_boundaries

PT_TO_MM = 25.4 / 72


@dataclass(frozen=True)
class Style:
    font_path: str
    size_pt: float
    direction: str = "ltr"  # one direction per run; full UAX #9 bidi is out of scope here


@dataclass
class Run:
    text: str
    style: Style


@dataclass
class Glyph:
    font_path: str
    size_pt: float
    gid: int
    x: float  # mm, pen position of the glyph origin, relative to the box top-left
    y: float  # mm, baseline, positive down
    cluster: int  # index into the full text


@dataclass
class Line:
    start: int
    end: int
    baseline: float  # mm from box top
    width: float  # mm, without trailing spaces
    glyphs: list[Glyph] = field(default_factory=list)
    carets: list[tuple[int, float]] = field(default_factory=list)  # (text index, x mm)


@functools.cache
def _hb_font(path: str) -> tuple[hb.Font, int]:
    blob = hb.Blob.from_file_path(path)
    face = hb.Face(blob)
    font = hb.Font(face)
    return font, face.upem


def _extents_mm(style: Style) -> tuple[float, float, float]:
    font, upem = _hb_font(style.font_path)
    e = font.get_font_extents("ltr")
    k = style.size_pt * PT_TO_MM / upem
    return e.ascender * k, -e.descender * k, e.line_gap * k


def _shape(text: str, style: Style, features: dict | None = None):
    """Shape text; return (gid, cluster, x_advance_mm, x_offset_mm, y_offset_mm) in visual order."""
    font, upem = _hb_font(style.font_path)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    buf.direction = style.direction
    hb.shape(font, buf, features or {})
    k = style.size_pt * PT_TO_MM / upem
    return [
        (info.codepoint, info.cluster, pos.x_advance * k, pos.x_offset * k, pos.y_offset * k)
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions, strict=True)
    ]


def _spans(runs: list[Run]) -> list[tuple[int, int, Style]]:
    spans, i = [], 0
    for r in runs:
        spans.append((i, i + len(r.text), r.style))
        i += len(r.text)
    return spans


def _width(text: str, spans, start: int, end: int, *, trim: bool) -> float:
    """Advance width of text[start:end], shaping each style span separately."""
    if trim:
        while end > start and text[end - 1].isspace():
            end -= 1
    w = 0.0
    for s0, s1, style in spans:
        a, b = max(s0, start), min(s1, end)
        if a < b:
            w += sum(g[2] for g in _shape(text[a:b], style))
    return w


def layout(runs: list[Run], box_width_mm: float) -> list[Line]:
    text = "".join(r.text for r in runs)
    spans = _spans(runs)
    breaks = [b for b in line_break_boundaries(text) if b > 0]

    # Greedy line filling at UAX #14 opportunities. Widths come from shaping the candidate
    # line, so kerning and ligatures inside the line are counted.
    lines_idx: list[tuple[int, int]] = []
    start = 0
    while start < len(text):
        best = None
        for b in breaks:
            if b <= start:
                continue
            if _width(text, spans, start, b, trim=True) <= box_width_mm or best is None:
                best = b
                if _width(text, spans, start, b, trim=True) > box_width_mm:
                    break  # a single unit wider than the box: overflow, keep it alone
            else:
                break
        lines_idx.append((start, best))
        start = best

    lines: list[Line] = []
    y = 0.0
    for start, end in lines_idx:
        asc = desc = gap = 0.0
        for s0, s1, style in spans:
            if max(s0, start) < min(s1, end):
                a, d, g = _extents_mm(style)
                asc, desc, gap = max(asc, a), max(desc, d), max(gap, g)
        baseline = y + asc
        line = Line(start, end, baseline, _width(text, spans, start, end, trim=True))
        x = 0.0
        for s0, s1, style in spans:
            a, b = max(s0, start), min(s1, end)
            if a >= b:
                continue
            seg = _shape(text[a:b], style)
            for gid, cl, adv, xo, yo in seg:
                line.glyphs.append(
                    Glyph(style.font_path, style.size_pt, gid, x + xo, baseline - yo, a + cl)
                )
                line.carets.append((a + cl, x))
                x += adv
        line.carets.append((end, x))
        lines.append(line)
        y = baseline + desc + gap
    return lines


def box_height(lines: list[Line], runs: list[Run]) -> float:
    if not lines:
        return 0.0
    _, desc, _ = _extents_mm(runs[-1].style)
    return lines[-1].baseline + desc
