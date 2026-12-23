"""Paths of file sources: relative to the document, with an absolute fallback (ADR-0015)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from freepine.document.model import CsvSource, SqlSource, XlsxSource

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
    candidates: list[Path] = []
    if source.path is None:
        return None
    path = Path(source.path)
    if path.is_absolute():
        candidates.append(path)
    elif document_dir is not None:
        candidates.append(Path(document_dir) / path)
    if source.absolute_path:
        candidates.append(Path(source.absolute_path))
    candidates = [Path(os.path.normpath(c)) for c in candidates]
    return next((c for c in candidates if c.is_file()), None)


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
