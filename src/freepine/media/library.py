"""The media library (ADR-0017): built-in media definitions and the user's own, kept in
the application data folder. A document holds its own copy of its media; the copy
records the library entry it came from in `library_id`."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from pydantic import Field, ValidationError

from freepine.document.model import Media, Model
from freepine.recovery import data_dir
from freepine.units import MM, Unit

LIBRARY_FILE = "media-library.json"
BUILTIN_PREFIX = "builtin:"
USER_PREFIX = "user:"
KIND_NAMES = {"tape": "Tape", "roll": "Roll", "sheet": "Sheet"}


class LibraryError(Exception):
    """The library file cannot be read or changed. The message is for the user."""


class _Entry(Media):
    id: str


class _File(Model):
    version: int = Field(1, ge=1, le=1)
    default: str | None = None  # the entry chosen last for a new document
    media: list[_Entry] = Field(default_factory=list)


@dataclass(frozen=True)
class Entry:
    id: str
    media: Media  # with library_id set to id
    builtin: bool

    @property
    def name(self) -> str:
        return self.media.name


def _entry(item: _Entry, prefix: str, builtin: bool) -> Entry:
    values = item.model_dump(exclude={"id"})
    entry_id = item.id if item.id.startswith(prefix) else prefix + item.id
    values["library_id"] = entry_id
    return Entry(entry_id, Media.model_validate(values), builtin)


def builtin_entries() -> list[Entry]:
    text = resources.files("freepine.media").joinpath("builtin_media.json").read_text("utf-8")
    return [_entry(item, BUILTIN_PREFIX, True) for item in _File.model_validate_json(text).media]


def describe(media: Media, unit: Unit = MM) -> str:
    """A short summary of media for the user. A tape is known by its width in mm."""
    n = unit.number
    if media.kind == "tape":
        return f"{media.height:g} mm tape, labels {n(media.width)} {unit.suffix} long"
    if media.kind == "sheet":
        assert media.page is not None
        return (
            f"Sheet {n(media.page.width)} x {n(media.page.height)} {unit.suffix}, "
            f"{media.columns} x "
            f"{media.rows} labels of {n(media.width)} x {n(media.height)} {unit.suffix}"
        )
    across = f", {media.columns} across" if media.columns > 1 else ""
    return f"Roll, labels {n(media.width)} x {n(media.height)} {unit.suffix}{across}"


def _definition(media: Media) -> dict:
    """The fields that define the stock. The tape length belongs to the design."""
    values = media.model_dump(exclude={"library_id"})
    if media.kind == "tape":  # the pitch follows the length; the gap stays
        values["pitch_x"] -= values.pop("width")
    return values


def same_stock(a: Media, b: Media) -> bool:
    return _definition(a) == _definition(b)


def use_entry(current: Media | None, entry: Entry) -> Media:
    """The media of a document that takes a library entry. Tape keeps the label length
    of a tape document."""
    media = entry.media.model_copy(deep=True)
    if current is not None and current.kind == "tape" and media.kind == "tape":
        gap = media.pitch_x - media.width
        values = {**media.model_dump(), "width": current.width, "pitch_x": current.width + gap}
        media = Media.model_validate(values)
    return media


class MediaLibrary:
    def __init__(
        self, path: str | os.PathLike | None = None, builtins: list[Entry] | None = None
    ) -> None:
        self.path = Path(path) if path is not None else data_dir() / LIBRARY_FILE
        self.builtins = builtin_entries() if builtins is None else builtins
        self.user: list[Entry] = []
        self.default: str | None = None
        self.problem: str | None = None  # set when the file cannot be read
        self.load()

    def load(self) -> None:
        self.user, self.default, self.problem = [], None, None
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as error:
            self.problem = f"The media library cannot be read: {error}"
            return
        try:
            data = _File.model_validate_json(text)
        except ValidationError:
            self.problem = f"The media library in {self.path} cannot be read."
            return
        self.user = [_entry(item, USER_PREFIX, False) for item in data.media]
        self.default = data.default

    def entries(self) -> list[Entry]:
        """The user's entries, then the built-in ones."""
        return [*self.user, *self.builtins]

    def get(self, entry_id: str | None) -> Entry | None:
        return next((e for e in self.entries() if e.id == entry_id), None)

    def entry_for(self, media: Media) -> Entry | None:
        """The library entry a document's media came from, if it is still there."""
        return self.get(media.library_id)

    def differs(self, media: Media) -> bool:
        entry = self.entry_for(media)
        return entry is not None and not same_stock(entry.media, media)

    def add(self, media: Media, name: str) -> Entry:
        name = name.strip()
        if not name:
            raise LibraryError("Give the media a name.")
        if any(e.name == name for e in self.user):
            raise LibraryError(f'"{name}" is already in your media library.')
        entry_id = USER_PREFIX + secrets.token_hex(6)
        values = {**media.model_dump(), "name": name, "library_id": entry_id}
        entry = Entry(entry_id, Media.model_validate(values), False)
        self._save([*self.user, entry])
        return entry

    def replace(self, entry_id: str, media: Media) -> Entry:
        """Give a user entry the stock of `media`. Its name and ID stay."""
        old = self._user_entry(entry_id)
        values = {**media.model_dump(), "name": old.name, "library_id": entry_id}
        entry = Entry(entry_id, Media.model_validate(values), False)
        self._save([entry if e.id == entry_id else e for e in self.user])
        return entry

    def remove(self, entry_id: str) -> None:
        self._user_entry(entry_id)
        self._save([e for e in self.user if e.id != entry_id])

    def set_default(self, entry_id: str) -> None:
        if self.default != entry_id and self.problem is None:
            self.default = entry_id
            self._save(self.user)

    def _user_entry(self, entry_id: str) -> Entry:
        entry = self.get(entry_id)
        if entry is None or entry.builtin:
            raise LibraryError("Only your own media can be changed.")
        return entry

    def _save(self, user: list[Entry]) -> None:
        if self.problem is not None:
            raise LibraryError(f"{self.problem} It is not changed.")
        items = [
            {"id": e.id, **e.media.model_dump(mode="json", exclude={"library_id"})} for e in user
        ]
        data = {"version": 1, "default": self.default, "media": items}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError as error:
            raise LibraryError(f"The media library cannot be saved: {error}") from error
        self.user = user
