"""Issue #48: the toolbar adds, duplicates, deletes, copies and pastes elements."""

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


def document():
    return app._current_session().document


def select(user: User, *ids: str) -> None:
    user.find(marker="label-canvas").trigger("select", {"ids": list(ids), "scope": None})


def enabled(user: User, marker: str) -> bool:
    (button,) = user.find(marker=marker).elements
    return button.enabled


def top_ids() -> list[str]:
    return [e.id for e in document().elements]


async def test_add_text_and_barcodes_selects_them():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert not enabled(user, "delete") and not enabled(user, "paste")
        user.find(marker="add-text").click()
        new = top_ids()[-1]
        assert document().find(new).runs[0].text == "Text"
        await user.should_see(marker="run-0-value")  # the panel shows the new text
        assert enabled(user, "delete")
        (canvas,) = user.find(marker="label-canvas").elements
        assert new in [n["id"] for n in canvas.scene["nodes"]]

        user.find(marker="add-qr").click()
        await user.should_see("QR Code")
        user.find(marker="add-dm").click()
        await user.should_see("Data Matrix")
        assert [document().find(i).type for i in top_ids()[-3:]] == ["text", "barcode", "barcode"]
        assert app._current_session().history.undo_label == "Add barcode"


async def test_delete_and_undo():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr", "description-text")
        user.find(marker="delete").click()
        assert top_ids() == ["part-number-text"]
        await user.should_see("Select an element to edit it.")
        assert not enabled(user, "delete")
        user.find(marker="undo").click()
        assert top_ids() == ["part-number-text", "description-text", "part-number-qr"]


async def test_duplicate():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr")
        user.find(marker="duplicate").click()
        copy = top_ids()[3]
        assert document().find(copy).x == pytest.approx(42.8)
        await user.should_see(f"ID {copy}")  # the copy is selected


async def test_copy_paste_and_cut():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "description-text")
        user.find(marker="copy").click()
        assert enabled(user, "paste")
        user.find(marker="paste").click()
        user.find(marker="paste").click()
        assert [document().find(i).y for i in top_ids()[3:]] == [8, 10]
        assert len(document().variables) == 2

        select(user, "part-number-text")
        user.find(marker="cut").click()
        assert "part-number-text" not in top_ids()
        user.find(marker="paste").click()
        pasted = document().find(top_ids()[-1])
        assert pasted.runs[1].variable == "part-number" and pasted.x == 4


async def test_paste_into_a_new_document():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr")
        user.find(marker="copy").click()
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-create").click()
        await user.should_see("Untitled")
        user.find(marker="paste").click()
        (pasted,) = document().elements
        assert pasted.x == 40.8  # same place as in the other document
        (variable,) = document().variables
        assert (variable.name, variable.source, variable.provisional) == (
            "PartNumber",
            None,
            "PN-0001",
        )


async def test_group_and_ungroup_buttons():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        assert not enabled(user, "group") and not enabled(user, "ungroup")
        select(user, "part-number-text", "part-number-qr")
        assert enabled(user, "group")
        user.find(marker="group").click()
        (group_id,) = [i for i in top_ids() if i not in ("description-text",)]
        assert top_ids() == ["description-text", group_id]
        await user.should_see("Group")
        assert enabled(user, "ungroup") and not enabled(user, "group")

        user.find(marker="label-canvas").trigger(
            "edit",
            {"changes": [{"id": group_id, "x": 2, "y": 1, "rotation": 0, "scaleX": 0.5}]},
        )
        text = document().find("part-number-text")
        assert (text.width, document().find("part-number-qr").x) == (19, 19.4)
        assert app._current_session().history.undo_label == "Resize"

        user.find(marker="ungroup").click()
        assert top_ids() == ["description-text", "part-number-text", "part-number-qr"]
        await user.should_see("2 elements selected.")
