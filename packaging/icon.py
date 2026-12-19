"""Make the Windows icon (.ico) from the app's PNG icon, with Skia (issue #155).

Usage: python packaging/icon.py OUTPUT.ico
Each size is stored as PNG data, which Windows reads since Vista.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "open_label" / "assets" / "open-label.png"
SIZES = (16, 24, 32, 48, 64, 256)


def _png(image, size: int) -> bytes:
    import skia

    surface = skia.Surface(size, size)
    canvas = surface.getCanvas()
    canvas.clear(skia.ColorTRANSPARENT)
    paint = skia.Paint(AntiAlias=True)
    canvas.drawImageRect(
        image,
        skia.Rect.MakeWH(size, size),
        skia.SamplingOptions(skia.CubicResampler.Mitchell()),
        paint,
    )
    return surface.makeImageSnapshot().encodeToData(skia.EncodedImageFormat.kPNG, 100).bytes()


def make_ico(output: Path, source: Path = SOURCE, sizes=SIZES) -> Path:
    import skia

    image = skia.Image.open(str(source))
    images = [_png(image, size) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))  # reserved, type 1 = icon, count
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, png in zip(sizes, images, strict=True):
        side = 0 if size >= 256 else size  # 0 means 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(header + entries + data)
    return output


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(make_ico(Path(sys.argv[1])))
