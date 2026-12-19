"""Issue #12: a QR or Data Matrix element bound to a variable, decoded from the output."""

import numpy as np
import pypdfium2 as pdfium
import pytest
import zxingcpp

from open_label.data.dataset import Value
from open_label.document.model import (
    BarcodeElement,
    LabelDocument,
    LiteralPart,
    Media,
    Variable,
    VariablePart,
)
from open_label.render.scene import build_scene, canvas_data
from open_label.render.skia_output import to_pdf, to_png
from open_label.text.fonts import FontLibrary


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def label(symbology="qr", module=0.5, rotation=0.0, quiet=4) -> LabelDocument:
    part = Variable(id="part", name="PartNumber", provisional="PN-0001")
    code = BarcodeElement(
        id="code",
        x=3 if rotation == 0 else 25,
        y=2,
        rotation=rotation,
        symbology=symbology,
        data=[LiteralPart(text="PN:"), VariablePart(variable=part.id)],
        module_size=module,
        quiet_zone=quiet,
    )
    return LabelDocument(media=Media(width=40, height=25), variables=[part], elements=[code])


def decode(gray: np.ndarray) -> list[str]:
    return [r.text for r in zxingcpp.read_barcodes(np.ascontiguousarray(gray))]


@pytest.mark.parametrize("symbology", ["qr", "datamatrix"])
def test_bound_value_is_encoded_and_decodes_from_the_raster(fonts, symbology, png_gray):
    document = label(symbology)
    scene = build_scene(document, {"part": Value("PN-0042")}, fonts, dpi=180)
    gray = png_gray(to_png(scene, fonts, 180, antialias=False))
    assert decode(gray) == ["PN:PN-0042"]


@pytest.mark.parametrize("dpi", [180, 203, 300])
def test_modules_are_whole_dots(fonts, dpi, png_gray):
    scene = build_scene(label(module=0.5), None, fonts, dpi=dpi)
    node = scene.find("code")
    dots = round(0.5 * dpi / 25.4)
    assert node.module * dpi / 25.4 == pytest.approx(dots)

    gray = png_gray(to_png(scene, fonts, dpi, antialias=False))
    dark = gray < 128
    rows = np.flatnonzero(dark.any(axis=1))
    cols = np.flatnonzero(dark.any(axis=0))
    symbol = dark[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]
    assert symbol.shape == (node.symbol.rows * dots, node.symbol.columns * dots)
    # every module is a solid dots x dots square
    blocks = symbol.reshape(node.symbol.rows, dots, node.symbol.columns, dots)
    assert (blocks.all(axis=(1, 3)) == blocks.any(axis=(1, 3))).all()
    assert (blocks.any(axis=(1, 3)) == node.symbol.modules).all()


def test_size_includes_the_quiet_zone(fonts):
    node = build_scene(label(module=0.5, quiet=4), None, fonts).find("code")
    assert node.width == pytest.approx((node.symbol.columns + 8) * 0.5)
    assert node.height == pytest.approx((node.symbol.rows + 8) * 0.5)


def test_rotated_barcode_decodes(fonts, png_gray):
    scene = build_scene(label(rotation=90), None, fonts, dpi=300)
    assert decode(png_gray(to_png(scene, fonts, 300, antialias=False))) == ["PN:PN-0001"]


def test_pdf_barcode_decodes(fonts):
    scene = build_scene(label("datamatrix"), None, fonts)
    page = pdfium.PdfDocument(to_pdf(scene, fonts))[0]
    gray = page.render(scale=300 / 72).to_numpy()[:, :, 0]
    assert decode(gray) == ["PN:PN-0001"]


def test_empty_value_gives_an_error_node_and_no_output(fonts, png_gray):
    scene = build_scene(label(), {"part": Value("")}, fonts)
    assert scene.find("code").data == "PN:"  # the literal part is still there
    scene = build_scene(
        LabelDocument(
            media=Media(width=40, height=25),
            variables=[Variable(id="v", name="V")],
            elements=[BarcodeElement(id="c", symbology="qr", data=[VariablePart(variable="v")])],
        ),
        None,
        fonts,
    )
    node = scene.find("c")
    assert node.symbol is None
    assert "no data" in node.error
    assert node.width > 0
    gray = png_gray(to_png(scene, fonts, 96))
    assert (gray == 255).all()  # the error box is for the editor only
    data, _ = canvas_data(scene, fonts)
    assert data["nodes"][0]["error"] == node.error


def test_canvas_data_has_the_modules(fonts):
    scene = build_scene(label(), None, fonts, dpi=180)
    data, _ = canvas_data(scene, fonts)
    node = data["nodes"][0]
    assert node["type"] == "barcode"
    assert node["module"] == pytest.approx(4 * 25.4 / 180)
    assert node["quiet"] == 4
    runs = scene.find("code").symbol.runs()
    assert node["bars"] == [[c, r, n, 1.0] for r, c, n in runs]
    assert node["glyphs"] == []  # 2D symbols have no readable line


def test_element_options_reach_the_encoder(fonts):
    document = label("qr")
    document.elements[0].data = [LiteralPart(text="x" * 16)]
    document.elements[0].error_correction = "H"
    high = build_scene(document, None, fonts).find("code").symbol
    document.elements[0].error_correction = "L"
    low = build_scene(document, None, fonts).find("code").symbol
    assert high.rows > low.rows

    document = label("datamatrix")
    document.elements[0].data = [LiteralPart(text="Größe 漢")]
    document.elements[0].allow_rectangle = True
    symbol = build_scene(document, None, fonts).find("code").symbol
    assert symbol.rows < symbol.columns
