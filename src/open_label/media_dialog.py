"""Dialogs for the media library: choose the media of a new label, and name media
saved to the library (ADR-0017)."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

from nicegui import ui

from open_label.document.model import Media
from open_label.media.library import Entry, LibraryError, MediaLibrary, describe, use_entry

NEW_MEDIA_ID = "builtin:brother-dk-11209"  # 62 x 29 mm die-cut roll, when nothing else is set


def entry_options(library: MediaLibrary) -> dict[str, str]:
    """Select options: the user's media first, then the built-in media."""
    return {e.id: e.name if e.builtin else f"{e.name} (mine)" for e in library.entries()}


async def ask_media_name(default: str) -> str | None:
    """Ask for the name of media saved to the library."""
    with ui.dialog() as dialog, ui.card().classes("min-w-[400px]").mark("media-name-dialog"):
        ui.label("Save media to the library").classes("text-base")
        name = ui.input("Name", value=default).classes("w-full").mark("media-name")
        name.on("keydown.enter", lambda: dialog.submit(name.value))
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=lambda: dialog.submit(None)).props("flat").mark(
                "media-name-cancel"
            )
            ui.button("Save", on_click=lambda: dialog.submit(name.value)).mark("media-name-save")
    answer = await dialog
    dialog.delete()
    return answer


class NewDialog:
    """New label: choose its media from the library. `create` makes the document."""

    def __init__(
        self, library: Callable[[], MediaLibrary], create: Callable[[Media], Awaitable[None]]
    ) -> None:
        self.library = library
        self.create = create
        with ui.dialog() as self.dialog, ui.card().classes("min-w-[520px]").mark("new-dialog"):
            ui.label("New label").classes("text-lg font-medium")
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                self.media = (
                    ui.select({}, label="Media", with_input=True, on_change=self._show)
                    .classes("flex-1")
                    .mark("new-media")
                )
                self.remove_button = (
                    ui.button(icon="delete", on_click=self._remove)
                    .props("flat round dense")
                    .tooltip("Remove from your media library")
                    .mark("new-media-remove")
                )
            self.description = ui.label().classes("text-sm text-grey-8").mark("new-description")
            self.problem = ui.label().classes("text-sm text-negative").mark("new-problem")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat").mark("new-cancel")
                ui.button("Create", on_click=self._create).mark("new-create")

    def open(self) -> None:
        library = self.library()
        library.load()
        options = entry_options(library)
        self.media.set_options(options)
        wanted = library.default if library.default in options else NEW_MEDIA_ID
        self.media.value = wanted if wanted in options else next(iter(options), None)
        self.problem.text = library.problem or ""
        self._show()
        self.dialog.open()

    def _entry(self) -> Entry | None:
        return self.library().get(self.media.value)

    def _show(self, _event: object = None) -> None:
        entry = self._entry()
        self.description.text = describe(entry.media) if entry else ""
        self.remove_button.set_visibility(entry is not None and not entry.builtin)

    def _remove(self) -> None:
        entry = self._entry()
        if entry is None:
            return
        try:
            self.library().remove(entry.id)
        except LibraryError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f'Removed "{entry.name}" from your media library.')
        options = entry_options(self.library())
        self.media.set_options(options, value=NEW_MEDIA_ID if NEW_MEDIA_ID in options else None)
        self._show()

    async def _create(self) -> None:
        entry = self._entry()
        if entry is None:
            return
        with contextlib.suppress(LibraryError):  # if it fails, the choice is not remembered
            self.library().set_default(entry.id)
        self.dialog.close()
        await self.create(use_entry(None, entry))
