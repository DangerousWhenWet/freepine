import io
import os
import struct
import zipfile
import zlib

import pytest

from freepine.document import DocumentError, container, load, save
from freepine.document.container import MIMETYPE, from_bytes, to_bytes


def entries(data: bytes) -> list[zipfile.ZipInfo]:
    return zipfile.ZipFile(io.BytesIO(data)).infolist()


def rezip(data: bytes, change=None, add=(), first=None) -> bytes:
    """Copy a container, optionally changing or adding entries."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        if first is not None:
            dst.writestr(*first)
        for info in src.infolist():
            content = src.read(info)
            if change:
                result = change(info.filename, content)
                if result is None:
                    continue
                content = result
            dst.writestr(info.filename, content)
        for name, content in add:
            info = zipfile.ZipInfo("x")
            info.filename = name  # as given: on Windows, ZipInfo(name) turns \\ into /
            dst.writestr(info, content)
    return out.getvalue()


def test_save_and_load_round_trip(tmp_path, package):
    path = tmp_path / "label.fpine"
    save(package, path)
    loaded = load(path)
    assert loaded.document == package.document
    assert loaded.assets == package.assets


def test_layout_of_the_zip(package):
    infos = entries(to_bytes(package, thumbnail=b"png"))
    names = [i.filename for i in infos]
    asset = package.document.assets[0]
    assert names == ["mimetype", "document.json", f"assets/{asset.sha256}.png", "thumbnail.png"]
    assert infos[0].compress_type == zipfile.ZIP_STORED
    assert zipfile.ZipFile(io.BytesIO(to_bytes(package))).read("mimetype") == MIMETYPE


def test_same_document_gives_same_bytes(package):
    first = to_bytes(package)
    assert to_bytes(from_bytes(first)) == first


def test_asset_is_stored_once(package):
    data = package.assets[package.document.assets[0].sha256]
    again = package.add_asset(data, "image/png", "copy.png")
    assert again is package.document.assets[0]
    assert len(package.document.assets) == 1


def test_thumbnail_and_unknown_entries_are_ignored_and_dropped(package):
    data = rezip(to_bytes(package, thumbnail=b"x"), add=[("extra/notes.txt", b"hi")])
    loaded = from_bytes(data)
    assert loaded.document == package.document
    names = [i.filename for i in entries(to_bytes(loaded))]
    assert "extra/notes.txt" not in names
    assert "thumbnail.png" not in names


def test_save_replaces_the_file_atomically(tmp_path, package, monkeypatch):
    path = tmp_path / "label.fpine"
    save(package, path)
    if os.name == "posix":
        os.chmod(path, 0o600)
    before = path.read_bytes()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(container.os, "replace", fail)
    package.document.media.name = "changed"
    with pytest.raises(OSError, match="disk full"):
        save(package, path)
    assert path.read_bytes() == before
    assert os.listdir(tmp_path) == ["label.fpine"]  # no temporary file left

    monkeypatch.undo()
    save(package, path)
    assert load(path).document.media.name == "changed"
    if os.name == "posix":
        assert os.stat(path).st_mode & 0o777 == 0o600  # permissions kept


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_new_file_gets_the_mode_for_the_umask(tmp_path, package):
    umask = os.umask(0o022)
    try:
        save(package, tmp_path / "new.fpine")
    finally:
        os.umask(umask)
    assert os.stat(tmp_path / "new.fpine").st_mode & 0o777 == 0o644


def test_invalid_document_is_not_saved(tmp_path, package):
    path = tmp_path / "label.fpine"
    package.document.elements.append(package.document.elements[0])
    with pytest.raises(ValueError, match="duplicate ID"):
        save(package, path)
    assert not path.exists()


def test_missing_asset_data_is_not_saved(package):
    package.assets.clear()
    with pytest.raises(DocumentError, match="missing"):
        to_bytes(package)


def test_wrong_asset_data_is_not_saved(package):
    package.assets[package.document.assets[0].sha256] = b"other"
    with pytest.raises(DocumentError, match="does not match"):
        to_bytes(package)


def bad(package, **kwargs):
    return rezip(to_bytes(package), **kwargs)


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda p: b"not a zip", "not a ZIP"),
        (lambda p: bad(p, change=lambda n, c: None if n == "mimetype" else c), "no mimetype"),
        (
            lambda p: bad(p, change=lambda n, c: b"text/plain" if n == "mimetype" else c),
            "wrong mimetype",
        ),
        (lambda p: bad(p, change=lambda n, c: None if n == "document.json" else c), "no document"),
        (lambda p: bad(p, add=[("../evil.txt", b"x")]), "unsafe entry name"),
        (lambda p: bad(p, add=[("/etc/evil", b"x")]), "unsafe entry name"),
        (lambda p: bad(p, add=[("C:/evil", b"x")]), "unsafe entry name"),
        (lambda p: bad(p, add=[("..\\evil.txt", b"x")]), "unsafe entry name"),
        pytest.param(
            lambda p: bad(p, add=[("a\\b", b"x")]),
            "unsafe entry name",
            # On Windows, zipfile reads "a\\b" as "a/b", which is safe.
            marks=pytest.mark.skipif(os.name == "nt", reason="zipfile turns \\ into /"),
        ),
        (lambda p: bad(p, change=lambda n, c: b"x" if n.startswith("assets/") else c), "damaged"),
        (
            lambda p: bad(p, change=lambda n, c: None if n.startswith("assets/") else c),
            "missing from the file",
        ),
        (lambda p: bad(p, change=lambda n, c: b"{" if n == "document.json" else c), "not valid"),
    ],
)
def test_bad_files_are_refused(package, make, message):
    with pytest.raises(DocumentError, match=message):
        from_bytes(make(package))


def test_duplicate_entries_are_refused(package):
    with pytest.warns(UserWarning, match="Duplicate name"):
        data = bad(package, add=[("document.json", b"{}")])
    with pytest.raises(DocumentError, match="duplicate"):
        from_bytes(data)


def test_limits(package, monkeypatch):
    data = to_bytes(package)
    monkeypatch.setattr(container, "MAX_ENTRIES", 2)
    with pytest.raises(DocumentError, match="too many entries"):
        from_bytes(data)
    monkeypatch.undo()
    monkeypatch.setattr(container, "MAX_DOCUMENT_BYTES", 100)
    with pytest.raises(DocumentError, match="too large"):
        from_bytes(data)
    monkeypatch.undo()
    monkeypatch.setattr(container, "MAX_TOTAL_BYTES", 100)
    with pytest.raises(DocumentError, match="too large"):
        from_bytes(data)


def test_compression_bomb_is_stopped_by_the_size_limit(package, monkeypatch):
    big = bad(package, add=[(f"assets/{'0' * 64}.png", b"\0" * 10_000_000)])
    monkeypatch.setattr(container, "MAX_ASSET_BYTES", 1_000_000)
    with pytest.raises(DocumentError, match="too large"):
        from_bytes(big)


def png(width: int, height: int) -> bytes:
    """A small PNG file of one colour, 1 bit for each pixel."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = zlib.compress(bytes(1 + (width + 7) // 8) * height, 9)
    header = struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")
    )


def test_an_image_with_too_many_pixels_is_refused(package):
    package.add_asset(png(5000, 5000), "image/png", "normal.png")
    assert from_bytes(to_bytes(package)).assets
    package.add_asset(png(9000, 9000), "image/png", "huge.png")
    with pytest.raises(DocumentError, match=r"'huge\.png' has too many pixels"):
        from_bytes(to_bytes(package))


@pytest.mark.parametrize("text", ["[" * 200_000, '{"a":' * 200_000])
def test_deeply_nested_json_is_refused(package, text):
    data = rezip(
        to_bytes(package),
        change=lambda name, content: text.encode() if name == "document.json" else content,
    )
    with pytest.raises(DocumentError, match="nested too deeply"):
        from_bytes(data)
