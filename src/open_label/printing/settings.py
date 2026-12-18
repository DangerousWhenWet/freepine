"""Print settings kept on this machine, never in the document: the last printer per media."""

from __future__ import annotations

import json
import os
from pathlib import Path

from open_label.recovery import data_dir

SETTINGS_FILE = "print-settings.json"


class PrintSettings:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else data_dir() / SETTINGS_FILE
        self.last_printer: dict[str, str] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            last = data.get("last_printer", {}) if isinstance(data, dict) else {}
            self.last_printer = {str(k): str(v) for k, v in last.items()}
        except (OSError, ValueError, AttributeError):
            pass  # no settings yet, or unreadable: start again

    def remember(self, media_key: str, queue: str) -> None:
        self.last_printer[media_key] = queue
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        text = json.dumps({"last_printer": self.last_printer}, indent=2, sort_keys=True)
        temporary.write_text(text + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
