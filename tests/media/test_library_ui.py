"""Issue #42: the New dialog and the media library in the Label panel."""

import asyncio

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.media.library import MediaLibrary


@pytest.fixture(autouse=True)
def no_document():
    app.set_document(None)
    yield
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


def media():
    return app._current_session().document.media


async def until(condition, timeout: float = 2.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise TimeoutError("condition not met")


async def test_new_label_with_media_from_the_library():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        assert widget(user, "new-media").value == "builtin:brother-dk-11209"
        user.find(marker="new-tape").click()
        widget(user, "new-media").value = "builtin:tape-24"
        assert widget(user, "new-description").text == "24 mm tape, labels 50 mm long"
        widget(user, "new-length").value = 75
        user.find(marker="new-create").click()
        await until(lambda: media().kind == "tape")
        assert media().width == 75
        assert (media().kind, media().height, media().library_id) == ("tape", 24, "builtin:tape-24")
        assert widget(user, "media-library").value == "builtin:tape-24"

    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        assert widget(user, "new-media").value == "builtin:tape-24"  # the last choice


async def test_choose_library_media_for_the_open_label_and_undo():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        widget(user, "media-library").value = "builtin:avery-5160"
        await user.should_see(marker="media-page-width")
        assert (media().kind, media().columns, media().rows) == ("sheet", 3, 10)
        user.find(marker="undo").click()
        assert media().library_id == "builtin:brother-dk-11209"
        assert widget(user, "media-library").value == "builtin:brother-dk-11209"


async def test_changed_media_can_go_back_to_the_library_version():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_not_see(marker="media-differs")
        widget(user, "media-corner_radius").value = 3
        await user.should_see(marker="media-differs")
        await user.should_not_see(marker="media-update")  # built-in media are read-only
        user.find(marker="media-revert").click()
        await user.should_not_see(marker="media-differs")
        assert media().corner_radius == 0


async def test_save_media_to_the_library_and_update_it():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        widget(user, "media-width").value = 70
        user.find(marker="media-save").click()
        await user.should_see(marker="media-name-dialog")
        widget(user, "media-name").value = "Bin labels"
        user.find(marker="media-name-save").click()
        await user.should_see('Saved "Bin labels" to your media library.')
        (entry,) = MediaLibrary().user
        assert (entry.name, entry.media.width) == ("Bin labels", 70)
        assert media().library_id == entry.id
        assert widget(user, "media-library").value == entry.id

        widget(user, "media-height").value = 40
        await user.should_see(marker="media-update")
        user.find(marker="media-update").click()
        await user.should_see('Updated "Bin labels" in your media library.')
        await user.should_not_see(marker="media-differs")
        assert MediaLibrary().get(entry.id).media.height == 40

        user.find(marker="new").click()
        widget(user, "new-media").value = entry.id
        user.find(marker="new-media-remove").click()
        await user.should_see('Removed "Bin labels" from your media library.')
        assert MediaLibrary().user == []


async def test_sheet_diagram_tracks_stock_and_clears_on_tape():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="new").click()
        user.find(marker="new-sheet").click()
        diagram = widget(user, "new-diagram")
        widget(user, "new-media").value = "builtin:avery-5160"
        assert "3 across and 10 down" in diagram.content
        assert "translate(4.762 12.7)" in diagram.content
        widget(user, "new-media").value = "builtin:avery-5163"
        assert "2 across and 5 down" in diagram.content
        user.find(marker="new-tape").click()
        assert "pattern" not in diagram.content
