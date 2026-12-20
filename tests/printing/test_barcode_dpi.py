"""Issue #275: barcodes on the canvas and in the preview have the size that prints."""

from pathlib import Path

import pytest
from nicegui import ui
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import BarcodeElement, LabelDocument, LiteralPart, Media
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

EXAMPLE = Path(__file__).parent.parent.parent / "examples" / "part-label.olabel"


def qr_label() -> LabelDocument:
    # 0.22 mm modules: 2 dots = 0.282 mm at 180 dpi, 3 dots = 0.254 mm at 300 dpi.
    qr = BarcodeElement(
        id="q", x=2, y=2, symbology="qr", module_size=0.22, data=[LiteralPart(text="A1")]
    )
    return LabelDocument(media=Media(kind="tape", width=60, height=24), elements=[qr])


def size_text(document: LabelDocument, dpi: float | None) -> str:
    node = build_scene(document, None, default_library(), dpi).find("q")
    return f"Size {node.width:.2f} x {node.height:.2f} mm, with quiet zone"


def only(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


@pytest.fixture
def qr_file(tmp_path):
    path = tmp_path / "qr.olabel"
    container.save(DocumentPackage(qr_label()), path)
    app.set_document(path)
    yield path
    app.set_document(None)


@pytest.mark.parametrize(("printers", "dpi"), [(["PT-D600"], 180), (["Office"], 300), ([], None)])
async def test_the_canvas_draws_barcodes_at_the_dots_of_the_printer(
    qr_file, printing, printers, dpi
):
    printing.states = type(printing)(printers=printers).states
    printing.dpi = dpi or 180
    expected = size_text(qr_label(), dpi)
    assert size_text(qr_label(), 180) != size_text(qr_label(), None)  # the test means something
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("select", {"ids": ["q"], "scope": None})
        await user.should_see(expected)  # the size line uses the canvas scene


async def test_the_preview_opens_at_the_resolution_of_the_printer(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.dpi = 180
    app.set_document(EXAMPLE)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            user.find(marker="open-preview").click()
            await user.should_see("50 x 12 mm, 354 x 85 dots at 180 dpi, record 1 of 4")
            select: ui.select = only(user, "preview-resolution")
            assert select.options[180] == "180 dpi (printer)"
            select.value = 300  # the user can still look at other resolutions
            await user.should_see("591 x 142 dots at 300 dpi")
            printing.dpi = 360  # not in the list: it is added
            user.find(marker="open-preview").click()
            await user.should_see("709 x 170 dots at 360 dpi")
            assert select.options[360] == "360 dpi (printer)"
            assert 180 in select.options and select.options[180] == "180 dpi"
    finally:
        app.set_document(None)


async def test_printing_with_another_printer_redraws_the_canvas(qr_file, printing):
    printing.states = type(printing)(printers=["Office", "PT-D600"]).states
    printing.dpi = 300
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("select", {"ids": ["q"], "scope": None})
        await user.should_see(size_text(qr_label(), 300))  # "Office": the first printer
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        printing.dpi = 180
        only(user, "print-printer").value = "PT-D600"
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to PT-D600")
        await user.should_see(size_text(qr_label(), 180))
