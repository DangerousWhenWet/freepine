"""Issue #145, ADR-0029: PDF417 and Aztec, decoded at printer resolution."""

import numpy as np
import pytest
import zxingcpp

from open_label.barcode.encode import encode
from open_label.document.model import BarcodeElement, LabelDocument, LiteralPart, Media
from open_label.render.scene import build_scene
from open_label.render.skia_output import to_png
from open_label.text.fonts import FontLibrary

F = zxingcpp.BarcodeFormat
DATA = "PN-0042 Hex bolt M6 x 20 / Größe ½"


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def label(symbology, data=DATA, **options) -> LabelDocument:
    code = BarcodeElement(
        id="code",
        x=2,
        y=2,
        symbology=symbology,
        data=[LiteralPart(text=data)],
        module_size=options.pop("module_size", 0.35),
        quiet_zone=options.pop("quiet_zone", 2),
        **options,
    )
    return LabelDocument(media=Media(kind="tape", width=70, height=24), elements=[code])


def decode(gray: np.ndarray) -> list[tuple]:
    return [(r.format, r.text) for r in zxingcpp.read_barcodes(np.ascontiguousarray(gray))]


@pytest.mark.parametrize(
    ("symbology", "kind", "options"),
    [
        ("pdf417", F.PDF417, {}),
        ("pdf417", F.PDF417, {"data_columns": 6}),
        ("aztec", F.Aztec, {}),
        ("aztec", F.Aztec, {"error_correction": "H"}),
        ("aztec", F.Aztec, {"error_correction": "L", "quiet_zone": 0}),
    ],
)
@pytest.mark.parametrize("dpi", [180, 300])
def test_decodes_at_printer_resolution(fonts, png_gray, symbology, kind, options, dpi):
    scene = build_scene(label(symbology, **options), None, fonts, dpi=dpi)
    assert scene.find("code").error is None
    gray = png_gray(to_png(scene, fonts, dpi, antialias=False))
    assert (kind, DATA) in decode(gray)


def test_pdf417_rows_are_three_modules_high():
    symbol = encode("pdf417", DATA)
    assert symbol.height == 3 * symbol.rows
    assert {h % 3 for _, _, _, h in symbol.bars} == {0}


def test_pdf417_data_columns_change_the_shape():
    narrow, wide = encode("pdf417", DATA, data_columns=2), encode("pdf417", DATA, data_columns=8)
    assert wide.width > narrow.width and wide.rows < narrow.rows


def test_aztec_error_correction_changes_the_size():
    low, high = (
        encode("aztec", DATA, error_correction="L"),
        encode("aztec", DATA, error_correction="H"),
    )
    assert high.width > low.width and low.width == low.height


async def test_properties_for_pdf417_and_aztec(tmp_path):
    from nicegui.testing import user_simulation

    from open_label import app
    from open_label.document import container
    from open_label.document.container import DocumentPackage

    path = tmp_path / "code.olabel"
    container.save(DocumentPackage(label("qr", quiet_zone=4)), path)
    app.set_document(path)

    def widget(user, marker):
        (element,) = user.find(marker=marker).elements
        return element

    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="label-canvas").trigger("select", {"ids": ["code"], "scope": None})
            await user.should_see(marker="prop-symbology")
            widget(user, "prop-symbology").value = "pdf417"
            await user.should_see(marker="prop-data_columns")
            widget(user, "prop-data_columns").value = 5
            element = app._current_session().document.find("code")
            assert (element.symbology, element.data_columns) == ("pdf417", 5)
            widget(user, "prop-symbology").value = "aztec"
            await user.should_not_see(marker="prop-data_columns")
            widget(user, "prop-error_correction").value = "Q"
            assert app._current_session().document.find("code").error_correction == "Q"
    finally:
        app.set_document(None)
