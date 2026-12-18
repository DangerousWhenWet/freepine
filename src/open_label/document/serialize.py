"""Canonical `document.json` text and format migrations (ADR-0015)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from open_label.document.model import FORMAT, FORMAT_VERSION, LabelDocument

DECIMALS = 4  # 0.0001 mm

# MIGRATIONS[n] converts a raw format-version-n document to version n + 1.
# Every change to the stored structure adds one entry and increments FORMAT_VERSION.
Migration = Callable[[dict[str, Any]], dict[str, Any]]


def _v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """Version 2 adds `include_fonts` and `fonts` (ADR-0024). Their defaults keep the
    meaning of a version 1 file."""
    return {**data, "format_version": 2}


def _v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    """Version 3 adds counters to variables (ADR-0026). No version 2 variable has one."""
    return {**data, "format_version": 3}


def _v3_to_v4(data: dict[str, Any]) -> dict[str, Any]:
    """Version 4 adds value formats to variables (ADR-0027). No version 3 variable has one."""
    return {**data, "format_version": 4}


def _v4_to_v5(data: dict[str, Any]) -> dict[str, Any]:
    """Version 5 adds print date and time fields (ADR-0027). No version 4 variable has one."""
    return {**data, "format_version": 5}


MIGRATIONS: dict[int, Migration] = {1: _v1_to_v2, 2: _v2_to_v3, 3: _v3_to_v4, 4: _v4_to_v5}


class DocumentError(ValueError):
    """The document cannot be read."""


class NewerFormatError(DocumentError):
    """The document was written by a newer version of open-label."""

    def __init__(self, version: int, supported: int) -> None:
        self.version = version
        self.supported = supported
        super().__init__(
            f"This document uses file format version {version}. This version of OpenLabel "
            f"reads format versions up to {supported}. Install a newer OpenLabel to open it."
        )


def _canonical(value: Any) -> Any:
    if isinstance(value, float):
        value = round(value, DECIMALS)
        return 0.0 if value == 0 else value  # no -0.0
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


def to_json(document: LabelDocument) -> str:
    """Return canonical JSON text: model field order, 2-space indent, rounded numbers.

    Fields that are None are left out. The same document always gives the same text.
    """
    document.check()
    data = document.model_dump(mode="json", exclude_none=True)
    return json.dumps(_canonical(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Bring raw document data of any known older version to the current version."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise DocumentError("This is not an OpenLabel document.")
    version = data.get("format_version")
    if type(version) is not int or version < 1:
        raise DocumentError("The document has no valid format version.")
    if version > FORMAT_VERSION:
        raise NewerFormatError(version, FORMAT_VERSION)
    while version < FORMAT_VERSION:
        data = MIGRATIONS[version](data)
        version += 1
        if data.get("format_version") != version:
            raise AssertionError(f"migration from version {version - 1} did not set the version")
    return data


def from_data(data: Any) -> LabelDocument:
    """Migrate and validate raw document data."""
    data = migrate(data)
    try:
        return LabelDocument.model_validate(data, strict=True)
    except ValidationError as error:
        raise DocumentError(f"The document is not valid: {error}") from error


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not allowed")


def from_json(text: str | bytes) -> LabelDocument:
    """Parse, migrate and validate `document.json` text."""
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except ValueError as error:  # includes JSONDecodeError and UnicodeDecodeError
        raise DocumentError(f"document.json is not valid JSON: {error}") from error
    return from_data(data)
