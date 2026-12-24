"""Images in labels: PNG, JPEG and SVG assets (issue #63).

Skia draws every image: raster images directly, SVG with Skia's SVG module, so the PDF
keeps SVG artwork as vectors. The editor canvas shows raster images as they are, and SVG
as a PNG that Skia draws here, so the canvas, the preview and the print agree.

An image fills its element box. SVG has no external resources: Skia gets no resource
provider, so links to other files or URLs are not loaded.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ElementTree
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

import skia

MAX_IMAGE_BYTES = 32 * 1024**2
MAX_PIXELS = 50_000_000
CANVAS_PX_PER_MM = 16  # SVG rasters for the editor canvas: about 400 dpi
CANVAS_MAX_PX = 2048
MEDIA_TYPES = ("image/png", "image/jpeg", "image/svg+xml")
_UNITS = {
    "": 1.0,
    "px": 1.0,
    "pt": 96 / 72,
    "pc": 16.0,
    "in": 96.0,
    "cm": 96 / 2.54,
    "mm": 96 / 25.4,
}  # to CSS px


class ImageError(ValueError):
    pass


@dataclass(frozen=True)
class ImageInfo:
    media_type: str
    width: float  # intrinsic size: pixels, or SVG user units
    height: float

    @property
    def aspect(self) -> float:
        return self.width / self.height


def sniff(data: bytes) -> str | None:
    """The media type from the first bytes, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    head = data[:4096].lstrip(b"\xef\xbb\xbf").lstrip()
    if head.startswith(b"<") and b"<svg" in data[:65536]:
        return "image/svg+xml"
    return None


def _length(value: str | None) -> float | None:
    match = re.fullmatch(r"\s*([0-9.]+(?:e[-+]?\d+)?)\s*([a-z]*)\s*", value or "", re.IGNORECASE)
    if not match or match.group(2).lower() not in _UNITS:
        return None  # missing, a percentage, or not a number
    try:
        return float(match.group(1)) * _UNITS[match.group(2).lower()]
    except ValueError:
        return None


def _svg_size(data: bytes) -> tuple[float, float]:
    """The SVG's size in user units: width and height, or else the viewBox."""
    if b"<!ENTITY" in data:
        raise ImageError("SVG files with entity declarations are not supported.")
    try:
        _, root = next(ElementTree.iterparse(io.BytesIO(data), events=("start",)))
    except (ElementTree.ParseError, StopIteration) as error:
        raise ImageError(f"The SVG cannot be read: {error}") from error
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ImageError("The file is not an SVG image.")
    width, height = _length(root.get("width")), _length(root.get("height"))
    if width and height:
        return width, height
    numbers = re.split(r"[\s,]+", (root.get("viewBox") or "").strip())
    try:
        box = [float(n) for n in numbers]
    except ValueError:
        box = []
    if len(box) == 4 and box[2] > 0 and box[3] > 0:
        return box[2], box[3]
    raise ImageError("The SVG has no size: it needs width and height, or a viewBox.")


def too_large(data: bytes) -> bool:
    """Whether a PNG or JPEG has more pixels than Freepine decodes. Reads only the header."""
    if sniff(data) not in ("image/png", "image/jpeg"):
        return False
    image = skia.Image.MakeFromEncoded(data)
    return image is not None and image.width() * image.height() > MAX_PIXELS


def inspect(data: bytes) -> ImageInfo:
    """Check that the data is an image that can be drawn, and return its size."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError(f"The image is larger than {MAX_IMAGE_BYTES // 1024**2} MB.")
    media_type = sniff(data)
    if media_type is None:
        raise ImageError("The file is not a PNG, JPEG or SVG image.")
    if media_type == "image/svg+xml":
        width, height = _svg_size(data)
        if _svg(data) is None:
            raise ImageError("The SVG cannot be read.")
        return ImageInfo(media_type, width, height)
    image = skia.Image.MakeFromEncoded(data)  # reads the header; pixels are decoded later
    if image is None:
        raise ImageError("The image cannot be read.")
    if too_large(data):
        raise ImageError("The image has too many pixels.")
    return ImageInfo(media_type, image.width(), image.height())


# ---------------------------------------------------------------- drawing

_decoded: OrderedDict[tuple[str, str], object] = OrderedDict()  # recent decoded images


def _cached(key: str, kind: str, make: Callable[[], object]) -> object:
    """Decode an image once. Assets are keyed by their SHA-256, so data never changes."""
    if (key, kind) in _decoded:
        _decoded.move_to_end((key, kind))
        return _decoded[key, kind]
    value = _decoded[key, kind] = make()
    while len(_decoded) > 64:
        _decoded.popitem(last=False)
    return value


def _svg(data: bytes) -> skia.SVGDOM | None:
    return skia.SVGDOM.MakeFromStream(skia.MemoryStream(data))


def _size(key: str, media_type: str, data: bytes) -> tuple[float, float] | None:
    if media_type == "image/svg+xml":
        return _cached(key, "size", lambda: _svg_size(data))
    image = _cached(key, "raster", lambda: skia.Image.MakeFromEncoded(data))
    return (image.width(), image.height()) if image is not None else None


def draw(
    canvas: skia.Canvas,
    key: str,
    media_type: str,
    data: bytes,
    width: float,
    height: float,
    antialias: bool = True,
    fit: str = "stretch",
) -> None:
    """Draw an image in the box (0, 0, width, height) of the current canvas units: all of
    it inside the box ("contain"), cut to fill the box ("cover"), or stretched.

    `key` is the asset's SHA-256; decoded images are kept by it.
    """
    if fit != "stretch":
        size = _size(key, media_type, data)
        if size is None:
            return
        scale = (max if fit == "cover" else min)(width / size[0], height / size[1])
        w, h = size[0] * scale, size[1] * scale
        canvas.save()
        canvas.clipRect(skia.Rect.MakeWH(width, height), doAntiAlias=antialias)
        canvas.translate((width - w) / 2, (height - h) / 2)
        draw(canvas, key, media_type, data, w, h, antialias)
        canvas.restore()
        return
    if media_type == "image/svg+xml":
        source_w, source_h = _cached(key, "size", lambda: _svg_size(data))
        dom = _svg(data)  # a fresh DOM: rendering changes its container size
        if dom is None:
            return
        dom.setContainerSize(skia.Size(source_w, source_h))
        canvas.save()
        canvas.clipRect(skia.Rect.MakeWH(width, height), doAntiAlias=antialias)
        canvas.scale(width / source_w, height / source_h)
        dom.render(canvas)
        canvas.restore()
        return
    image = _cached(key, "raster", lambda: skia.Image.MakeFromEncoded(data))
    if image is None:
        return
    sampling = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)
    canvas.drawImageRect(
        image, skia.Rect.MakeWH(width, height), sampling, skia.Paint(AntiAlias=antialias)
    )


def canvas_png(
    key: str,
    data: bytes,
    width: float,
    height: float,
    media_type: str = "image/svg+xml",
    fit: str = "stretch",
) -> bytes:
    """A transparent PNG of an image for the editor canvas, for a box in mm."""
    scale = CANVAS_PX_PER_MM
    if max(width, height) * scale > CANVAS_MAX_PX:
        scale = CANVAS_MAX_PX / max(width, height)
    surface = skia.Surface(max(1, round(width * scale)), max(1, round(height * scale)))
    with surface as canvas:
        canvas.clear(skia.ColorTRANSPARENT)
        canvas.scale(surface.width() / width, surface.height() / height)
        draw(canvas, key, media_type, data, width, height, fit=fit)
    return surface.makeImageSnapshot().encodeToData().bytes()
