"""Issue #13: preview of the selected record and actual-size PDF output."""

from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
import zxingcpp
from nicegui import ui
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.render.skia_output import MM_TO_PT

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def only(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


def decoded(page) -> list[str]:
    gray = page.render(scale=600 / 72).to_numpy()[:, :, 0]
    return [r.text for r in zxingcpp.read_barcodes(np.ascontiguousarray(gray))]


async def test_preview_shows_the_selected_record_in_printer_dots():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="next-record").click()
        user.find(marker="open-preview").click()
        await user.should_see("50 x 12 mm, 591 x 142 dots at 300 dpi, record 2 of 4")
        assert only(user, "preview-image").props["src"].startswith("data:image/png;base64,")

        select: ui.select = only(user, "preview-resolution")
        select.value = 180
        await user.should_see("50 x 12 mm, 354 x 85 dots at 180 dpi, record 2 of 4")


async def test_save_pdf_of_this_record():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="next-record").click()
        user.find(marker="open-preview").click()
        user.find(marker="save-pdf").click()
        response = await user.download.next()
        pdf = pdfium.PdfDocument(response.content)
        assert len(pdf) == 1
        assert pdf[0].get_size() == pytest.approx((50 * MM_TO_PT, 12 * MM_TO_PT), abs=0.001)
        assert decoded(pdf[0]) == ["PN-0002"]
        assert "Hex nut M6" in pdf[0].get_textpage().get_text_range()


async def test_save_pdf_of_all_records():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="open-preview").click()
        only(user, "pdf-records").value = True
        user.find(marker="save-pdf").click()
        response = await user.download.next()
        pdf = pdfium.PdfDocument(response.content)
        assert [decoded(page) for page in pdf] == [
            ["PN-0001"],
            ["PN-0002"],
            ["PN-0003"],
            ["PN-0042"],
        ]


async def test_preview_navigation_changes_pdf_but_leaves_editor_record_alone():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="open-preview").click()
        user.find(marker="preview-next").click()
        user.find(marker="save-pdf").click()
        pdf = pdfium.PdfDocument((await user.download.next()).content)
        assert decoded(pdf[0]) == ["PN-0002"]
        user.find("Close").click()
        user.find(marker="open-preview").click()
        await user.should_see("record 1 of 4")
