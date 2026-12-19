"""Issue #144, ADR-0029: 1D barcodes, decoded at printer resolution."""

import numpy as np
import pytest
import zxingcpp
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.barcode.encode import BarcodeError, encode
from open_label.document.model import BarcodeElement, LabelDocument, LiteralPart, Media
from open_label.render.scene import build_scene, canvas_data
from open_label.render.skia_output import to_pdf, to_png
from open_label.text.fonts import FontLibrary

F = zxingcpp.BarcodeFormat
CASES = [  # symbology, data, decoded text, format
    ("code128", "PN-0042/a", "PN-0042/a", F.Code128),
    ("code39", "PN-0042", "PN-0042", F.Code39),
    ("ean13", "590123412345", "5901234123457", F.EAN13),
    ("ean13", "5901234123457", "5901234123457", F.EAN13),
    ("ean8", "9638507", "96385074", F.EAN8),
    ("upca", "03600029145", "0036000291452", F.EAN13),  # zxing reads UPC-A as EAN-13
    ("upce", "0123456", "0012345000065", F.UPCE),  # zxing gives the expanded number
    ("itf14", "1540014128876", "15400141288763", F.ITF),
]


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def label(symbology, data, **options) -> LabelDocument:
    code = BarcodeElement(
        id="code",
        x=2,
        y=2,
        symbology=symbology,
        data=[LiteralPart(text=data)],
        module_size=options.pop("module_size", 0.33),
        quiet_zone=0,
        **options,
    )
    return LabelDocument(media=Media(kind="tape", width=80, height=24), elements=[code])


def decode(gray: np.ndarray) -> list[tuple]:
    found = zxingcpp.read_barcodes(np.ascontiguousarray(gray))
    return [(r.format, r.text) for r in found]


@pytest.mark.parametrize(("symbology", "data", "text", "kind"), CASES)
@pytest.mark.parametrize("dpi", [180, 300])
def test_every_symbology_decodes_at_printer_resolution(
    fonts, png_gray, symbology, data, text, kind, dpi
):
    scene = build_scene(label(symbology, data), None, fonts, dpi=dpi)
    assert scene.find("code").error is None
    gray = png_gray(to_png(scene, fonts, dpi, antialias=False))
    assert (kind, text) in decode(gray)


@pytest.mark.parametrize("ratio", [2.0, 2.5, 3.0])
@pytest.mark.parametrize("symbology", ["code39", "itf14"])
def test_wide_bars_are_whole_dots(fonts, png_gray, symbology, ratio):
    data = "PN-0042" if symbology == "code39" else "1540014128876"
    document = label(symbology, data, wide_ratio=ratio, module_size=2 * 25.4 / 180)
    scene = build_scene(document, None, fonts, dpi=180)
    symbol = scene.find("code").symbol
    widths = {w for _, _, w, h in symbol.bars if h == max(b[3] for b in symbol.bars) and w <= 3}
    assert widths == {1.0, round(ratio * 2) / 2}  # in modules of 2 dots: whole dots
    gray = png_gray(to_png(scene, fonts, 180, antialias=False))
    assert decode(gray)


@pytest.mark.parametrize("dpi", [180, 203, 300])
def test_bar_height_and_narrow_bar_are_whole_dots(fonts, dpi):
    scene = build_scene(label("code128", "ABC", bar_height=7.3), None, fonts, dpi=dpi)
    node = scene.find("code")
    narrow = node.module * dpi / 25.4
    assert narrow == pytest.approx(round(narrow)) and round(narrow) >= 1
    bar = max(h for _, _, _, h in node.symbol.bars) * node.module
    assert bar * dpi / 25.4 == pytest.approx(round(7.3 * dpi / 25.4))


def test_the_readable_line_is_text_under_the_bars(fonts):
    scene = build_scene(label("ean13", "590123412345", bar_height=10), None, fonts, dpi=300)
    node = scene.find("code")
    assert [line.glyphs for line in node.text.lines] and node.text.text == "5 901234 123457"
    bars_bottom = max(y + h for _, y, _, h in node.symbol.bars) * node.module
    assert min(g.y for g in node.text.glyphs) > bars_bottom  # baselines below the bars
    assert max(g.x for g in node.text.glyphs) < node.width
    data, outlines = canvas_data(scene, fonts)
    assert len(data["nodes"][0]["glyphs"]) == 13 and outlines
    hidden = build_scene(label("ean13", "590123412345", show_text=False), None, fonts, dpi=300)
    assert hidden.find("code").text is None
    assert hidden.find("code").height < node.height


def test_the_readable_line_is_text_in_the_pdf(fonts):
    import pypdf

    scene = build_scene(label("code128", "PN-0042"), None, fonts, dpi=180)
    pdf = pypdf.PdfReader(__import__("io").BytesIO(to_pdf(scene, fonts)))
    assert "PN-0042" in pdf.pages[0].extract_text()


@pytest.mark.parametrize(
    ("symbology", "data", "message"),
    [
        ("ean13", "59012341234", "EAN-13 needs 12 digits, or 13 with the check digit."),
        ("ean13", "590123412345A", "EAN-13 encodes digits only."),
        ("ean13", "5901234123458", "EAN-13 cannot encode the data"),  # wrong check digit
        ("upce", "5123456", "UPC-E data starts with 0 or 1."),
        ("itf14", "123", "ITF-14 needs 13 digits"),
        ("code39", "lower~", "Code 39 cannot encode the data"),
    ],
)
def test_invalid_data_is_a_message(symbology, data, message):
    with pytest.raises(BarcodeError, match=message.replace(".", r"\.")):
        encode(symbology, data)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def test_switch_a_barcode_to_code_128_in_the_properties(tmp_path):
    from open_label.document import container
    from open_label.document.container import DocumentPackage

    document = LabelDocument(
        media=Media(kind="tape", width=60, height=24),
        elements=[
            BarcodeElement(id="code", x=2, y=2, symbology="qr", data=[LiteralPart(text="A1")])
        ],
    )
    path = tmp_path / "code.olabel"
    container.save(DocumentPackage(document), path)
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="label-canvas").trigger("select", {"ids": ["code"], "scope": None})
            await user.should_see(marker="prop-symbology")
            widget(user, "prop-symbology").value = "code128"
            await user.should_see(marker="prop-bar_height")
            element = app._current_session().document.find("code")
            assert (element.module_size, element.quiet_zone) == (0.33, 0)
            await user.should_not_see(marker="prop-wide_ratio")
            widget(user, "prop-symbology").value = "code39"
            await user.should_see(marker="prop-wide_ratio")
            widget(user, "prop-wide_ratio").value = 2.5
            widget(user, "prop-show_text").value = False
            element = app._current_session().document.find("code")
            assert (element.wide_ratio, element.show_text, element.module_size) == (
                2.5,
                False,
                0.33,
            )
            widget(user, "prop-symbology").value = "qr"
            await user.should_not_see(marker="prop-bar_height")
            element = app._current_session().document.find("code")
            assert (element.module_size, element.quiet_zone) == (0.5, 4)
    finally:
        app.set_document(None)
