import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.canvas import LabelCanvas

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


@pytest.fixture(autouse=True)
def no_document():
    app.set_document(None)
    yield
    app.set_document(None)


def canvas_of(user: User) -> LabelCanvas:
    (canvas,) = user.find(marker="label-canvas").elements
    return canvas


def glyph_count(canvas: LabelCanvas) -> int:
    return sum(len(n.get("glyphs", [])) for n in canvas.scene["nodes"])


async def test_main_page_layout():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see(marker="app-title")
        await user.should_see("OpenLabel")
        await user.should_see(marker="canvas-area")
        await user.should_see("Properties")
        await user.should_see("Select an element to edit it.")
        await user.should_see("Untitled")
        await user.should_not_see(marker="record-selector")
        scene = canvas_of(user).scene
        assert (scene["w"], scene["h"]) == (app.NEW_MEDIA.width, app.NEW_MEDIA.height)
        assert scene["nodes"] == []


async def test_document_with_records():
    app.set_document(EXAMPLE)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see("part-label.olabel")
        await user.should_see("1 / 4")
        canvas = canvas_of(user)
        assert (canvas.scene["w"], canvas.scene["h"]) == (50, 12)
        first = glyph_count(canvas)
        assert first > 0
        assert set(canvas.props["outlines"]) >= {
            g[0] for n in canvas.scene["nodes"] for g in n.get("glyphs", [])
        }
        (qr,) = [n for n in canvas.scene["nodes"] if n["type"] == "barcode"]
        first_qr = qr["bars"]

        user.find(marker="next-record").click()
        await user.should_see("2 / 4")
        (qr,) = [n for n in canvas.scene["nodes"] if n["type"] == "barcode"]
        assert qr["bars"] != first_qr  # the QR code follows the record
        user.find(marker="previous-record").click()
        user.find(marker="previous-record").click()  # stays at the first record
        await user.should_see("1 / 4")
        assert glyph_count(canvas) == first

        for _ in range(3):
            user.find(marker="next-record").click()
        await user.should_see("4 / 4")
        # "PN-0042" and a longer description than record 1
        assert glyph_count(canvas) > first


async def test_missing_data_file_shows_provisional_values(tmp_path):
    shutil.copy(EXAMPLE, tmp_path / "label.olabel")
    app.set_document(tmp_path / "label.olabel")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see("Provisional values")
        user.find(marker="warnings").click()
        await user.should_see("parts.csv was not found")
        await user.should_see("no records")
        user.find(marker="warning-data").click()
        await user.should_see(marker="source-0-refresh")
        assert glyph_count(canvas_of(user)) > 0  # "Part Number: PN-0001" from provisional values
        shutil.copy(EXAMPLE.with_name("parts.csv"), tmp_path / "parts.csv")
        user.find(marker="source-0-refresh").click()
        await user.should_see("1 / 4")
        await user.should_not_see("Provisional values")


async def test_unreadable_document_opens_an_empty_label(tmp_path):
    (tmp_path / "bad.olabel").write_bytes(b"nope")
    app.set_document(tmp_path / "bad.olabel")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see("bad.olabel cannot be opened")
        assert canvas_of(user).scene["nodes"] == []
