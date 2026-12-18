"""Issue #67: Skia draws shapes inside their boxes, in PDF and raster alike."""

import pypdfium2 as pdfium
import pytest

from open_label.document.model import (
    Fill,
    Hatch,
    LabelDocument,
    LabelSize,
    LineElement,
    ShapeElement,
    Stroke,
)
from open_label.render.scene import build_scene
from open_label.render.skia_output import to_pdf, to_png
from open_label.text.fonts import FontLibrary

DPI = 254  # 10 pixels per mm


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def render(png_gray, fonts, *elements, width=20, height=20):
    document = LabelDocument(label=LabelSize(width=width, height=height), elements=list(elements))
    return png_gray(to_png(build_scene(document, None, fonts), fonts, DPI))


def test_outline_is_inside_the_box(png_gray, fonts):
    box = ShapeElement(shape="rectangle", x=5, y=5, width=10, height=10, stroke=Stroke(width=1))
    gray = render(png_gray, fonts, box)
    row = gray[100]  # y = 10 mm
    assert row[49] > 250 and row[50] < 5 and row[59] < 5 and row[60] > 250  # 5..6 mm
    assert row[140] < 5 and row[150] > 250  # 14..15 mm, nothing outside


def test_opacity_gives_grey(png_gray, fonts):
    half = ShapeElement(
        shape="rectangle",
        width=20,
        height=20,
        stroke=Stroke(width=0),
        fill=Fill(kind="solid", opacity=0.5),
    )
    assert render(png_gray, fonts, half)[100, 100] == pytest.approx(128, abs=2)


def test_hatch_stays_inside_the_shape(png_gray, fonts):
    dots = ShapeElement(
        shape="ellipse",
        width=20,
        height=20,
        stroke=Stroke(width=0),
        fill=Fill(kind="hatch", hatch=Hatch(pattern="dots", spacing=1, width=0.6)),
    )
    gray = render(png_gray, fonts, dots)
    assert gray[105, 105] < 50  # a dot centre near the middle
    assert gray[:20, :20].min() > 250  # the corner is outside the ellipse


def test_crossing_hatch_lines_keep_their_opacity(png_gray, fonts):
    cross = ShapeElement(
        shape="rectangle",
        width=20,
        height=20,
        stroke=Stroke(width=0),
        fill=Fill(
            kind="hatch", opacity=0.5, hatch=Hatch(pattern="cross", angle=0, spacing=2, width=0.4)
        ),
    )
    gray = render(png_gray, fonts, cross)
    assert gray[100, 100] == pytest.approx(gray[100, 110], abs=3)  # crossing vs single line


def test_line_runs_between_its_end_points(png_gray, fonts):
    line = LineElement(x=2, y=10, dx=16, dy=0, stroke=Stroke(width=1))
    gray = render(png_gray, fonts, line)
    assert gray[100, 25] < 5 and gray[100, 175] < 5
    assert gray[100, 15] > 250 and gray[100, 185] > 250  # butt ends at 2 and 18 mm
    assert gray[110, 100] > 250  # 0.5 mm stroke half-width each side


def test_pdf_and_raster_match(png_gray, fonts):
    elements = [
        ShapeElement(
            shape="polygon",
            sides=5,
            x=1,
            y=1,
            width=8,
            height=8,
            stroke=Stroke(width=0.6, pattern="dashed"),
            fill=Fill(kind="hatch", hatch=Hatch(spacing=0.8)),
        ),
        ShapeElement(shape="ellipse", x=11, y=1, width=8, height=6, stroke=Stroke(width=0.5)),
        LineElement(x=2, y=15, dx=16, dy=2, end_arrow=True, stroke=Stroke(width=0.4)),
    ]
    document = LabelDocument(label=LabelSize(width=20, height=20), elements=elements)
    scene = build_scene(document, None, fonts)
    ours = png_gray(to_png(scene, fonts, 600)) < 128
    page = pdfium.PdfDocument(to_pdf(scene, fonts))[0]
    theirs = page.render(scale=600 / 72).to_numpy()[:, :, 0] < 128
    h, w = min(ours.shape[0], theirs.shape[0]), min(ours.shape[1], theirs.shape[1])
    ours, theirs = ours[:h, :w], theirs[:h, :w]
    assert ours.sum() > 5000
    assert (ours & theirs).sum() / (ours | theirs).sum() > 0.9
