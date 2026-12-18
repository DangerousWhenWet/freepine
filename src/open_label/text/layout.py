"""Text layout: HarfBuzz shaping and UAX #14 line breaking, in millimetres (ADR-0011).

Each paragraph is shaped once. Line widths come from the shaped advances, so kerning and
ligatures inside a line are counted. Runs with different styles share baselines and wrap
together.

Limits of this version: left-to-right text only (no UAX #9 bidi); a word wider than the
box stays on its own line and overflows; break opportunities are not tailored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import accumulate
from typing import Literal

import uharfbuzz as hb
from uniseg.linebreak import line_break_boundaries

from open_label.text.fonts import DEFAULT_FAMILY, Face, FontLibrary

PT_TO_MM = 25.4 / 72


@dataclass(frozen=True)
class Style:
    family: str = DEFAULT_FAMILY
    size: float = 10.0  # pt
    weight: int = 400
    italic: bool = False
    color: str = "#000000"


@dataclass(frozen=True)
class Span:
    """Text in one style. `source` identifies where it came from, such as a run index."""

    text: str
    style: Style
    source: int = 0


@dataclass(frozen=True)
class Glyph:
    face: str  # Face.key
    size: float  # pt
    gid: int
    x: float  # mm, glyph origin relative to the box top-left
    y: float  # mm, baseline, positive down
    color: str
    cluster: int  # index of the first character in the full text


@dataclass
class Line:
    start: int  # text index of the first character
    end: int  # text index after the last character, including trailing spaces
    baseline: float  # mm from the box top
    x: float  # mm, offset from alignment
    width: float  # mm, without trailing spaces
    ascent: float  # mm
    descent: float  # mm
    glyphs: list[Glyph] = field(default_factory=list)


@dataclass
class TextLayout:
    text: str
    lines: list[Line]
    height: float  # mm, from the first line top to the last line bottom

    @property
    def glyphs(self) -> list[Glyph]:
        return [g for line in self.lines for g in line.glyphs]


@dataclass(frozen=True)
class _Shaped:
    face: Face
    size: float
    color: str
    gid: int
    cluster: int  # index in the paragraph
    advance: float
    x_offset: float
    y_offset: float


def _shape(text: str, face: Face, size: float, offset: int, color: str) -> list[_Shaped]:
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    buffer.direction = "ltr"
    hb.shape(face.hb_font, buffer, {})
    scale = size * PT_TO_MM / face.upem
    return [
        _Shaped(
            face,
            size,
            color,
            info.codepoint,
            offset + info.cluster,
            pos.x_advance * scale,
            pos.x_offset * scale,
            pos.y_offset * scale,
        )
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
    ]


def _paragraphs(text: str) -> list[tuple[int, int]]:
    ranges, start = [], 0
    for index, char in enumerate(text):
        if char == "\n":
            ranges.append((start, index))
            start = index + 1
    ranges.append((start, len(text)))
    return ranges


def layout(
    spans: list[Span],
    fonts: FontLibrary,
    width: float,
    height: float | None = None,
    *,
    wrap: bool = True,
    align: Literal["left", "center", "right"] = "left",
    vertical_align: Literal["top", "middle", "bottom"] = "top",
    base: Style | None = None,
) -> TextLayout:
    """Lay out styled text in a box `width` mm wide.

    `base` gives the line height of empty lines; by default it is the first span's style.
    With `height`, `vertical_align` positions the lines in the box.
    """
    text = "".join(s.text for s in spans)
    base = base or (spans[0].style if spans else Style())
    starts = list(accumulate((len(s.text) for s in spans), initial=0))

    def style_at(index: int) -> Style:
        for span, start in zip(spans, starts, strict=False):
            if start <= index < start + len(span.text):
                return span.style
        return spans[-1].style if spans else base

    lines: list[Line] = []
    top = 0.0
    for p_start, p_end in _paragraphs(text):
        shaped: list[_Shaped] = []
        for span, s_start in zip(spans, starts, strict=False):
            a, b = max(s_start, p_start), min(s_start + len(span.text), p_end)
            if a >= b:
                continue
            first = fonts.face(span.style.family, span.style.weight, span.style.italic)
            for i0, i1, face in fonts.itemize(text[a:b], first):
                shaped += _shape(
                    text[a + i0 : a + i1], face, span.style.size, a + i0, span.style.color
                )

        # advance of each character position; a cluster's advance sits on its first index
        advance = [0.0] * (p_end - p_start + 1)
        for g in shaped:
            advance[g.cluster - p_start] += g.advance
        pen = list(accumulate(advance, initial=0.0))  # pen[i]: x before character i

        def measure(a: int, b: int, pen: list[float] = pen, p_start: int = p_start) -> float:
            while b > a and text[b - 1].isspace():
                b -= 1
            return pen[b - p_start] - pen[a - p_start]

        paragraph = text[p_start:p_end]
        breaks = [p_start + b for b in line_break_boundaries(paragraph) if b > 0] if wrap else []
        breaks = breaks or [p_end]
        ranges: list[tuple[int, int]] = []
        start = p_start
        while start < p_end:
            end = None
            for b in breaks:
                if b <= start:
                    continue
                if end is None or measure(start, b) <= width:
                    end = b
                    if measure(start, b) > width:
                        break  # one unit wider than the box: it overflows on its own line
                else:
                    break
            assert end is not None
            ranges.append((start, end))
            start = end
        if not ranges:
            ranges.append((p_start, p_start))  # empty paragraph

        for start, end in ranges:
            glyphs = [g for g in shaped if start <= g.cluster < end]
            if glyphs:
                faces = {(g.face, g.size) for g in glyphs}
            else:
                style = style_at(start) if text else base
                faces = {(fonts.face(style.family, style.weight, style.italic), style.size)}
            ascent = max(f.ascender * s * PT_TO_MM for f, s in faces)
            descent = max(f.descender * s * PT_TO_MM for f, s in faces)
            gap = max(f.line_gap * s * PT_TO_MM for f, s in faces)
            line_width = measure(start, end)
            x = {"left": 0.0, "center": (width - line_width) / 2, "right": width - line_width}[
                align
            ]
            baseline = top + ascent
            pen_x = 0.0
            line = Line(start, end, baseline, x, line_width, ascent, descent)
            for g in glyphs:
                line.glyphs.append(
                    Glyph(
                        g.face.key,
                        g.size,
                        g.gid,
                        x + pen_x + g.x_offset,
                        baseline - g.y_offset,
                        g.color,
                        g.cluster,
                    )
                )
                pen_x += g.advance
            lines.append(line)
            top = baseline + descent + gap

    content = lines[-1].baseline + lines[-1].descent if lines else 0.0
    if height is not None and vertical_align != "top":
        shift = (height - content) * (0.5 if vertical_align == "middle" else 1.0)
        for line in lines:
            line.baseline += shift
            line.glyphs = [
                Glyph(g.face, g.size, g.gid, g.x, g.y + shift, g.color, g.cluster)
                for g in line.glyphs
            ]
    return TextLayout(text, lines, content)
