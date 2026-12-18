"""Test fonts: Noto Sans with another family name and other licence flags (fsType)."""

import struct

import pytest
import skia

from open_label.text.embedding import build_font, font_tables
from open_label.text.fonts import SHIPPED_FONTS


def _name_table(family: str, style: str) -> bytes:
    names = {1: family, 2: style, 4: f"{family} {style}", 6: family.replace(" ", "") + "-" + style}
    records, strings = b"", b""
    for name_id, text in sorted(names.items()):
        data = text.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, name_id, len(data), len(strings))
        strings += data
    return struct.pack(">3H", 0, len(names), 6 + 12 * len(names)) + records + strings


def make_font(family: str, fs_type: int = 0, bold: bool = False) -> bytes:
    style = "Bold" if bold else "Regular"
    source = SHIPPED_FONTS / "noto-sans" / f"NotoSans-{style}.ttf"
    tables = font_tables(skia.Typeface.MakeFromFile(str(source)))
    tables[b"name"] = _name_table(family, style)
    os2 = bytearray(tables[b"OS/2"])
    os2[8:10] = struct.pack(">H", fs_type)
    tables[b"OS/2"] = bytes(os2)
    return build_font(tables)


@pytest.fixture
def font_maker():
    """make_font(family, fs_type=0, bold=False): a test font file."""
    return make_font
