"""Issue #50 (Python side): guides as commands, zoom display, snap toggle, align menu."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.fpine"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def session():
    return app._current_session()


def canvas(user: User):
    (element,) = user.find(marker="label-canvas").elements
    return element


async def test_guides_are_undoable_document_data():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        events = user.find(marker="label-canvas")
        events.trigger("guides", {"vertical": [25.04, 3], "horizontal": []})
        assert session().document.guides.vertical == [3, 25.04]
        assert session().history.undo_label == "Add guide"
        assert canvas(user).scene["guides"] == {"vertical": [3, 25.04], "horizontal": []}
        events.trigger("guides", {"vertical": [3], "horizontal": []})
        assert session().history.undo_label == "Remove guide"
        session().history.undo()
        session().history.undo()
        assert session().document.guides.vertical == []


async def test_zoom_label_and_snap_toggle():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("zoom", {"percent": 492.6, "fit": True})
        await user.should_see("493 %")
        (snap,) = user.find(marker="snap").elements
        assert snap.props["aria-pressed"] == "true"
        user.find(marker="snap").click()
        assert snap.props["aria-pressed"] == "false"


async def test_a_late_zoom_event_is_ignored():
    """#400: the first events of a page can arrive in another order."""
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        events = user.find(marker="label-canvas")
        events.trigger("zoom", {"percent": 413.6, "fit": True, "number": 2})
        events.trigger("zoom", {"percent": 2.6, "fit": True, "number": 1})
        await user.should_see("414 %")
        events.trigger("zoom", {"percent": 100, "fit": False, "number": 3})
        await user.should_see("100 %")


async def test_align_menu():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-text", "description-text"], "scope": None}
        )
        user.find(marker="align-left").click()
        assert not session().history.can_undo  # both already start at x = 2: nothing to do
        await user.should_see("already in place")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-qr"], "scope": None}
        )
        user.find(marker="align-bottom").click()
        qr = session().document.find("part-number-qr")
        assert qr.y == pytest.approx(12 - 8.7)
        assert session().history.undo_label == "Align"


def ids():
    return [e.id for e in session().document.elements]


async def test_arrange_menu_and_shortcuts_restack():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-text"], "scope": None}
        )
        user.find(marker="stack-front").click()
        assert ids() == ["description-text", "part-number-qr", "part-number-text"]
        assert session().history.undo_label == "Bring to front"
        user.find(marker="label-canvas").trigger("shortcut", {"action": "backward"})
        assert ids() == ["description-text", "part-number-text", "part-number-qr"]
        user.find(marker="label-canvas").trigger("shortcut", {"action": "back"})
        assert ids()[0] == "part-number-text"
        user.find(marker="stack-back").click()  # already at the back
        await user.should_see("already there")


async def test_context_menu_follows_the_selection():
    async with user_simulation(root=app.root) as user:
        await user.open("/")

        def disabled(marker):
            (item,) = user.find(marker=marker).elements
            return bool(item.props.get("disable"))

        assert disabled("ctx-delete") and disabled("ctx-paste") and disabled("ctx-group")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-text", "part-number-qr"], "scope": None}
        )
        assert not disabled("ctx-delete") and not disabled("ctx-group")
        assert disabled("ctx-ungroup")
        user.find(marker="ctx-copy").click()
        assert not disabled("ctx-paste")
        user.find(marker="ctx-stack-back").click()
        assert ids() == ["part-number-text", "part-number-qr", "description-text"]
