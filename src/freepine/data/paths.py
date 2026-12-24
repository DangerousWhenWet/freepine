"""Paths of file sources: relative to the document, with an absolute fallback (ADR-0015)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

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


def resolve(source: FileSource, document_dir: str | os.PathLike | None) -> Path | None:
    """Return the file of a source, or None when it is not found.

    Order: the path relative to the document folder, then the absolute fallback.
    Paths are normalized as text, so `a/../b` means `b` on every OS (Windows does this
    itself; POSIX would need `a` to exist).
    """
    return next((c for c in candidates(source, document_dir) if c.is_file()), None)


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
    the document, then the absolute fallback."""
    found = []
    if os.path.isabs(source.folder):
        found.append(source.folder)
    elif document_dir is not None:
        found.append(os.path.join(document_dir, source.folder))
    if source.absolute_folder:
        found.append(source.absolute_folder)
    return next((Path(os.path.normpath(f)) for f in found if os.path.isdir(f)), None)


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
