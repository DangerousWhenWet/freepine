"""Black and white dots for black-only printers (ADR-0023).

A page is drawn at the printer's resolution without smoothing. Each pixel's luminance
then goes through an 8 x 8 ordered (Bayer) dither, aligned to the page's dot grid:
pixel (row, column) is black when its ink (1 - luminance) is more than the matrix value
at (row mod 8, column mod 8). Pure black always prints and pure white never does.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import skia

from open_label.render.scene import Scene
from open_label.render.skia_output import draw
from open_label.text.fonts import FontLibrary


def _bayer(size: int) -> np.ndarray:
    matrix = np.array([[0, 2], [3, 1]])
    while matrix.shape[0] < size:
        matrix = np.block([[4 * matrix, 4 * matrix + 2], [4 * matrix + 3, 4 * matrix + 1]])
    return matrix


BAYER8 = (_bayer(8) + 0.5) / 64  # thresholds strictly between 0 and 1


def page_pixels(width_mm: float, height_mm: float, dpi: float) -> tuple[int, int]:
    """The page in whole printer dots: columns and rows."""
    scale = dpi / 25.4
    return max(1, round(width_mm * scale)), max(1, round(height_mm * scale))


def luminance(rgba: np.ndarray) -> np.ndarray:
    """Luminance from 0 (black) to 1 (white) of 8-bit sRGB pixels (Rec. 709 weights)."""
    rgb = rgba[..., :3].astype(np.float32) / 255
    return rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def dither(light: np.ndarray) -> np.ndarray:
    """True where a dot prints. `light` is the luminance per pixel, from 0 to 1."""
    rows, columns = light.shape
    tiled = np.tile(BAYER8, (rows // 8 + 1, columns // 8 + 1))[:rows, :columns]
    return (1.0 - light) > tiled


def page_dots(
    width_mm: float,
    height_mm: float,
    placed: Sequence[tuple[Scene, Sequence[float]]],
    fonts: FontLibrary,
    dpi: float,
) -> np.ndarray:
    """The dots of one printer page: True where a dot prints, rows by columns."""
    columns, rows = page_pixels(width_mm, height_mm, dpi)
    surface = skia.Surface(columns, rows)
    with surface as canvas:
        canvas.clear(skia.ColorWHITE)
        canvas.scale(dpi / 25.4, dpi / 25.4)
        for scene, transform in placed:
            canvas.save()
            canvas.concat(skia.Matrix.MakeAll(*transform, 0, 0, 1))
            draw(canvas, scene, fonts, antialias=False, snap=True)
            canvas.restore()
    pixels = np.zeros((rows, columns, 4), np.uint8)
    info = skia.ImageInfo.Make(columns, rows, skia.kRGBA_8888_ColorType, skia.kUnpremul_AlphaType)
    if not surface.makeImageSnapshot().readPixels(info, pixels, pixels.strides[0]):
        raise RuntimeError("The page pixels cannot be read.")
    return dither(luminance(pixels))


def dots_image(dots: np.ndarray) -> skia.Image:
    """A grey image of the dots: black where a dot prints, white elsewhere. The pixels
    are copied: Skia must not keep a pointer into a temporary buffer."""
    grey = np.ascontiguousarray(np.where(dots, 0, 255).astype(np.uint8))
    return skia.Image.fromarray(grey, colorType=skia.kGray_8_ColorType, copy=True)
