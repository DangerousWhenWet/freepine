"""Issue #146, ADR-0029: GS1-128, GS1 DataMatrix and GS1 QR Code with AI parts."""

import numpy as np
import pytest
import zxingcpp
from nicegui.testing import user_simulation

from open_label import app
from open_label.barcode import gs1
from open_label.barcode.encode import encode
from open_label.data.dataset import Value
from open_label.document import container, from_json, to_json
from open_label.document.container import DocumentPackage
from open_label.document.model import (
    AiPart,
    BarcodeElement,
    LabelDocument,
    LiteralPart,
    Media,
    Variable,
    VariablePart,
)
from open_label.printing.check import barcode_failures
from open_label.render.scene import barcode_data, build_scene
from open_label.render.skia_output import to_png
from open_label.text.fonts import FontLibrary

PRINTED = "(01)09501101530003(17)270131(10)LOT-7(21)SN0042"


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def parts(lot="LOT-7") -> list:
    return [
        AiPart(ai="01"),
        LiteralPart(text="9501101530003"),  # GTIN-13: zero-filled to 14 digits
        AiPart(ai="17"),
        LiteralPart(text="2027-01-31"),  # ISO date: converted to YYMMDD
        AiPart(ai="10"),
        VariablePart(variable="lot"),
        AiPart(ai="21"),
        LiteralPart(text="SN"),
        LiteralPart(text="0042"),  # several parts make one value
    ]


def label(symbology, data=None, **options) -> LabelDocument:
    code = BarcodeElement(
        id="code",
        x=2,
        y=2,
        symbology=symbology,
        data=parts() if data is None else data,
        module_size=options.pop("module_size", 0.33 if symbology == "gs1_128" else 0.5),
        quiet_zone=options.pop("quiet_zone", 0 if symbology == "gs1_128" else 2),
        **options,
    )
    lot = Variable(id="lot", name="Lot", provisional="LOT-7")
    return LabelDocument(
        media=Media(kind="tape", width=150, height=24), variables=[lot], elements=[code]
    )


def decode(gray: np.ndarray) -> list[tuple]:
    found = zxingcpp.read_barcodes(np.ascontiguousarray(gray))
    return [(r.format, r.text, r.content_type) for r in found]


@pytest.mark.parametrize(
    ("symbology", "kind"),
    [
        ("gs1_128", zxingcpp.BarcodeFormat.Code128),
        ("gs1_datamatrix", zxingcpp.BarcodeFormat.DataMatrix),
        ("gs1_qr", zxingcpp.BarcodeFormat.QRCode),
    ],
)
@pytest.mark.parametrize("dpi", [180, 300])
def test_decodes_as_gs1_at_printer_resolution(fonts, png_gray, symbology, kind, dpi):
    scene = build_scene(label(symbology), {"lot": Value("LOT-7")}, fonts, dpi=dpi)
    assert scene.find("code").error is None
    gray = png_gray(to_png(scene, fonts, dpi, antialias=False))
    assert (kind, PRINTED, zxingcpp.ContentType.GS1) in decode(gray)


def test_gs1_128_has_the_readable_line(fonts):
    node = build_scene(label("gs1_128"), None, fonts, dpi=300).find("code")
    assert node.text.text == PRINTED


@pytest.mark.parametrize("text", [PRINTED, PRINTED.replace("(", "[").replace(")", "]")])
def test_text_without_ai_parts_is_the_gs1_data(text):
    element = label("gs1_qr", [LiteralPart(text=text)]).elements[0]
    data = barcode_data(element, {})
    assert data == text
    encode("gs1_qr", data)


@pytest.mark.parametrize(
    ("ai", "value", "expected"),
    [
        ("01", "9501101530003", "09501101530003"),
        ("01", "12345670", "00000012345670"),  # GTIN-8
        ("01", "09501101530003", "09501101530003"),
        ("00", "10614141123456789", "106141411234567897"),  # SSCC: check digit added
        ("414", "950110153000", "9501101530003"),  # GLN: check digit added
        ("17", "2027-01-31", "270131"),
        ("17", "270131", "270131"),
        ("3103", "1.5", "001500"),  # kg with 3 decimals
        ("3102", "12,345", "001235"),  # rounded half up
        ("3102", "001234", "001234"),
        ("10", " LOT-7 ", "LOT-7"),
    ],
)
def test_friendly_values_become_gs1_form(ai, value, expected):
    assert gs1.prepare(ai, value) == expected


def test_check_digit():
    assert gs1.check_digit("0950110153000") == "3"
    assert gs1.check_digit("10614141123456789") == "7"  # GS1 example SSCC


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([AiPart(ai="01"), LiteralPart(text="09501101530004")], "GTIN (01) position 14: Bad"),
        ([AiPart(ai="17"), LiteralPart(text="271331")], "Expiry date (17) position 3: Invalid"),
        ([AiPart(ai="01"), LiteralPart(text="123")], "Invalid data length for GTIN (01)"),
        ([AiPart(ai="10"), LiteralPart(text="")], "Batch or lot (10): the value is empty."),
        ([LiteralPart(text="x"), AiPart(ai="10")], "starts with an application identifier"),
    ],
)
def test_invalid_gs1_data_is_a_message_with_the_ai_name(fonts, data, message):
    document = label("gs1_datamatrix", data)
    node = build_scene(document, None, fonts, dpi=180).find("code")
    assert message in node.error


def test_the_print_check_reports_gs1_errors_per_record():
    document = label("gs1_128")
    lots = {0: "LOT-7", 1: "lot~bad", 2: "LOT-9"}
    failures = barcode_failures(document, lambda r: {"lot": Value(lots[r])}, [0, 1, 2])
    (failure,) = failures
    assert failure.records == [1]
    assert "Batch or lot (10)" in failure.error


def test_ai_parts_round_trip_in_the_file():
    document = label("gs1_qr")
    again = from_json(to_json(document))
    assert again.elements[0].data == document.elements[0].data
    with pytest.raises(ValueError):
        AiPart(ai="1")


def test_other_symbologies_show_an_ai_part_in_parentheses():
    element = label("code128", [AiPart(ai="10"), LiteralPart(text="A1")]).elements[0]
    assert barcode_data(element, {}) == "(10)A1"


def widget(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


async def test_add_ai_parts_in_the_properties(tmp_path):
    path = tmp_path / "gs1.olabel"
    container.save(DocumentPackage(label("gs1_datamatrix", [])), path)
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="label-canvas").trigger("select", {"ids": ["code"], "scope": None})
            await user.should_see(marker="add-ai-part")
            user.find(marker="add-ai-part").click()
            await user.should_see(marker="part-0-value")
            user.find(marker="add-text-part").click()
            await user.should_see(marker="part-1-value")
            widget(user, "part-1-value").value = "09501101530003"
            user.find(marker="add-ai-part").click()
            await user.should_see(marker="part-2-value")
            widget(user, "part-2-value").value = "7003"  # not in the named list
            document = app._current_session().document
            assert document.find("code").data == [
                AiPart(ai="01"),
                LiteralPart(text="09501101530003"),
                AiPart(ai="7003"),
            ]
            widget(user, "prop-symbology").value = "qr"
            await user.should_not_see(marker="add-ai-part")
    finally:
        app.set_document(None)
