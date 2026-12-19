import pytest
import uharfbuzz as hb

from open_label.text.fonts import DEFAULT_FAMILY, FontLibrary
from open_label.text.layout import Span, Style, layout

BOLD = Style(weight=700)
REGULAR = Style()


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def lines_text(result):
    return [result.text[line.start : line.end] for line in result.lines]


def test_bold_and_regular_share_a_baseline(fonts):
    result = layout([Span("Part Number: ", BOLD), Span("PN-0001", REGULAR)], fonts, 100)
    assert len(result.lines) == 1
    glyphs = result.lines[0].glyphs
    assert {g.y for g in glyphs} == {result.lines[0].baseline}
    faces = {g.face for g in glyphs}
    assert len(faces) == 2
    assert fonts.by_key(glyphs[0].face).weight == 700
    assert fonts.by_key(glyphs[-1].face).weight == 400


def test_runs_wrap_together(fonts):
    spans = [Span("Part Number: ", BOLD), Span("PN-0001", REGULAR)]
    wide = layout(spans, fonts, 100).lines[0].width
    result = layout(spans, fonts, wide - 1)
    assert lines_text(result) == ["Part Number: ", "PN-0001"]
    assert result.lines[1].glyphs[0].x == 0
    assert result.lines[1].baseline > result.lines[0].baseline


def test_breaks_inside_a_long_value(fonts):
    result = layout([Span("Hex bolt M6 x 20 zinc plated", REGULAR)], fonts, 20)
    assert len(result.lines) > 1
    assert all(line.width <= 20 for line in result.lines)
    assert "".join(lines_text(result)) == "Hex bolt M6 x 20 zinc plated"


def test_wrap_off_keeps_one_line(fonts):
    result = layout([Span("Hex bolt M6 x 20 zinc plated", REGULAR)], fonts, 10, wrap=False)
    assert len(result.lines) == 1
    assert result.lines[0].width > 10


def test_word_wider_than_the_box_overflows_alone(fonts):
    result = layout([Span("a SUPERCALIFRAGILISTIC b", REGULAR)], fonts, 10)
    assert lines_text(result) == ["a ", "SUPERCALIFRAGILISTIC ", "b"]


def test_newline_starts_a_line_and_empty_lines_have_height(fonts):
    result = layout([Span("one\n\nthree", REGULAR)], fonts, 100)
    assert lines_text(result) == ["one", "", "three"]
    pitch = result.lines[1].baseline - result.lines[0].baseline
    assert pitch == pytest.approx(result.lines[2].baseline - result.lines[1].baseline)
    assert pitch > 0


def test_line_height_follows_the_largest_font(fonts):
    small = layout([Span("x", Style(size=8))], fonts, 100)
    mixed = layout([Span("x", Style(size=8)), Span("Y", Style(size=16))], fonts, 100)
    assert mixed.lines[0].ascent == pytest.approx(2 * small.lines[0].ascent)


def test_font_size_is_in_points(fonts):
    face = fonts.face(DEFAULT_FAMILY)  # the family that layout uses by default
    result = layout([Span("x", Style(size=72))], fonts, 100)
    assert result.lines[0].ascent == pytest.approx(face.ascender * 25.4)


@pytest.mark.parametrize(("align", "factor"), [("left", 0), ("center", 0.5), ("right", 1)])
def test_alignment(fonts, align, factor):
    result = layout([Span("ab ", REGULAR)], fonts, 50, align=align)
    line = result.lines[0]
    assert line.x == pytest.approx((50 - line.width) * factor)
    assert line.glyphs[0].x == pytest.approx(line.x)


@pytest.mark.parametrize(("valign", "factor"), [("top", 0), ("middle", 0.5), ("bottom", 1)])
def test_vertical_alignment(fonts, valign, factor):
    top = layout([Span("ab", REGULAR)], fonts, 50, 20)
    result = layout([Span("ab", REGULAR)], fonts, 50, 20, vertical_align=valign)
    shift = (20 - top.height) * factor
    assert result.lines[0].baseline == pytest.approx(top.lines[0].baseline + shift)
    assert result.lines[0].glyphs[0].y == pytest.approx(result.lines[0].baseline)


def test_kerning_is_applied(fonts):
    pair = layout([Span("AV", REGULAR)], fonts, 100).lines[0].width
    apart = sum(layout([Span(c, REGULAR)], fonts, 100).lines[0].width for c in "AV")
    assert pair < apart


def test_ligatures_are_kept(fonts):
    face = fonts.face(DEFAULT_FAMILY)  # the family that layout uses by default
    buffer = hb.Buffer()
    buffer.add_str("ffi")
    buffer.guess_segment_properties()
    hb.shape(face.hb_font, buffer, {})
    if len(buffer.glyph_infos) == 3:
        pytest.skip(f"{face.typeface.getFamilyName()} has no ffi ligature")
    result = layout([Span("ffi", REGULAR)], fonts, 100)
    assert len(result.glyphs) == len(buffer.glyph_infos)


def test_missing_characters_use_a_fallback_font(fonts):
    face = fonts.face(DEFAULT_FAMILY)  # the family that layout uses by default
    char = next((c for c in "漢ก∰🙂" if not face.has_char(c)), None)
    if char is None or fonts.fallback(face, char) is None:
        pytest.skip("no font without and with a test character")
    result = layout([Span(f"A{char}B", REGULAR)], fonts, 100)
    keys = [g.face for g in result.glyphs]
    assert keys[0] == keys[2] != keys[1]
    assert all(g.gid != 0 for g in result.glyphs)


def test_unknown_family_uses_the_default_font(fonts):
    result = layout([Span("A", Style(family="No Such Family 123"))], fonts, 100)
    assert result.glyphs[0].gid != 0


def test_empty_text(fonts):
    result = layout([], fonts, 50)
    assert len(result.lines) == 1
    assert result.glyphs == []
    assert result.height > 0


def test_same_input_gives_same_glyphs(fonts):
    spans = [Span("Part Number: ", BOLD), Span("PN-0001", REGULAR)]

    def positions(library):
        return [(g.gid, g.x, g.y) for g in layout(spans, library, 30).glyphs]

    assert positions(fonts) == positions(FontLibrary())


def test_glyph_outlines(fonts):
    face = fonts.face(DEFAULT_FAMILY)  # the family that layout uses by default
    gid = layout([Span("H ", REGULAR)], fonts, 50).glyphs[0].gid
    outline = face.outline(gid)
    assert outline.startswith("M") and outline.endswith("Z")
    assert face.outline(face.typeface.unicharToGlyph(ord(" "))) == ""


def test_families_are_sorted_and_unique(fonts):
    families = fonts.families()
    assert families
    assert len(set(families)) == len(families)
    assert families == sorted(families, key=str.casefold)
    assert fonts.face(families[0]).family == families[0]
