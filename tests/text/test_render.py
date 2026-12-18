"""Issue #11: "**Part Number:** {PartNumber}", the same in canvas data, raster and PDF."""

import io

import pypdfium2 as pdfium
import pytest

from open_label.data.dataset import Value
from open_label.document.model import (
    GroupElement,
    LabelDocument,
    LabelSize,
    LiteralRun,
    StyleOverride,
    TextElement,
    Variable,
    VariableRun,
)
from open_label.render.scene import build_scene, canvas_data, provisional_values
from open_label.render.skia_output import MM_TO_PT, to_pdf, to_png
from open_label.text.fonts import FontLibrary


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def part_label(width=40.0, rotation=0.0) -> LabelDocument:
    part = Variable(id="part", name="PartNumber", provisional="PN-0001")
    text = TextElement(
        id="t",
        x=2,
        y=3,
        rotation=rotation,
        width=width,
        height=10,
        runs=[
            LiteralRun(text="Part Number: ", style=StyleOverride(weight=700)),
            VariableRun(variable=part.id),
        ],
    )
    return LabelDocument(label=LabelSize(width=62, height=29), variables=[part], elements=[text])


def pdf_text_and_boxes(data: bytes):
    page = pdfium.PdfDocument(data)[0]
    textpage = page.get_textpage()
    text = textpage.get_text_range()
    boxes = [textpage.get_charbox(i, loose=True) for i in range(textpage.count_chars())]
    return text, boxes


def test_token_shows_the_value_of_the_record(fonts):
    document = part_label()
    scene = build_scene(document, {"part": Value("PN-0042")}, fonts)
    assert scene.find("t").text.text == "Part Number: PN-0042"
    scene = build_scene(document, None, fonts)
    assert scene.find("t").text.text == "Part Number: PN-0001"
    assert provisional_values(document)["part"].text == "PN-0001"


def test_unknown_values_show_nothing(fonts):
    scene = build_scene(part_label(), {}, fonts)
    assert scene.find("t").text.text == "Part Number: "


def test_pdf_has_the_text_at_the_layout_positions(fonts):
    document = part_label()
    scene = build_scene(document, None, fonts)
    text, boxes = pdf_text_and_boxes(to_pdf(scene, fonts))
    assert text.replace("\r\n", " ").split() == ["Part", "Number:", "PN-0001"]

    line = scene.find("t").text.lines[0]
    first = line.glyphs[0]  # "P" of "Part"
    left, _bottom, _right, _top = boxes[0]
    # loose boxes start at the glyph origin and span the font's ascent and descent
    assert left / MM_TO_PT == pytest.approx(2 + first.x, abs=0.01)
    bottoms = {round(b[1], 2) for b in boxes if b[2] > b[0]}  # PDFium adds empty spaces
    assert len(bottoms) == 1  # bold and regular characters share one baseline


def test_pdf_embeds_font_subsets(fonts):
    data = to_pdf(build_scene(part_label(), None, fonts), fonts)
    assert b"/FontFile2" in data or b"/FontFile3" in data


def test_pdf_and_raster_draw_the_same_pixels(fonts, png_gray):
    """Render the PDF with PDFium and compare it with Skia's raster of the same scene."""
    scene = build_scene(part_label(rotation=8), None, fonts)
    dpi = 600
    ours = png_gray(to_png(scene, fonts, dpi))
    page = pdfium.PdfDocument(to_pdf(scene, fonts))[0]
    theirs = page.render(scale=dpi / 72).to_numpy()[:, :, 0]
    h = min(ours.shape[0], theirs.shape[0])
    w = min(ours.shape[1], theirs.shape[1])
    ink_ours = ours[:h, :w] < 128
    ink_theirs = theirs[:h, :w] < 128
    assert ink_ours.sum() > 1000
    overlap = (ink_ours & ink_theirs).sum() / (ink_ours | ink_theirs).sum()
    assert overlap > 0.9


def test_raster_without_antialiasing_is_black_and_white(fonts, png_gray):
    scene = build_scene(part_label(), None, fonts)
    gray = png_gray(to_png(scene, fonts, 180, antialias=False))
    assert set(gray.flatten().tolist()) == {0, 255}
    assert gray.shape[1] == round(62 * 180 / 25.4)


def test_canvas_data_matches_the_scene(fonts):
    group = GroupElement(id="g", x=10, y=1, rotation=90, children=[])
    document = part_label()
    group.children.append(document.elements.pop())
    document.elements.append(group)
    scene = build_scene(document, None, fonts)
    data, outlines = canvas_data(scene, fonts)
    assert data["w"] == 62
    node = data["nodes"][0]
    assert (node["type"], node["rotation"]) == ("group", 90)
    text = node["children"][0]
    layout_glyphs = [g for g in scene.find("t").text.glyphs if fonts.by_key(g.face).outline(g.gid)]
    assert [(g[1], g[2]) for g in text["glyphs"]] == [
        (round(g.x, 5), round(g.y, 5)) for g in layout_glyphs
    ]
    assert set(outlines) == {g[0] for g in text["glyphs"]}
    assert all(d.startswith("M") for d in outlines.values())


def test_png_is_valid(fonts):
    data = to_png(build_scene(part_label(), None, fonts), fonts, 96)
    assert data.startswith(b"\x89PNG")
    assert io.BytesIO(data).getbuffer().nbytes > 100


@pytest.mark.parametrize(("width", "height"), [(62, 29), (50, 12), (101.6, 152.4), (25.3, 7.7)])
def test_pdf_page_is_exactly_the_label_size(fonts, width, height):
    document = part_label()
    document.label = LabelSize(width=width, height=height)
    page = pdfium.PdfDocument(to_pdf(build_scene(document, None, fonts), fonts))[0]
    assert page.get_mediabox() == pytest.approx(
        (0, 0, width * MM_TO_PT, height * MM_TO_PT), abs=0.001
    )


def test_pdf_has_one_page_per_scene_and_keeps_positions(fonts):
    document = part_label()
    scenes = [build_scene(document, {"part": Value(f"PN-{n}")}, fonts) for n in range(3)]
    data = to_pdf(scenes, fonts)
    pdf = pdfium.PdfDocument(data)
    assert len(pdf) == 3
    assert "PN-2" in pdf[2].get_textpage().get_text_range()
    # the text keeps its distance from the top edge: 3 mm plus the ascent
    line = scenes[0].find("t").text.lines[0]
    top = pdf[0].get_textpage().get_charbox(0, loose=True)[3]
    assert pdf[0].get_height() - top == pytest.approx(
        (3 + line.baseline - line.ascent) * MM_TO_PT, abs=0.3
    )


def test_output_has_no_editor_marks(fonts, png_gray):
    """The canvas draws a label border and error boxes; output never does."""
    scene = build_scene(LabelDocument(label=LabelSize(width=20, height=10)), None, fonts)
    assert (png_gray(to_png(scene, fonts, 300)) == 255).all()
    page = pdfium.PdfDocument(to_pdf(scene, fonts))[0]
    assert (page.render(scale=2).to_numpy() == 255).all()
