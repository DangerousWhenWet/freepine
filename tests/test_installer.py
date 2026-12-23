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
    """installer.py passes each define that freepine.iss uses."""
    script = (ROOT / "packaging" / "freepine.iss").read_text(encoding="utf-8")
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


signing = load("signing")
THUMB = "0123456789ABCDEF0123456789ABCDEF01234567"


def test_no_thumbprint_means_no_signing():
    assert signing.thumbprint({}) is None
    assert signing.thumbprint({"WINDOWS_SIGNING_SHA1": ""}) is None


def test_thumbprint_is_normalized_and_checked():
    spaced = "01 23 45 67 89 ab cd ef 01 23 45 67 89 ab cd ef 01 23 45 67"
    assert signing.thumbprint({"WINDOWS_SIGNING_SHA1": spaced}) == THUMB
    with pytest.raises(SystemExit, match="not a SHA-1 thumbprint"):
        signing.thumbprint({"WINDOWS_SIGNING_SHA1": "CN=Freepine"})


def test_sign_command_uses_sha256_and_a_timestamp():
    command = signing.sign_command("signtool", THUMB, "Freepine.exe")
    assert command == [
        "signtool", "sign", "/fd", "SHA256", "/tr", "http://time.certum.pl", "/td", "SHA256",
        "/sha1", THUMB, "Freepine.exe",
    ]  # fmt: skip


def test_iscc_sign_tool_quotes_with_dollar_q():
    """ISCC's command line does not accept escaped quotes: the path is quoted with $q."""
    path = r"C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\signtool.exe"
    option = signing.iscc_sign_tool(path, THUMB)
    rest = f"sign /fd SHA256 /tr http://time.certum.pl /td SHA256 /sha1 {THUMB} $f"
    assert option == f"/Ssigntool=$q{path}$q {rest}"
    assert '"' not in option


def test_self_signed_certificate_only_for_prereleases():
    test_cert = "CN=Freepine Test Signing"
    signing.refuse_self_signed(test_cert, test_cert, "v1.0.0rc1")
    signing.refuse_self_signed(test_cert, test_cert, None)
    signing.refuse_self_signed("CN=Open Source Developer", "CN=Certum Code Signing CA", "v1.0.0")
    with pytest.raises(SystemExit, match=r"v1\.0\.0 is a release"):
        signing.refuse_self_signed(test_cert, test_cert, "v1.0.0")
    with pytest.raises(SystemExit, match="is a release"):
        signing.refuse_self_signed(test_cert, test_cert, "v10.2.0")
    signing.refuse_self_signed(test_cert, test_cert, "v0.1.0")  # ADR-0051


def test_inno_setup_signs_only_when_asked():
    script = (ROOT / "packaging" / "freepine.iss").read_text(encoding="utf-8")
    start = script.index("#ifdef Sign")
    block = script[start : script.index("#endif", start)]
    assert "SignTool=signtool" in block
    assert "SignedUninstaller=yes" in block


def test_native_icons_match_the_installer_and_use_the_small_mark(tmp_path):
    import skia

    def pixels(png):
        return skia.Image.MakeFromEncoded(png).tobytes()

    assets = icon.ASSETS
    native = (assets / "freepine.ico").read_bytes()
    installer = icon.make_ico(tmp_path / "app.ico").read_bytes()
    assert {16, 20, 24, 32, 48, 256} <= set(icon.SIZES)

    def frame(data, index):
        length, offset = struct.unpack_from("<II", data, 14 + 16 * index)
        return pixels(data[offset : offset + length])

    for index, size in enumerate(icon.SIZES):
        assert frame(native, index) == frame(installer, index)
        if size == 256:
            assert frame(native, index) == pixels((assets / "freepine.png").read_bytes())

        # Only the three-tier mark cuts through (26, 31) in the 64-unit drawing.
        alpha = frame(native, index)[3::4]
        assert alpha[(31 * size // 64) * size + 26 * size // 64] == (255 if size <= 20 else 0)
