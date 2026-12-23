"""Print settings kept on this machine, never in the document: the last printer per media,
whether the editor shows the printable area, and the unit in which it shows lengths."""

from __future__ import annotations

import json
import os
from pathlib import Path

from freepine.recovery import data_dir
from freepine.units import NAMES

SETTINGS_FILE = "print-settings.json"


class PrintSettings:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else data_dir() / SETTINGS_FILE
        self.last_printer: dict[str, str] = {}
        self.show_printable = True  # ADR-0022: on by default
        self.unit = "mm"  # a key of units.NAMES (#241)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            last = data.get("last_printer", {}) if isinstance(data, dict) else {}
            self.last_printer = {str(k): str(v) for k, v in last.items()}
            self.show_printable = bool(data.get("show_printable", True))
            unit = str(data.get("unit"))
            self.unit = unit if unit in NAMES else "mm"
        except (OSError, ValueError, AttributeError):
            pass  # no settings yet, or unreadable: start again

    def remember(self, media_key: str, queue: str) -> None:
        self.last_printer[media_key] = queue
        self._save()

    def set_show_printable(self, on: bool) -> None:
        self.show_printable = on
        self._save()

    def set_unit(self, key: str) -> None:
        self.unit = key
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        data = {
            "last_printer": self.last_printer,
            "show_printable": self.show_printable,
            "unit": self.unit,
        }
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
