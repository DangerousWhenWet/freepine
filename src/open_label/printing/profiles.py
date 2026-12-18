"""Printer profiles: the printable area and offset of a printer for one media size (ADR-0021).

Values are in millimetres, in the coordinates of the label design: x to the right, y down.
For tape, x runs along the tape and y across it (ADR-0017, P-touch convention).

- The margins are the strips of the label at each side that the printer cannot print.
- The offset moves the content when the page for the printer is built. It corrects where
  the printer puts the page; it never changes the design.

Each value comes from the highest layer that has it: the driver report, then a built-in
profile, then the user's values.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from open_label.document.model import Media, Mm, Model, NonNegativeMm
from open_label.recovery import data_dir

PROFILES_FILE = "printer-profiles.json"
FIELDS = ("margin_left", "margin_top", "margin_right", "margin_bottom", "offset_x", "offset_y")
MARGINS = FIELDS[:4]
Source = Literal["driver", "built-in", "user", "none"]
Platform = Literal["linux", "windows", "macos"]


class ProfileError(ValueError):
    """A profile file cannot be read. The message is for the user."""


class ProfileValues(Model):
    """Some or all profile values. A missing value is left to a lower layer."""

    margin_left: NonNegativeMm | None = None
    margin_top: NonNegativeMm | None = None
    margin_right: NonNegativeMm | None = None
    margin_bottom: NonNegativeMm | None = None
    offset_x: Mm | None = None
    offset_y: Mm | None = None

    def given(self) -> dict[str, float]:
        return {name: value for name in FIELDS if (value := getattr(self, name)) is not None}


@dataclass(frozen=True)
class PrinterIdentity:
    """What open-label knows of a print queue, to match built-in profiles."""

    queue: str  # the name of the print queue on this machine
    model: str  # the printer model, for example "Brother PT-D600"
    driver: str  # the driver name, for example "Brother PT-P700 Foomatic/ptouch-pt"
    platform: Platform


class BuiltinProfile(Model):
    """Values for a printer and driver combination that has been measured (ADR-0010)."""

    name: str
    platform: Platform
    model: str  # regular expression, matched anywhere in the model, case ignored
    driver: str  # regular expression, matched anywhere in the driver name, case ignored
    source: str  # where the values come from, for example an issue with the measurements
    black_only: bool = False  # prints black dots only: open-label dithers (ADR-0023)
    media: dict[str, ProfileValues]

    def matches(self, printer: PrinterIdentity) -> bool:
        return (
            printer.platform == self.platform
            and re.search(self.model, printer.model, re.IGNORECASE) is not None
            and re.search(self.driver, printer.driver, re.IGNORECASE) is not None
        )


def current_platform() -> Platform:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _number(value: float) -> str:
    return f"{value:g}"


def media_key(media: Media) -> str:
    """The media size a profile applies to.

    Tape: the tape width. Roll: the label size and the labels across. Sheet: the page size.
    """
    if media.kind == "tape":
        return f"tape {_number(media.height)} mm"
    if media.kind == "sheet":
        assert media.page is not None
        return f"sheet {_number(media.page.width)} x {_number(media.page.height)} mm"
    across = f", {media.columns} across" if media.columns > 1 else ""
    return f"roll {_number(media.width)} x {_number(media.height)} mm{across}"


# ---------------------------------------------------------------- built-in profiles


class _Builtins(Model):
    profiles: list[BuiltinProfile]


def builtin_profiles() -> list[BuiltinProfile]:
    text = resources.files("open_label.printing").joinpath("builtin_profiles.json").read_text()
    return _Builtins.model_validate_json(text).profiles


def find_builtin(
    printer: PrinterIdentity, key: str, profiles: list[BuiltinProfile] | None = None
) -> BuiltinProfile | None:
    """The first built-in profile for this printer that has values for this media."""
    for profile in builtin_profiles() if profiles is None else profiles:
        if profile.matches(printer) and key in profile.media:
            return profile
    return None


# ---------------------------------------------------------------- user values


class _UserEntry(Model):
    printer: str  # queue name
    media: str  # media_key
    values: ProfileValues


class _UserFile(Model):
    version: Literal[1] = 1
    profiles: list[_UserEntry] = Field(default_factory=list)


class ProfileStore:
    """The user's profile values, in the user's application data folder."""

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else data_dir() / PROFILES_FILE
        self._entries: dict[tuple[str, str], ProfileValues] = {}
        self.load()

    def load(self) -> None:
        self._entries = {}
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        try:
            data = _UserFile.model_validate_json(text)
        except ValidationError as error:
            raise ProfileError(f"The printer profiles in {self.path} cannot be read.") from error
        self._entries = {(e.printer, e.media): e.values for e in data.profiles}

    def get(self, queue: str, key: str) -> ProfileValues | None:
        return self._entries.get((queue, key))

    def set(self, queue: str, key: str, values: ProfileValues) -> None:
        if values.given():
            self._entries[(queue, key)] = values
        else:
            self._entries.pop((queue, key), None)
        self._save()

    def reset(self, queue: str, key: str) -> None:
        """Remove the user's values, so the built-in or driver values apply again."""
        if self._entries.pop((queue, key), None) is not None:
            self._save()

    def _save(self) -> None:
        entries = [
            _UserEntry(printer=queue, media=key, values=values)
            for (queue, key), values in sorted(self._entries.items())
        ]
        text = json.dumps(
            _UserFile(profiles=entries).model_dump(mode="json", exclude_none=True), indent=2
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(text + "\n", encoding="utf-8")
        os.replace(temporary, self.path)


# ---------------------------------------------------------------- resolution


@dataclass
class Profile:
    """The values that apply to one printer and media, and where each came from."""

    printer: PrinterIdentity
    media: str
    margin_left: float = 0.0
    margin_top: float = 0.0
    margin_right: float = 0.0
    margin_bottom: float = 0.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    sources: dict[str, Source] = field(default_factory=lambda: dict.fromkeys(FIELDS, "none"))
    builtin: BuiltinProfile | None = None
    black_only: bool = False  # open-label makes the dots (ADR-0023)

    @property
    def known(self) -> bool:
        """False when no layer gave the printable area: open-label assumes the full label."""
        return any(self.sources[name] != "none" for name in MARGINS)

    def printable(self, media: Media) -> tuple[float, float, float, float]:
        """The printable rectangle of one label: x, y, width, height."""
        width = max(0.0, media.width - self.margin_left - self.margin_right)
        height = max(0.0, media.height - self.margin_top - self.margin_bottom)
        return (self.margin_left, self.margin_top, width, height)


def resolve(
    printer: PrinterIdentity,
    media: Media,
    driver: ProfileValues | None = None,
    store: ProfileStore | None = None,
    builtins: list[BuiltinProfile] | None = None,
) -> Profile:
    """Combine the layers. A value from a higher layer overrides a lower one."""
    key = media_key(media)
    profile = Profile(printer, key)
    builtin = find_builtin(printer, key, builtins)
    profile.builtin = builtin
    # Black-only is a property of the printer, for every media size.
    known = builtin_profiles() if builtins is None else builtins
    profile.black_only = any(p.black_only and p.matches(printer) for p in known)
    layers: list[tuple[Source, ProfileValues | None]] = [
        ("driver", driver),
        ("built-in", builtin.media[key] if builtin else None),
        ("user", store.get(printer.queue, key) if store else None),
    ]
    for source, values in layers:
        if values is None:
            continue
        for name, value in values.given().items():
            setattr(profile, name, value)
            profile.sources[name] = source
    return profile
