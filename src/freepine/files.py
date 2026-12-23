"""Open and save documents: native file dialogs on the desktop, upload and download in a
browser. Also the question before unsaved changes are discarded."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from nicegui import app, ui

from freepine.dialogs import Frame
from freepine.document import container
from freepine.document.container import EXTENSION
from freepine.document.serialize import DocumentError
from freepine.render import images
from freepine.session import DocumentSession

FILE_TYPES = ("Freepine documents (*.fpine)",)
IMAGE_TYPES = ("Images (*.png;*.jpg;*.jpeg;*.svg)",)
DATA_TYPES = (
    "CSV and Excel files (*.csv;*.tsv;*.txt;*.xlsx;*.xlsm;*.xls)",
    "All files (*.*)",
)
SQLITE_TYPES = ("SQLite databases (*.db;*.sqlite;*.sqlite3;*.db3)", "All files (*.*)")
IMAGE_ACCEPT = ".png,.jpg,.jpeg,.svg"

# ask(kind, suggested file name) -> chosen path, or None when the user cancels
Kind = Literal["open", "save", "image", "data", "sqlite"]
Ask = Callable[[Kind, str], Awaitable[Path | None]]


def display_name(session: DocumentSession) -> str:
    return session.path.name if session.path else "Untitled"


class DocumentFiles:
    """Open and save through file dialogs."""

    browser = False

    def __init__(self, ask: Ask) -> None:
        self.ask = ask

    async def open(self) -> DocumentSession | None:
        path = await self.ask("open", "")
        return DocumentSession.open(path) if path else None

    async def pick_image(self) -> tuple[str, bytes] | None:
        """Ask for an image file: its name and bytes, or None when the user cancels."""
        path = await self.ask("image", "")
        if path is None:
            return None
        if path.stat().st_size > images.MAX_IMAGE_BYTES:
            raise images.ImageError(
                f"The image is larger than {images.MAX_IMAGE_BYTES // 1024**2} MB."
            )
        return path.name, path.read_bytes()

    async def pick_data(self) -> Path | None:
        """Ask for a CSV or Excel file to link. None when the user cancels."""
        return await self.ask("data", "")

    async def pick_sqlite(self) -> Path | None:
        """Ask for a SQLite database file. None when the user cancels."""
        return await self.ask("sqlite", "")

    async def save(self, session: DocumentSession, save_as: bool = False) -> bool:
        """Save the session. Return False when the user cancels."""
        path = session.path
        if path is None or save_as:
            suggested = path.name if path else f"Untitled{EXTENSION}"
            path = await self.ask("save", suggested)
            if path is None:
                return False
            if path.suffix.lower() != EXTENSION:
                path = path.with_name(path.name + EXTENSION)
        session.save(path)
        return True


async def native_ask(kind: Kind, suggested: str) -> Path | None:
    """The pywebview file dialog of the desktop window."""
    import webview

    window = app.native.main_window
    assert window is not None
    dialog = webview.FileDialog.SAVE if kind == "save" else webview.FileDialog.OPEN
    types = {"image": IMAGE_TYPES, "data": DATA_TYPES, "sqlite": SQLITE_TYPES}.get(kind, FILE_TYPES)
    result = await window.create_file_dialog(dialog, save_filename=suggested, file_types=types)
    if not result:
        return None
    return Path(result[0] if isinstance(result, tuple | list) else result)


class BrowserFiles(DocumentFiles):
    """Browser mode: open by upload, save by download. A document has no path there."""

    browser = True

    def __init__(self) -> None:
        super().__init__(native_ask)

    async def open(self) -> DocumentSession | None:
        result: asyncio.Future[DocumentSession | None] = asyncio.get_running_loop().create_future()

        async def uploaded(event) -> None:
            try:
                package = container.from_bytes(await event.file.read())
            except DocumentError as error:
                ui.notify(f"{event.file.name} cannot be opened: {error}", type="negative")
                return
            if not result.done():
                result.set_result(DocumentSession(package))
            dialog.close()

        with ui.dialog() as dialog, ui.card():
            ui.label("Open a document").classes("text-lg")
            ui.upload(on_upload=uploaded, auto_upload=True).props(f'accept="{EXTENSION}"')
        dialog.on("hide", lambda: result.done() or result.set_result(None))
        dialog.open()
        return await result

    async def pick_data(self) -> Path | None:
        """A linked source is a file on disk: a browser upload has no path."""
        ui.notify("Linking a data file needs the desktop window.", type="warning")
        return None

    async def pick_sqlite(self) -> Path | None:
        ui.notify("Linking a data file needs the desktop window.", type="warning")
        return None

    async def pick_image(self) -> tuple[str, bytes] | None:
        result: asyncio.Future[tuple[str, bytes] | None] = (
            asyncio.get_running_loop().create_future()
        )

        async def uploaded(event) -> None:
            if not result.done():
                result.set_result((event.file.name, await event.file.read()))
            dialog.close()

        with ui.dialog() as dialog, ui.card():
            ui.label("Add an image").classes("text-lg")
            ui.label("PNG, JPEG or SVG").classes("text-xs text-grey-7")
            ui.upload(
                on_upload=uploaded, auto_upload=True, max_file_size=images.MAX_IMAGE_BYTES
            ).props(f'accept="{IMAGE_ACCEPT}"')
        dialog.on("hide", lambda: result.done() or result.set_result(None))
        dialog.open()
        return await result

    async def save(self, session: DocumentSession, save_as: bool = False) -> bool:
        name = session.path.name if session.path else f"Untitled{EXTENSION}"
        ui.download.content(container.to_bytes(session.package), name, "application/zip")
        session.history.mark_saved()
        return True


def make_files() -> DocumentFiles:
    """Native dialogs in the desktop window, upload and download in a browser."""
    if app.native.main_window is not None:
        return DocumentFiles(native_ask)
    return BrowserFiles()


async def ask_to_save(name: str) -> Literal["save", "discard", "cancel"]:
    """Ask what to do with unsaved changes."""
    with ui.dialog() as dialog:
        frame = Frame("Unsaved changes", 510, "unsaved-dialog")
    with frame.body:
        ui.label(f"Save the changes to {name}?").classes("text-base")
        ui.label("Your changes are lost if you do not save them.").classes("text-grey-8")
        with frame.actions:
            ui.button("Don't save", on_click=lambda: dialog.submit("discard")).props(
                "flat color=negative"
            ).mark("unsaved-discard")
            ui.space()
            ui.button("Cancel", on_click=lambda: dialog.submit("cancel")).props(
                "flat autofocus"
            ).mark("unsaved-cancel")
            ui.button("Save", on_click=lambda: dialog.submit("save")).mark("unsaved-save")
    answer = await dialog
    dialog.delete()
    return answer or "cancel"
