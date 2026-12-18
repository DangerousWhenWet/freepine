"""Issue #63: PNG, JPEG and SVG images: checks and drawing with Skia."""

import hashlib
import io

import pypdf
import pytest
import skia

from open_label.document.container import DocumentPackage
from open_label.document.model import ImageElement, LabelDocument, LabelSize
from open_label.render import images
from open_label.render.scene import build_scene, canvas_data
from open_label.render.skia_output import to_pdf, to_png
from open_label.text.fonts import FontLibrary

SVG = b"""<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10">
  <rect x="0" y="0" width="10" height="10" fill="#ff0000"/>
  <rect x="10" y="0" width="10" height="10" fill="#0000ff"/>
</svg>"""


def png(width=4, height=2, color=skia.ColorGREEN, encode=skia.kPNG) -> bytes:
    surface = skia.Surface(width, height)
    with surface as canvas:
        canvas.clear(color)
    return surface.makeImageSnapshot().encodeToData(encode, 90).bytes()


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def test_inspect_raster_images():
    info = images.inspect(png(40, 10))
    assert (info.media_type, info.width, info.height, info.aspect) == ("image/png", 40, 10, 4)
    assert images.inspect(png(30, 20, encode=skia.kJPEG)).media_type == "image/jpeg"


@pytest.mark.parametrize(
    ("root", "size"),
    [
        ('viewBox="0 0 20 10"', (20, 10)),
        ('width="30mm" height="15mm"', (30 * 96 / 25.4, 15 * 96 / 25.4)),
        ('width="100" height="50" viewBox="0 0 10 5"', (100, 50)),
        ('width="100%" height="100%" viewBox="0,0,8,2"', (8, 2)),
    ],
)
def test_svg_size(root, size):
    data = f'<svg xmlns="http://www.w3.org/2000/svg" {root}></svg>'.encode()
    info = images.inspect(data)
    assert info.media_type == "image/svg+xml"
    assert (info.width, info.height) == pytest.approx(size)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"hello", "not a PNG, JPEG or SVG"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "no size"),
        (b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aa">]><svg>&a;</svg>', "entity"),
        (b"<html><svg></svg></html>", "not an SVG"),
        (b"\x89PNG\r\n\x1a\nbroken", "cannot be read"),
    ],
)
def test_bad_images_are_refused(data, message):
    with pytest.raises(images.ImageError, match=message):
        images.inspect(data)


def test_large_files_are_refused(monkeypatch):
    monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 10)
    with pytest.raises(images.ImageError, match="larger than"):
        images.inspect(png())


def document_with(*sources: tuple[bytes, str, float, float]) -> DocumentPackage:
    package = DocumentPackage(LabelDocument(label=LabelSize(width=20, height=20)))
    for index, (data, media_type, width, height) in enumerate(sources):
        asset = package.add_asset(data, media_type, f"image{index}")
        package.document.elements.append(
            ImageElement(
                id=f"i{index}", y=index * 10, width=width, height=height, asset=asset.sha256
            )
        )
    return package


def rgb(png_bytes: bytes, x: int, y: int) -> tuple[int, int, int]:
    image = skia.Image.MakeFromEncoded(png_bytes)
    pixel = image.toarray(colorType=skia.kRGBA_8888_ColorType)[y, x]
    return tuple(int(v) for v in pixel[:3])


def test_images_fill_their_boxes(fonts):
    package = document_with((png(), "image/png", 20, 10), (SVG, "image/svg+xml", 20, 5))
    scene = build_scene(package.document, None, fonts, None, package.assets)
    out = to_png(scene, fonts, 254)  # 10 px per mm
    assert rgb(out, 100, 50) == (0, 255, 0)  # the PNG, stretched over 20 x 10 mm
    assert rgb(out, 50, 125) == (255, 0, 0) and rgb(out, 150, 125) == (0, 0, 255)
    assert rgb(out, 100, 175) == (255, 255, 255)  # the SVG box ends at 15 mm


def test_svg_stays_vector_in_pdf(fonts):
    package = document_with((SVG, "image/svg+xml", 20, 10))
    pdf = to_pdf(build_scene(package.document, None, fonts, None, package.assets), fonts)
    page = pypdf.PdfReader(io.BytesIO(pdf)).pages[0]
    xobjects = page["/Resources"].get("/XObject", {})
    assert not any(x.get_object().get("/Subtype") == "/Image" for x in xobjects.values())


def test_svg_does_not_load_other_files(fonts, tmp_path):
    (tmp_path / "black.png").write_bytes(png(color=skia.ColorBLACK))
    linked = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">
      <image href="file://{tmp_path}/black.png" width="10" height="10"/></svg>""".encode()
    package = document_with((linked, "image/svg+xml", 20, 20))
    out = to_png(build_scene(package.document, None, fonts, None, package.assets), fonts, 50)
    assert rgb(out, 20, 20) == (255, 255, 255)


def test_missing_data_is_an_error_node(fonts):
    package = document_with((png(), "image/png", 20, 10))
    package.assets.clear()
    node = build_scene(package.document, None, fonts, None, package.assets).find("i0")
    assert node.error == "The image data is missing."
    data, _ = canvas_data(build_scene(package.document, None, fonts), fonts)
    assert data["nodes"][0]["error"]


def test_canvas_gets_urls(fonts):
    package = document_with((png(), "image/png", 20, 10), (SVG, "image/svg+xml", 20, 5))
    data, _ = canvas_data(build_scene(package.document, None, fonts, None, package.assets), fonts)
    raster, vector = data["nodes"]
    assert raster["src"] == f"/_openlabel/image/{hashlib.sha256(png()).hexdigest()}"
    assert vector["src"].endswith(".png?w=20&h=5")


def test_canvas_png_size_is_capped():
    out = images.canvas_png("k", SVG, 400, 200)
    image = skia.Image.MakeFromEncoded(out)
    assert (image.width(), image.height()) == (images.CANVAS_MAX_PX, images.CANVAS_MAX_PX // 2)
