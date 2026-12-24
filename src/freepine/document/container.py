"""The `.fpine` ZIP container (ADR-0015).

Entries: `mimetype` (first, stored), `document.json`, `assets/<sha256>.<ext>` and an
optional `thumbnail.png`. Other entries are ignored on read and dropped on save.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from freepine.document.model import ASSET_TYPES, Asset, LabelDocument
from freepine.document.serialize import DocumentError, from_json, to_json

MIMETYPE = b"application/vnd.freepine+zip"
EXTENSION = ".fpine"

MAX_ENTRIES = 10_000
MAX_DOCUMENT_BYTES = 64 * 1024**2
MAX_ASSET_BYTES = 256 * 1024**2
MAX_TOTAL_BYTES = 1024**3

# Fixed entry metadata, so that the same document always gives the same bytes.
_DATE = (1980, 1, 1, 0, 0, 0)
_ASSET_NAME = re.compile(r"^assets/([0-9a-f]{64})\.([a-z0-9]+)$")


@dataclass
class DocumentPackage:
    """A document and the bytes of its assets, keyed by SHA-256."""

    document: LabelDocument
    assets: dict[str, bytes] = field(default_factory=dict)
    # False: the file on disk has no document ID yet; the one in `document` is new and is
    # written at the next save (ADR-0036)
    id_saved: bool = True

    def add_asset(self, data: bytes, media_type: str, name: str) -> Asset:
        """Store an asset once and list it in the document. Return its entry."""
        digest = hashlib.sha256(data).hexdigest()
        for asset in self.document.assets:
            if asset.sha256 == digest:
                return asset
        asset = Asset(sha256=digest, media_type=media_type, name=name)
        self.document.assets.append(asset)
        self.assets[digest] = data
        return asset


# ---------------------------------------------------------------- writing


def _info(name: str, compress: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_DATE)
    info.compress_type = compress
    info.create_system = 3
    info.external_attr = 0o644 << 16
    return info


def write(package: DocumentPackage, stream: BinaryIO, thumbnail: bytes | None = None) -> None:
    """Write the package as a ZIP to a binary stream."""
    document = package.document
    text = to_json(document)  # checks the document first
    for asset in document.assets:
        data = package.assets.get(asset.sha256)
        if data is None:
            raise DocumentError(f"The data of asset {asset.name!r} is missing.")
        if hashlib.sha256(data).hexdigest() != asset.sha256:
            raise DocumentError(f"The data of asset {asset.name!r} does not match its hash.")

    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(_info("mimetype", zipfile.ZIP_STORED), MIMETYPE)
        archive.writestr(_info("document.json", zipfile.ZIP_DEFLATED), text.encode("utf-8"))
        for asset in sorted(document.assets, key=lambda a: a.sha256):
            archive.writestr(
                _info(asset.entry_name, zipfile.ZIP_DEFLATED), package.assets[asset.sha256]
            )
        if thumbnail is not None:
            archive.writestr(_info("thumbnail.png", zipfile.ZIP_STORED), thumbnail)


def to_bytes(package: DocumentPackage, thumbnail: bytes | None = None) -> bytes:
    buffer = io.BytesIO()
    write(package, buffer, thumbnail)
    return buffer.getvalue()


def _mode_for(path: Path) -> int:
    """Keep the mode of an existing file. A new file gets the usual mode for the umask."""
    try:
        return os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def save(package: DocumentPackage, path: str | os.PathLike, thumbnail: bytes | None = None) -> None:
    """Save atomically: write a temporary file in the same folder, then rename it."""
    path = Path(path)
    data = to_bytes(package, thumbnail)  # fails before the file system is touched
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, _mode_for(path))
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


# ---------------------------------------------------------------- reading


def _check_name(name: str) -> None:
    if (
        not name
        or name.startswith(("/", "\\"))
        or "\\" in name
        or re.match(r"^[A-Za-z]:", name)
        or ".." in name.split("/")
        or "\0" in name
    ):
        raise DocumentError(f"The file contains an unsafe entry name: {name!r}.")


def _read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        raise DocumentError(f"The entry {info.filename!r} is too large.")
    try:
        with archive.open(info) as stream:
            data = stream.read(limit + 1)
    except (zipfile.BadZipFile, zlib.error, OSError, EOFError) as error:
        raise DocumentError(f"The entry {info.filename!r} is damaged.") from error
    if len(data) > limit:  # the size in the directory was wrong
        raise DocumentError(f"The entry {info.filename!r} is too large.")
    return data


def read_entries(stream: BinaryIO) -> tuple[bytes, dict[str, bytes]]:
    """Check the container and return the raw `document.json` and asset bytes.

    Asset bytes are keyed by entry name and verified against the hash in the name.
    The JSON is not parsed.
    """
    try:
        archive = zipfile.ZipFile(stream)
    except (zipfile.BadZipFile, OSError) as error:
        raise DocumentError("This is not a Freepine document (not a ZIP file).") from error

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise DocumentError("The file contains too many entries.")
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise DocumentError("The file contains duplicate entries.")
        for name in names:
            _check_name(name)
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            raise DocumentError("The file is too large.")

        if not infos or infos[0].filename != "mimetype":
            raise DocumentError("This is not a Freepine document (no mimetype entry).")
        if _read(archive, infos[0], 256) != MIMETYPE:
            raise DocumentError("This is not a Freepine document (wrong mimetype).")
        if "document.json" not in names:
            raise DocumentError("The file has no document.json entry.")

        text = b""
        assets: dict[str, bytes] = {}
        for info in infos:
            if info.filename == "document.json":
                text = _read(archive, info, MAX_DOCUMENT_BYTES)
                continue
            match = _ASSET_NAME.match(info.filename)
            if match is None:
                continue  # mimetype, thumbnail.png and unknown entries
            digest, extension = match.groups()
            if extension not in ASSET_TYPES.values():
                continue
            data = _read(archive, info, MAX_ASSET_BYTES)
            if hashlib.sha256(data).hexdigest() != digest:
                raise DocumentError(f"The asset {info.filename!r} is damaged.")
            assets[info.filename] = data
    return text, assets


def read(stream: BinaryIO) -> DocumentPackage:
    """Read and validate a package from a binary stream."""
    from freepine.render.images import too_large  # Skia: only when a label opens

    text, data = read_entries(stream)
    document = from_json(text)
    id_saved = "document_id" in json.loads(text)  # valid JSON: from_json read it
    assets: dict[str, bytes] = {}
    for asset in document.assets:
        if asset.entry_name not in data:
            raise DocumentError(f"The asset {asset.name!r} is missing from the file.")
        if too_large(data[asset.entry_name]):  # an import refuses it too (#422)
            raise DocumentError(f"The image {asset.name!r} has too many pixels.")
        assets[asset.sha256] = data[asset.entry_name]
    return DocumentPackage(document, assets, id_saved)


def from_bytes(data: bytes) -> DocumentPackage:
    return read(io.BytesIO(data))


def load(path: str | os.PathLike) -> DocumentPackage:
    with open(path, "rb") as stream:
        return read(stream)
