"""Trust for SQL queries (ADR-0028). A query from a file runs only when the user agrees.
Trust is kept on this computer, for the exact connection details and query text."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from freepine.appdata import data_dir
from freepine.data import paths
from freepine.document.model import SqlSource

TRUST_FILE = "trusted-queries.json"


def key(source: SqlSource, document_dir: str | os.PathLike | None) -> str:
    """The identity of a query: connection details and query text. Parameter values and
    the row limit are not part of it: parameters are never put into the query text.

    A SQLite file counts with the full paths where it can be: the same relative path beside
    another label is another file (#423)."""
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
    if source.encryption is not None:  # left out: earlier answers stay valid (ADR-0053)
        fields["encryption"] = source.encryption
    if source.driver == "sqlite":
        files = paths.candidates(source, document_dir)
        fields["path"] = [os.path.normcase(f) for f in files]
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

    def trusts(self, source: SqlSource, document_dir: str | os.PathLike | None) -> bool:
        return key(source, document_dir) in self.keys

    def add(self, source: SqlSource, document_dir: str | os.PathLike | None) -> None:
        if self.trusts(source, document_dir):
            return
        self.keys.add(key(source, document_dir))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        data = {"queries": sorted(self.keys)}
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
