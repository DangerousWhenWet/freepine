"""Issue #42: the media library."""

import json

import pytest

from open_label import app
from open_label.document.model import Media
from open_label.media.library import (
    LibraryError,
    MediaLibrary,
    builtin_entries,
    describe,
    same_stock,
    use_entry,
)
from open_label.media_dialog import NEW_MEDIA_ID

TAPE_12 = Media(kind="tape", width=80, height=12)


def test_builtin_entries_are_valid_and_read_only(tmp_path):
    entries = builtin_entries()
    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids)) >= 20
    assert all(e.builtin and e.id.startswith("builtin:") for e in entries)
    assert all(e.media.library_id == e.id and e.name for e in entries)
    assert {e.media.kind for e in entries} == {"tape", "roll", "sheet"}
    library = MediaLibrary(tmp_path / "lib.json")
    with pytest.raises(LibraryError, match="Only your own media"):
        library.remove("builtin:tape-24")


def test_new_documents_start_on_a_builtin_entry():
    assert app.NEW_MEDIA.library_id == NEW_MEDIA_ID
    assert (app.NEW_MEDIA.kind, app.NEW_MEDIA.width, app.NEW_MEDIA.height) == ("roll", 62, 29)


def test_add_replace_remove_and_reload(tmp_path):
    path = tmp_path / "data" / "media-library.json"
    library = MediaLibrary(path)
    entry = library.add(TAPE_12, "  Shelf tape  ")
    assert (entry.name, entry.builtin, entry.media.library_id) == ("Shelf tape", False, entry.id)
    assert library.entries()[0] == entry  # the user's media come first
    with pytest.raises(LibraryError, match="already in your media library"):
        library.add(TAPE_12, "Shelf tape")
    with pytest.raises(LibraryError, match="Give the media a name"):
        library.add(TAPE_12, " ")

    library.set_default(entry.id)
    again = MediaLibrary(path)
    assert again.get(entry.id) == entry
    assert again.default == entry.id

    rounder = TAPE_12.model_copy(update={"corner_radius": 2.0, "name": "other"})
    changed = again.replace(entry.id, rounder)
    assert (changed.name, changed.media.corner_radius) == ("Shelf tape", 2.0)
    again.remove(entry.id)
    assert MediaLibrary(path).user == []


def test_differences_ignore_the_tape_length_and_the_source():
    entry = next(e for e in builtin_entries() if e.id == "builtin:tape-24")
    longer = entry.media.model_copy(update={"width": 120.0, "pitch_x": 120.0})
    assert same_stock(entry.media, longer.model_copy(update={"library_id": None}))
    assert not same_stock(entry.media, longer.model_copy(update={"corner_radius": 1.0}))


def test_using_an_entry_keeps_the_length_of_tape():
    entry = next(e for e in builtin_entries() if e.id == "builtin:tape-24")
    taken = use_entry(TAPE_12, entry)
    assert (taken.width, taken.pitch_x, taken.height) == (80, 80, 24)
    assert use_entry(None, entry).width == entry.media.width
    roll = next(e for e in builtin_entries() if e.media.kind == "roll")
    assert use_entry(TAPE_12, roll) == roll.media


def test_a_damaged_library_file_is_never_overwritten(tmp_path):
    path = tmp_path / "media-library.json"
    path.write_text("{not json")
    library = MediaLibrary(path)
    assert library.problem == f"The media library in {path} cannot be read."
    assert library.user == [] and library.builtins
    with pytest.raises(LibraryError, match="It is not changed"):
        library.add(TAPE_12, "Shelf tape")
    library.set_default("builtin:tape-24")  # quietly not remembered
    assert path.read_text() == "{not json"


def test_the_file_format(tmp_path):
    path = tmp_path / "media-library.json"
    entry = MediaLibrary(path).add(TAPE_12, "Shelf tape")
    data = json.loads(path.read_text())
    assert data["version"] == 1
    (item,) = data["media"]
    assert item["id"] == entry.id and "library_id" not in item
    assert (item["kind"], item["height"]) == ("tape", 12.0)


def test_descriptions():
    by_id = {e.id: e.media for e in builtin_entries()}
    assert describe(by_id["builtin:tape-24"]) == "24 mm tape, labels 50 mm long"
    assert describe(by_id[NEW_MEDIA_ID]) == "Roll, labels 62 x 29 mm"
    assert describe(by_id["builtin:avery-5160"]) == (
        "Sheet 215.9 x 279.4 mm, 3 x 10 labels of 66.675 x 25.4 mm"
    )
