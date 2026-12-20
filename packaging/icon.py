"""Make the Windows icon (.ico) from the two Pine Tag SVGs, with Skia (issue #155).

Run python packaging/icon.py to refresh the app assets after editing either SVG.
Each size is stored as PNG data, which Windows reads since Vista.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "src" / "freepine" / "assets"
SIZES = (16, 20, 24, 32, 48, 64, 256)


def render_png(size: int) -> bytes:
    import skia

    source = ASSETS / ("freepine-small.svg" if size <= 20 else "freepine.svg")
    svg = skia.SVGDOM.MakeFromStream(skia.MemoryStream(source.read_bytes()))
    surface = skia.Surface(size, size)
    canvas = surface.getCanvas()
    canvas.clear(skia.ColorTRANSPARENT)
    canvas.scale(size / 64, size / 64)
    svg.render(canvas)
    return surface.makeImageSnapshot().encodeToData(skia.EncodedImageFormat.kPNG, 100).bytes()


def make_ico(output: Path, sizes=SIZES) -> Path:
    images = [render_png(size) for size in sizes]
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
    if len(sys.argv) == 1:
        (ASSETS / "freepine.png").write_bytes(render_png(256))
        print(make_ico(ASSETS / "freepine.ico"))
    elif len(sys.argv) == 2:
        print(make_ico(Path(sys.argv[1])))
    else:
        sys.exit(__doc__)
