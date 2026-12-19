"""Issue #147, ADR-0029: barcode checks at the printer resolution."""

import pytest
from nicegui.testing import user_simulation

from open_label import app
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import BarcodeElement, LabelDocument, LiteralPart, Media
from open_label.printing.check import barcode_problems, preflight
from open_label.printing.profiles import PrinterIdentity, Profile
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

FONTS = default_library()
TAPE = Media(kind="tape", width=70, height=24)
EAN = "590123412345"


def code(symbology="qr", data="A1", **fields) -> BarcodeElement:
    fields.setdefault("x", 10)
    fields.setdefault("y", 3)
    if symbology == "ean13":
        data = EAN
    return BarcodeElement(id="c", symbology=symbology, data=[LiteralPart(text=data)], **fields)


def problems(element, dpi=180, media=TAPE) -> list[str]:
    document = LabelDocument(media=media, elements=[element])
    scene = build_scene(document, None, FONTS, dpi)
    return [p.message for p in barcode_problems(document, scene, dpi)]


def test_a_well_placed_barcode_has_no_problems():
    assert problems(code("qr", module_size=0.4)) == []
    assert problems(code("ean13", module_size=0.33, quiet_zone=0, bar_height=10)) == []


def test_a_short_2d_quiet_zone():
    assert problems(code("qr", module_size=0.4, quiet_zone=2)) == [
        "Barcode has a quiet zone of 2 modules. QR Code needs at least 4."
    ]
    assert problems(code("datamatrix", module_size=0.4, quiet_zone=1)) == []
    assert problems(code("aztec", module_size=0.4, quiet_zone=0)) == []


def test_the_label_edge_cuts_the_quiet_zone():
    module = 3 * 25.4 / 180  # 3 dots: snapping keeps it
    fine = code("qr", module_size=module, x=0, y=0)  # 4-module zone inside the box
    assert problems(fine) == []
    cut = code("qr", module_size=module, x=0, y=0, quiet_zone=1, name="Lot QR")
    assert problems(cut) == [
        '"Lot QR" has a quiet zone of 1 modules. QR Code needs at least 4.',
        'The quiet zone of "Lot QR" goes past the label edge by 1.3 mm. '
        "Scanners need the white space beside the bars.",
    ]


def test_1d_symbols_need_their_standard_zones_beside_the_bars():
    module = 2 * 25.4 / 180
    at_edge = code("code128", module_size=module, quiet_zone=0, x=0, y=0, bar_height=5)
    assert problems(at_edge) == []  # the box includes the 10 modules
    at_edge.x = -1.0
    (message,) = problems(at_edge)
    assert "goes past the label edge by 1.0 mm" in message
    at_edge.x, at_edge.y = 0, 0  # top and bottom need no zone
    assert problems(at_edge) == []


def test_rotated_barcodes_are_checked_in_label_coordinates():
    module = 2 * 25.4 / 180
    turned = code("code128", module_size=module, quiet_zone=0, bar_height=5, rotation=90)
    turned.x, turned.y = 20, 0  # the left zone now runs down from the top edge
    assert problems(turned) == []
    turned.y = -0.5
    assert "by 0.5 mm" in problems(turned)[0]
    turned.rotation, turned.x, turned.y = 45, 10, 2
    assert problems(turned) == []


@pytest.mark.parametrize(
    ("module", "dpi", "printed"),
    [(0.2, 300, "0.169 mm (2 dots at 300 dpi)"), (0.8, 180, "0.847 mm (6 dots at 180 dpi)")],
)
def test_ean_narrow_bars_outside_the_gs1_range(module, dpi, printed):
    element = code("ean13", module_size=module, quiet_zone=0, x=2, y=2, bar_height=8)
    wide = Media(kind="tape", width=150, height=24)
    assert problems(element, dpi, wide) == [
        f"The narrow bar of Barcode prints as {printed}. GS1 allows 0.264 to 0.660 mm for EAN-13."
    ]


def test_ean_narrow_bar_rounding_can_bring_it_into_the_range():
    # 0.25 mm is below the range, but prints as 2 dots = 0.282 mm at 180 dpi
    element = code("ean13", module_size=0.25, quiet_zone=0, x=2, y=2, bar_height=8)
    assert problems(element, 180) == []
    assert "0.254 mm (3 dots at 300 dpi)" in problems(element, 300)[0]


def test_1d_bars_inside_the_printable_area_with_zones_in_the_margin():
    printer = PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux")
    profile = Profile(printer, "tape 24 mm", margin_left=2.0, margin_top=1.0, margin_bottom=1.0)
    for name in ("margin_left", "margin_top", "margin_bottom"):
        profile.sources[name] = "built-in"
    module = 2 * 25.4 / 180  # the 10-module zone is 2.8 mm: the bars start past the margin
    element = code("code128", module_size=module, quiet_zone=0, x=0, y=2, bar_height=8)
    document = LabelDocument(media=TAPE, elements=[element])
    assert preflight(document, build_scene(document, None, FONTS, 180), profile, None, 180) == []


@pytest.fixture
def barcode_file(tmp_path):
    document = LabelDocument(
        media=Media(kind="tape", width=150, height=24),
        elements=[code("ean13", module_size=0.2, quiet_zone=0, x=2, y=2, bar_height=8)],
    )
    path = tmp_path / "ean.olabel"
    container.save(DocumentPackage(document), path)
    app.set_document(path)
    yield path
    app.set_document(None)


async def test_properties_show_the_printed_size(barcode_file, printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.dpi = 180
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("select", {"ids": ["c"], "scope": None})
        await user.should_see("Narrow bar prints as 0.141 mm (1 dot at 180 dpi)")


async def test_the_print_dialog_warns_about_the_narrow_bar(barcode_file, printing):
    printing.states = type(printing)(printers=["Wide"]).states
    printing.dpi = 300
    printing._profile = {"margin_top": 1.0, "margin_bottom": 1.0}
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        await user.should_see("The narrow bar of Barcode prints as 0.169 mm (2 dots at 300 dpi)")
        assert user.find(marker="print-send").elements.pop().enabled  # a warning only
