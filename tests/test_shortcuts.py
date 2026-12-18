"""Issue #51 (Python side): shortcut actions and arrow-key nudges."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    app._clip = None
    yield
    app.set_document(None)
    app._clip = None


def session():
    return app._current_session()


def top_ids():
    return [e.id for e in session().document.elements]


def press(user: User, action: str) -> None:
    user.find(marker="label-canvas").trigger("shortcut", {"action": action})


def select(user: User, *ids: str) -> None:
    user.find(marker="label-canvas").trigger("select", {"ids": list(ids), "scope": None})


async def test_edit_shortcuts():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        press(user, "delete")  # nothing selected: nothing happens
        assert len(top_ids()) == 3
        select(user, "part-number-qr")
        press(user, "duplicate")
        assert len(top_ids()) == 4
        press(user, "undo")
        assert len(top_ids()) == 3
        press(user, "redo")
        assert len(top_ids()) == 4
        select(user, "part-number-qr")
        press(user, "copy")
        press(user, "paste")
        assert len(top_ids()) == 5
        press(user, "delete")
        assert len(top_ids()) == 4
        select(user, "part-number-text", "description-text")
        press(user, "group")
        assert len(top_ids()) == 3
        press(user, "ungroup")
        assert len(top_ids()) == 4
        press(user, "preview")
        await user.should_see(marker="preview-resolution")


async def test_nudges_close_together_are_one_step():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        canvas = user.find(marker="label-canvas")
        for x in (2.1, 2.2, 2.3):
            canvas.trigger(
                "edit",
                {
                    "changes": [{"id": "part-number-text", "x": x, "y": 1, "rotation": 0}],
                    "nudge": True,
                },
            )
        assert session().document.find("part-number-text").x == 2.3
        assert session().history.undo_label == "Nudge"
        session().history.undo()
        assert session().document.find("part-number-text").x == 2
        assert not session().history.can_undo


async def test_save_shortcut(monkeypatch, tmp_path):
    from open_label import files

    async def ask(kind, suggested):
        return tmp_path / "saved.olabel"

    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(ask))
    app.set_document(None)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        press(user, "save")
        await user.should_see("saved.olabel")
        assert (tmp_path / "saved.olabel").exists()
