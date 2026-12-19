"""Trust for SQL queries (ADR-0028). A query from a file runs only when the user agrees.
Trust is kept on this computer, for the exact connection details and query text."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from open_label.appdata import data_dir
from open_label.document.model import SqlSource

TRUST_FILE = "trusted-queries.json"


def key(source: SqlSource) -> str:
    """The identity of a query: connection details and query text. Parameter values and
    the row limit are not part of it: parameters are never put into the query text."""
    fields = source.model_dump(
        include={
            "driver",
            "path",
            "host",
            "port",
            "database",
            "user",
            "odbc_driver",
            "options",
            "query",
        }
    )
    text = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TrustStore:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else data_dir() / TRUST_FILE
        self.keys: set[str] = set()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.keys = {str(k) for k in data.get("queries", [])}
        except (OSError, ValueError, AttributeError):
            pass  # nothing trusted yet, or unreadable: trust nothing

    def __contains__(self, source: SqlSource) -> bool:
        return key(source) in self.keys

    def add(self, source: SqlSource) -> None:
        if key(source) in self.keys:
            return
        self.keys.add(key(source))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        data = {"queries": sorted(self.keys)}
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
