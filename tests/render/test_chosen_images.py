"""Images chosen by data (ADR-0043): the choice for a record, and what may be read."""

import hashlib
import os

import pytest
import skia
from pydantic import ValidationError

from freepine.data.computed import Expressions
from freepine.data.value import Value
from freepine.document.model import (
    Asset,
    EmbeddedImages,
    Expression,
    FolderImages,
    ImageElement,
    LabelDocument,
    Media,
    Variable,
)
from freepine.render import chosen, images
from freepine.render.chosen import ImageFiles, choose, file_in
from freepine.render.scene import build_scene, canvas_data
from freepine.render.skia_output import to_png
from freepine.text.fonts import default_library

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 10">'
    b'<rect width="30" height="10"/></svg>'
)


def png(color=skia.ColorRED, width=40, height=20) -> bytes:
    surface = skia.Surface(width, height)
    with surface as canvas:
        canvas.clear(color)
    return surface.makeImageSnapshot().encodeToData().bytes()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def document(source, fit=None, assets=()):
    element = ImageElement(id="i", x=0, y=0, width=20, height=20, source=source, fit=fit)
    return LabelDocument(
        media=Media(kind="tape", width=20, height=20),
        variables=[Variable(id="sku", name="sku")],
        elements=[element],
        assets=list(assets),
    )


def name(text="sku"):
    return Expression(text=text, refs={"sku": "sku"} if "sku" in text else {})


def folder(text="sku", path="photos", absolute=None):
    return document(FolderImages(folder=path, absolute_folder=absolute, name=name(text)))


def chosen_for(doc, value, files):
    (element,) = doc.elements
    return choose(element, Expressions(doc), {"sku": Value(value)}, files)


@pytest.fixture
def photos(tmp_path):
    (tmp_path / "photos" / "small").mkdir(parents=True)
    (tmp_path / "photos" / "a.png").write_bytes(png())
    (tmp_path / "photos" / "small" / "b.svg").write_bytes(SVG)
    (tmp_path / "secret.png").write_bytes(png(skia.ColorBLUE))
    return tmp_path


def test_an_image_has_an_asset_or_a_source():
    box = {"width": 5, "height": 5}
    source = FolderImages(folder="p", name=name())
    for wrong in ({}, {"asset": "0" * 64, "source": source}):
        with pytest.raises(ValidationError, match="either an asset or a source"):
            ImageElement(**box, **wrong)
    assert ImageElement(**box, asset="0" * 64).fitting == "stretch"
    assert ImageElement(**box, source=source).fitting == "contain"


@pytest.mark.parametrize("names", [("CE", "ce"), ("CE", "CE.svg"), (".png",)])
def test_names_in_the_label_differ(names):
    with pytest.raises(ValidationError):
        EmbeddedImages(images=dict.fromkeys(names, "0" * 64), name=name())


def test_embedded_names_match_without_case_and_extension():
    data = png()
    asset = Asset(sha256=sha(data), media_type="image/png", name="ce.png")
    source = EmbeddedImages(images={"CE": asset.sha256, "v1.2": asset.sha256}, name=name())
    doc = document(source, assets=[asset])
    doc.check()
    files = ImageFiles({asset.sha256: data})
    for value in ("CE", "ce", " CE.svg ", "Ce.PNG", "v1.2", "V1.2.jpg"):
        found = chosen_for(doc, value, files)
        assert found.image is not None and found.image.data == data, value
    assert chosen_for(doc, "UKCA", files).problem == "The label has no image named UKCA."
    assert chosen_for(doc, "  ", files).problem == "The image name is empty."
    assert "data is missing" in chosen_for(doc, "CE", {}).problem


def test_the_model_lists_the_assets_of_a_source():
    with pytest.raises(ValueError, match="unlisted asset"):
        document(EmbeddedImages(images={"CE": "0" * 64}, name=name()))


def test_a_file_in_the_folder(photos):
    files = ImageFiles({}, photos)
    found = chosen_for(folder(), "a.png", files)
    assert (found.image.sha256, found.image.media_type) == (sha(png()), "image/png")
    assert found.image.data == png()
    for value in ("small/b.svg", "small\\b.svg", "./small/b.svg"):
        assert chosen_for(folder(), value, files).image.media_type == "image/svg+xml"
    assert chosen_for(folder('f"{sku}.png"'), "a", files).image is not None


def test_the_folder_has_an_absolute_fallback(photos):
    moved = ImageFiles({}, photos / "elsewhere")
    assert "photos is not found" in chosen_for(folder(), "a.png", moved).problem
    doc = folder(absolute=str(photos / "photos"))
    assert chosen_for(doc, "a.png", moved).image is not None
    assert chosen_for(doc, "a.png", {}).image is not None  # a label that is not saved


