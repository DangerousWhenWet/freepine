"""Paths of file sources: relative to the document, with an absolute fallback (ADR-0015)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from freepine.data import network
from freepine.document.model import CsvSource, FolderImages, SqlSource, XlsxSource

FileSource = CsvSource | XlsxSource | SqlSource  # a SqlSource has a path only for SQLite


def source_paths(
    file: str | os.PathLike, document_dir: str | os.PathLike | None
) -> tuple[str, str]:
    """Return (path, absolute_path) to store for a data file.

    `path` is relative to the document folder, with `/` separators, when that is possible.
    Without a document folder, or on another drive, it is the absolute path.
    """
    absolute = Path(os.path.abspath(file))
    if document_dir is None:
        return str(absolute), str(absolute)
    try:
        relative = os.path.relpath(absolute, os.path.abspath(document_dir))
    except ValueError:  # Windows: another drive
        return str(absolute), str(absolute)
    return PurePosixPath(*Path(relative).parts).as_posix(), str(absolute)


def resolve(
    source: FileSource, document_dir: str | os.PathLike | None, approved: bool = False
) -> Path | None:
    """Return the file of a source, or None when it is not found.

    Order: the path relative to the document folder, then the absolute fallback.
    Paths are normalized as text, so `a/../b` means `b` on every OS (Windows does this
    itself; POSIX would need `a` to exist).

    The search stops at a network path that the user did not allow (`waiting`). `approved`:
    the user saw these paths and agreed, as for the query of a SQLite file.
    """
    return _search(candidates(source, document_dir), document_dir, approved)[0]


def waiting(source: FileSource, document_dir: str | os.PathLike | None) -> Path | None:
    """The network path that stops the search, or None (#419)."""
    return _waiting(candidates(source, document_dir), document_dir)


def waiting_folder(source: FolderImages, document_dir: str | os.PathLike | None) -> Path | None:
    """The network path that stops the search for a folder of images, or None (#419)."""
    return _waiting(folder_candidates(source, document_dir), document_dir, folder=True)


def _search(
    found: list[Path],
    document_dir: str | os.PathLike | None,
    approved: bool = False,
    folder: bool = False,
) -> tuple[Path | None, Path | None]:
    """The first path that exists, and the network path that stopped the search before it."""
    for path in found:
        if not approved and not network.allowed(path, document_dir):
            return None, path
        if path.is_dir() if folder else path.is_file():
            return path, None
    return None, None


def _waiting(
    found: list[Path], document_dir: str | os.PathLike | None, folder: bool = False
) -> Path | None:
    if all(network.allowed(p, document_dir) for p in found):
        return None  # the usual case: no need to look at the disk
    return _search(found, document_dir, folder=folder)[1]


def candidates(source: FileSource, document_dir: str | os.PathLike | None) -> list[Path]:
    """The full paths where `resolve` looks for the file, in order. This does not touch the
    disk: the user may not have agreed yet to read the file."""
    found: list[Path] = []
    if source.path is None:
        return []
    path = Path(source.path)
    if path.is_absolute():
        found.append(path)
    elif document_dir is not None:
        found.append(Path(document_dir) / path)
    if source.absolute_path:
        found.append(Path(source.absolute_path))
    return list(dict.fromkeys(Path(os.path.normpath(c)) for c in found))


def rebase_folder(
    source: FolderImages, old_dir: str | os.PathLike | None, new_dir: str | os.PathLike
) -> None:
    """Update the stored folder of images when the document is saved to another folder."""
    found = folder_of(source, old_dir) or source.absolute_folder
    if found is not None:
        source.folder, source.absolute_folder = source_paths(found, new_dir)


def folder_of(source: FolderImages, document_dir: str | os.PathLike | None) -> Path | None:
    """The folder of an image source, or None when it is not found (ADR-0043): relative to
    the document, then the absolute fallback. The search stops at a network path that the
    user did not allow."""
    return _search(folder_candidates(source, document_dir), document_dir, folder=True)[0]


def folder_candidates(source: FolderImages, document_dir: str | os.PathLike | None) -> list[Path]:
    """The full paths where `folder_of` looks, in order. This does not touch the disk."""
    found = []
    if os.path.isabs(source.folder):
        found.append(source.folder)
    elif document_dir is not None:
        found.append(os.path.join(document_dir, source.folder))
    if source.absolute_folder:
        found.append(source.absolute_folder)
    return [Path(os.path.normpath(f)) for f in found]


def rebase(
    source: FileSource, old_dir: str | os.PathLike | None, new_dir: str | os.PathLike
) -> None:
    """Update the stored paths when the document is saved to another folder."""
    if source.path is None:
        return  # a database server
    found = resolve(source, old_dir)
    if found is None:
        if source.absolute_path is None:
            return  # nothing known to point at; keep what the user stored
        found = Path(source.absolute_path)
    source.path, source.absolute_path = source_paths(found, new_dir)
