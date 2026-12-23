"""Files on the network that a label names (#419).

On Windows, looking for a file such as `\\\\server\\share\\a.csv` connects to that server, and
Windows can then send the login of the user. A label can come from another person, so
Freepine asks before the first access. The answer is kept on this computer, for each shared
folder. The shared folder of the label itself needs no question: opening the label already
connected to it."""

from __future__ import annotations

import contextlib
import json
import ntpath
import os
import re
from pathlib import Path

from freepine.appdata import data_dir

NETWORK_FILE = "network-folders.json"
WINDOWS = os.name == "nt"  # other systems do not connect because of a path

_session: set[str] = set()  # allowed until Freepine closes
_stored: dict[Path, set[str]] = {}  # what each file of answers holds


def share(path: str | os.PathLike) -> str | None:
    """The shared folder of a Windows path as `\\\\server\\share`, or None for a path on this
    computer. Another device path counts as a shared folder of its own, because it can lead
    to the network too. This does not touch the disk."""
    text = ntpath.normpath(str(path).replace("/", "\\"))
    if not text.startswith(("\\\\", "\\??\\")):
        return None
    if re.match(r"\\[\\?]\?\\[A-Za-z]:(\\|$)", text):
        return None  # a long path on a drive
    device = re.match(r"\\[\\?][?.]\\", text)
    if device:
        unc = re.match(r"UNC\\(.+)", text[device.end() :], re.IGNORECASE)
        if unc is None:
            return text.lower()
        text = "\\\\" + unc.group(1)
    parts = [p for p in text.split("\\") if p]
    return ("\\\\" + "\\".join(parts[:2])).lower()


def _file() -> Path:
    return data_dir() / NETWORK_FILE


def _read(file: Path) -> set[str]:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        return {str(s) for s in data.get("folders", [])}
    except (OSError, ValueError, AttributeError):
        return set()  # nothing allowed yet, or unreadable: ask


def allowed(path: str | os.PathLike, document_dir: str | os.PathLike | None) -> bool:
    """Whether Freepine can look for this file without a question."""
    if not WINDOWS:
        return True
    found = share(path)
    if found is None or found in _session:
        return True
    if document_dir is not None and found == share(document_dir):
        return True
    file = _file()
    if file not in _stored:
        _stored[file] = _read(file)
    return found in _stored[file]


def allow(path: str | os.PathLike, remember: bool = True) -> None:
    """The user agreed to use the shared folder of this path, or chose a file in it."""
    found = share(path) if WINDOWS else None
    if found is None:
        return
    _session.add(found)
    if not remember:
        return
    file = _file()
    folders = _read(file) | {found}  # another window can have added some
    _stored[file] = folders
    with contextlib.suppress(OSError):  # it is allowed now: Freepine only asks again later
        file.parent.mkdir(parents=True, exist_ok=True)
        temporary = file.with_name(file.name + ".tmp")
        temporary.write_text(
            json.dumps({"folders": sorted(folders)}, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, file)
