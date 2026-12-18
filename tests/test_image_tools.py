"""Issue #63: add images, undo, copy between documents, save, and serve them to the canvas."""

import hashlib
from pathlib import Path

import pytest
import skia
from nicegui.testing import user_simulation

from open_label import app, files
from open_label.document import container
from open_label.document.model import ImageElement

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 10">'
    b'<rect width="30" height="10"/></svg>'
)


def png(width=40, height=20) -> bytes:
    surface = skia.Surface(width, height)
    with surface as canvas:
        canvas.clear(skia.ColorRED)
    return surface.makeImageSnapshot().encodeToData().bytes()


class Dialogs:
    def __init__(self) -> None:
        self.answers: list[Path | None] = []

    async def ask(self, kind, suggested):
        return self.answers.pop(0)


@pytest.fixture
def dialogs(monkeypatch):
    fake = Dialogs()
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(fake.ask))
    app.set_document(None)
    app._clip = None
    yield fake
    app.set_document(None)
    app._clip = None


def session():
    return app._current_session()


def images_in(document):
    return [e for e in document.walk() if isinstance(e, ImageElement)]


async def test_add_image_undo_and_redo(dialogs, tmp_path):
    (tmp_path / "logo.png").write_bytes(png())
    dialogs.answers.append(tmp_path / "logo.png")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        await user.should_see("logo.png")  # the panel shows the new image
        document = session().document
        (image,) = images_in(document)
        assert image.width / image.height == pytest.approx(2, abs=0.01)
        (asset,) = document.assets
        assert (asset.name, asset.media_type) == ("logo.png", "image/png")
        assert session().package.assets[asset.sha256] == png()
        assert session().history.undo_label == "Add image"
        session().history.undo()
        assert images_in(document) == [] and document.assets == []
        session().history.redo()
        assert len(images_in(document)) == 1 and len(document.assets) == 1

        path = tmp_path / "saved.olabel"
        session().save(path)
        assert container.load(path).assets == {asset.sha256: png()}


async def test_bad_image_is_refused(dialogs, tmp_path):
    (tmp_path / "notes.svg").write_text("not an image")
    dialogs.answers.append(tmp_path / "notes.svg")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        await user.should_see("notes.svg cannot be added")
        assert session().document.assets == [] and not session().history.can_undo


async def test_cancel_adds_nothing(dialogs):
    dialogs.answers.append(None)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        assert not session().history.can_undo


async def test_copy_image_to_another_document(dialogs, tmp_path):
    (tmp_path / "art.svg").write_bytes(SVG)
    dialogs.answers.append(tmp_path / "art.svg")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        await user.should_see("art.svg")
        (image,) = images_in(session().document)
        user.find(marker="label-canvas").trigger("select", {"ids": [image.id], "scope": None})
        user.find(marker="copy").click()
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-create").click()
        await user.should_see("Save the changes")
        user.find(marker="unsaved-discard").click()
        await user.should_not_see("Save the changes")
        assert session().document.assets == []

        user.find(marker="paste").click()
        assert len(images_in(session().document)) == 1
        (asset,) = session().document.assets
        assert asset.name == "art.svg" and session().package.assets[asset.sha256] == SVG
        session().history.undo()  # one step: the image and its asset
        assert images_in(session().document) == [] and session().document.assets == []


async def test_restore_aspect_ratio(dialogs, tmp_path):
    (tmp_path / "wide.png").write_bytes(png(60, 20))
    dialogs.answers.append(tmp_path / "wide.png")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        await user.should_see("60 \u00d7 20 pixels")
        (image,) = images_in(session().document)
        (height,) = user.find(marker="prop-height").elements
        height.value = 2
        assert image.height == 2
        user.find(marker="prop-image-aspect").click()
        assert image.height == pytest.approx(image.width / 3, abs=1e-3)


async def test_image_route(dialogs, tmp_path):
    (tmp_path / "a.png").write_bytes(png())
    (tmp_path / "b.svg").write_bytes(SVG)
    dialogs.answers += [tmp_path / "a.png", tmp_path / "b.svg"]
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        user.find(marker="add-image").click()
        await user.should_see("b.svg")
        raster = hashlib.sha256(png()).hexdigest()
        vector = hashlib.sha256(SVG).hexdigest()

        response = app._image_route(raster)
        assert response.status_code == 200 and response.body == png()
        assert response.media_type == "image/png"
        drawn = app._image_route(f"{vector}.png", w=30, h=10)
        assert drawn.media_type == "image/png"
        assert skia.Image.MakeFromEncoded(drawn.body).width() == 30 * 16
        assert app._image_route(vector).status_code == 404  # never SVG markup
        assert app._image_route(f"{raster}.png").status_code == 404
        assert app._image_route("0" * 64).status_code == 404
        assert app._image_route("../secret").status_code == 404
        assert app._image_route(f"{vector}.png", w=0, h=10).status_code == 404
