"""Issue #155: the parts of packaging/installer.py and packaging/icon.py that run anywhere.
The installer itself is built and tested by the windows job in CI."""

import importlib.util
import re
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "packaging" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "packaging"))
    return module


installer = load("installer")
icon = load("icon")


@pytest.mark.parametrize(
    ("version", "numeric"),
    [("1.2.0", "1.2.0.0"), ("0.0.1rc1", "0.0.1.0"), ("10.3.12.dev0", "10.3.12.0")],
)
def test_numeric_version(version, numeric):
    assert installer.numeric_version(version) == numeric


def test_icon_has_every_size_as_png(tmp_path):
    data = icon.make_ico(tmp_path / "app.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(icon.SIZES))
    for index, size in enumerate(icon.SIZES):
        width, height, _, _, planes, bits, length, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * index
        )
        assert (width or 256, height or 256, planes, bits) == (size, size, 1, 32)
        png = data[offset : offset + length]
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert struct.unpack(">II", png[16:24]) == (size, size)


def test_inno_setup_script_gets_every_define():
    """installer.py passes each define that open-label.iss uses."""
    script = (ROOT / "packaging" / "open-label.iss").read_text(encoding="utf-8")
    source = (ROOT / "packaging" / "installer.py").read_text(encoding="utf-8")
    used = set(re.findall(r"\{#(\w+)\}", script))
    assert used == {
        "AppVersion",
        "NumericVersion",
        "AppDir",
        "IconFile",
        "WebView2Setup",
        "OutputDir",
    }
    for name in used:
        assert f'"/D{name}=' in source