@pytest.mark.parametrize(
    "value",
    ["../secret.png", "small/../../secret.png", "..\\secret.png", "/etc/x.png", "C:x.png",
     "C:\\x.png", "\\\\host\\share\\x.png", "a.png:stream.png", "a\0.png", "//host/x.png", "."],
)  # fmt: skip
def test_a_name_cannot_leave_the_folder(photos, value):
    assert file_in(photos / "photos", value) == "The name must be a path inside the folder."


def test_an_absolute_name_of_a_real_file_is_refused(photos):
    assert isinstance(file_in(photos / "photos", str(photos / "photos" / "a.png")), str)


def test_a_link_cannot_leave_the_folder(photos):
    try:
        os.symlink(photos / "secret.png", photos / "photos" / "link.png")
        os.symlink(photos, photos / "photos" / "up", target_is_directory=True)
        os.symlink(photos / "photos" / "a.png", photos / "photos" / "inside.png")
    except OSError:
        pytest.skip("links need a permission on Windows")
    for value in ("link.png", "up/secret.png"):
        assert "outside the folder" in file_in(photos / "photos", value)
    assert chosen_for(folder(), "inside.png", ImageFiles({}, photos)).image is not None


def test_files_that_cannot_be_used(photos, monkeypatch):
    files = ImageFiles({}, photos)
    (photos / "photos" / "text.png").write_text("not an image")
    (photos / "photos" / "data.txt").write_bytes(png())
    (photos / "photos" / "dir.png").mkdir()
    assert "not in the folder" in chosen_for(folder(), "zz.png", files).problem
    assert "not in the folder" in chosen_for(folder(), "dir.png", files).problem
    assert "must end with" in chosen_for(folder(), "data.txt", files).problem
    assert "must end with" in chosen_for(folder(), "a", files).problem
    assert "not a PNG" in chosen_for(folder(), "text.png", files).problem
    assert isinstance(file_in(photos / "photos", "x" * 5000 + ".png"), str)
    monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 10)
    (photos / "photos" / "big.png").write_bytes(png() + b"0")
    assert "larger than" in chosen_for(folder(), "big.png", files).problem


def test_a_changed_file_is_read_again(photos):
    files, path = ImageFiles({}, photos), photos / "photos" / "a.png"
    first = chosen_for(folder(), "a.png", files).image
    path.write_bytes(png(skia.ColorGREEN, 41, 21))
    second = chosen_for(folder(), "a.png", files).image
    assert second.sha256 == sha(png(skia.ColorGREEN, 41, 21)) != first.sha256
    chosen._FILES._data.clear()
    with pytest.raises(images.ImageError, match="changed while it was used"):
        first.data  # noqa: B018


def test_file_contents_are_not_all_kept(photos, monkeypatch):
    monkeypatch.setattr(chosen, "KEPT_BYTES", 1000)
    for i in range(20):
        (photos / "photos" / f"{i}.png").write_bytes(png(width=60 + i, height=60))
    files = ImageFiles({}, photos)
    found = [chosen_for(folder(), f"{i}.png", files).image for i in range(20)]
    assert len(chosen._FILES._data) < 20
    assert all(sha(f.data) == f.sha256 for f in found)


def test_an_expression_that_fails(photos):
    found = chosen_for(folder("sku / 2"), "x", ImageFiles({}, photos))
    assert found.image is None and "image name has an error" in found.problem


def scene_of(fit, photos, value="a.png"):
    doc = document(FolderImages(folder="photos", name=name()), fit)
    return build_scene(doc, {"sku": Value(value)}, default_library(), None, ImageFiles({}, photos))


@pytest.mark.parametrize(
    ("fit", "corner", "side"),
    # the image is 2:1 in a square box: bars above and below, or none
    [(None, False, True), ("contain", False, True), ("cover", True, True), ("stretch", True, True)],
)
def test_fit(photos, fit, corner, side):
    data = to_png(scene_of(fit, photos), default_library(), 127)
    image = skia.Image.MakeFromEncoded(data)
    red = lambda x, y: skia.ColorGetB(image.toarray and _pixel(image, x, y)) < 100  # noqa: E731
    assert red(50, 5) is corner
    assert red(3, 50) is side and red(50, 50)


def _pixel(image, x, y):
    b, g, r, a = (int(v) for v in image.toarray()[y, x])
    return skia.ColorSetARGB(a, r, g, b)


def test_a_missing_image_prints_nothing_and_shows_why(photos):
    scene = scene_of(None, photos, "zz.png")
    node = scene.find("i")
    assert node.image is None and node.error == "zz.png: The file is not in the folder."
    data, _ = canvas_data(scene, default_library())
    assert data["nodes"][0]["error"] == node.error
    blank = to_png(scene, default_library(), 127)
    assert (skia.Image.MakeFromEncoded(blank).toarray()[..., :3] == 255).all()


def test_the_canvas_gets_a_drawn_image(photos):
    data, _ = canvas_data(scene_of("cover", photos), default_library())
    assert data["nodes"][0]["src"].endswith(f"{sha(png())}.png?w=20&h=20&fit=cover")
