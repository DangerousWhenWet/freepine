"""Issue #46: canvas gestures become commands (Python side; the browser side is in
tests/browser)."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def document():
    return app._current_session().document


def history():
    return app._current_session().history


def canvas_node(user: User, node_id: str) -> dict:
    (canvas,) = user.find(marker="label-canvas").elements
    return next(n for n in canvas.scene["nodes"] if n["id"] == node_id)


async def test_move_is_one_undo_step():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "edit",
            {
                "changes": [
                    {"id": "part-number-text", "x": 4.123456, "y": 1, "rotation": 0},
                    {"id": "part-number-qr", "x": 30, "y": 2, "rotation": 0},
                ]
            },
        )
        text, qr = document().find("part-number-text"), document().find("part-number-qr")
        assert (text.x, qr.x, qr.y) == (4.1235, 30, 2)
        assert history().undo_label == "Move"
        assert canvas_node(user, "part-number-qr")["x"] == 30  # the canvas got a new scene
        await user.should_see("part-label.olabel •")

        user.find(marker="undo").click()
        assert (text.x, qr.x) == (2, 40.8)
        assert not history().can_undo


async def test_resize_text_lays_out_again():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        before = canvas_node(user, "part-number-text")
        lines_before = len({g[2] for g in before["glyphs"]})
        user.find(marker="label-canvas").trigger(
            "edit",
            {
                "changes": [
                    {
                        "id": "part-number-text",
                        "x": 2,
                        "y": 1,
                        "rotation": 0,
                        "width": 15,
                        "height": 9,
                    }
                ]
            },
        )
        element = document().find("part-number-text")
        assert (element.width, element.height) == (15, 9)
        assert history().undo_label == "Resize"
        after = canvas_node(user, "part-number-text")
        assert len({g[2] for g in after["glyphs"]}) > lines_before  # it wraps now


async def test_rotate():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "edit", {"changes": [{"id": "part-number-qr", "x": 49, "y": 1, "rotation": 450}]}
        )
        assert document().find("part-number-qr").rotation == 90
        assert history().undo_label == "Rotate"


async def test_no_change_leaves_no_history_entry():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "edit",
            {"changes": [{"id": "part-number-qr", "x": 40.80001, "y": 1.65, "rotation": 360}]},
        )
        assert not history().can_undo


async def test_invalid_size_is_refused():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "edit",
            {
                "changes": [
                    {
                        "id": "part-number-text",
                        "x": 2,
                        "y": 1,
                        "rotation": 0,
                        "width": 0,
                        "height": 5,
                    }
                ]
            },
        )
        assert document().find("part-number-text").width == 38
        assert not history().can_undo
        await user.should_see("Invalid value")
