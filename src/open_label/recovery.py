"""Crash recovery copies of the open document (ADR-0018).

A few seconds after each change, the app writes a recovery copy of the document to
`<app data>/recovery/`: a complete `.olabel` package and a small JSON file with the
original path, the time and the process ID. The user's own file is never written.

The copy is removed when the document has no unsaved changes (after Save), and when the
user chose "Don't save". At start, copies left by processes that no longer run are
offered for restore.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from open_label.document import container
from open_label.session import DocumentSession

DATA_DIR_ENV = "OPEN_LABEL_DATA_DIR"
APP_FOLDER = "open-label"


def data_dir() -> Path:
    """The per-user app data folder. `OPEN_LABEL_DATA_DIR` overrides it."""
    if override := os.environ.get(DATA_DIR_ENV):
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / APP_FOLDER


def recovery_dir() -> Path:
    return data_dir() / "recovery"


def _running(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        finally:
            kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # it runs, as another user
    return True


def _write_atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


@dataclass
class Leftover:
    """A recovery copy from a process that did not exit normally."""

    package: Path
    meta: Path
    original: Path | None
    time: datetime

    @property
    def name(self) -> str:
        return self.original.name if self.original else "Untitled"

    def restore(self) -> DocumentSession:
        """Open the copy. It keeps the original path for Save, has unsaved changes and an
        empty history. The copy itself stays until `discard`."""
        session = DocumentSession(container.load(self.package), self.original)
        session.history.mark_unsaved()
        return session

    def discard(self) -> None:
        self.package.unlink(missing_ok=True)
        self.meta.unlink(missing_ok=True)


def leftovers(folder: Path | None = None) -> list[Leftover]:
    """Recovery copies whose process no longer runs, newest first."""
    folder = folder or recovery_dir()
    found = []
    for meta in folder.glob("*.json"):
        package = meta.with_suffix(".olabel")
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            pid = int(info["pid"])
            time = datetime.fromisoformat(info["time"])
            original = Path(info["path"]) if info.get("path") else None
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not ours, or being written
        if _running(pid) or not package.exists():
            continue
        found.append(Leftover(package, meta, original, time))
    return sorted(found, key=lambda left: (left.time, left.package.name), reverse=True)


class RecoveryWriter:
    """Keeps the recovery copy of this process's open document up to date."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self.id = uuid.uuid4().hex
        self._dropped: DocumentSession | None = None

    @property
    def package(self) -> Path:
        return (self.folder or recovery_dir()) / f"{self.id}.olabel"

    @property
    def meta(self) -> Path:
        return self.package.with_suffix(".json")

    def update(self, session: DocumentSession) -> None:
        """Write the copy if the session has unsaved changes; otherwise remove it."""
        if session is self._dropped or not session.history.modified:
            self.remove()
            return
        data = container.to_bytes(session.package)
        info = {
            "path": str(session.path) if session.path else None,
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "pid": os.getpid(),
        }
        self.package.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(self.package, data)
        _write_atomic(self.meta, json.dumps(info).encode())

    def drop(self, session: DocumentSession) -> None:
        """The user chose not to keep this session's changes."""
        self._dropped = session
        self.remove()

    def remove(self) -> None:
        self.meta.unlink(missing_ok=True)  # first: without it the package is not offered
        self.package.unlink(missing_ok=True)
