"""`open-label dump`: print a document as text, for `git diff` (ADR-0015)."""

from __future__ import annotations

import json
import os
from typing import TextIO

from open_label.document.container import read_entries


def dump(path: str | os.PathLike, out: TextIO) -> None:
    """Print `document.json` as stored, then one line per listed asset.

    The JSON is not validated or migrated, so files of any format version print.
    """
    with open(path, "rb") as stream:
        text, entries = read_entries(stream)
    document = text.decode("utf-8", errors="replace")
    out.write(document if document.endswith("\n") else document + "\n")

    try:
        listed = json.loads(text).get("assets", [])
    except (ValueError, AttributeError):
        listed = []
    if not isinstance(listed, list):
        listed = []
    named: set[str] = set()
    for asset in listed:
        if not isinstance(asset, dict):
            continue
        digest = str(asset.get("sha256", ""))
        media_type = str(asset.get("media_type", ""))
        entry = next((n for n in entries if n.startswith(f"assets/{digest}.")), None)
        size = len(entries[entry]) if entry else "missing"
        if entry:
            named.add(entry)
        out.write(f"asset {digest} {media_type} {size} {asset.get('name', '')}\n")
    for entry in sorted(set(entries) - named):
        out.write(f"unlisted {entry} {len(entries[entry])}\n")
