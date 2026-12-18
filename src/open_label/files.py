"""Open and save documents: native file dialogs on the desktop, upload and download in a
browser. Also the question before unsaved changes are discarded."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from nicegui import app, ui

from open_label.document import container
from open_label.document.container import EXTENSION
from open_label.document.serialize import DocumentError
from open_label.session import DocumentSession

FILE_TYPES = ("open-label documents (*.olabel)",)

# ask(kind, suggested file name) -> chosen path, or None when the user cancels
Ask = Callable[[Literal["open", "save"], str], Awaitable[Path | None]]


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


async def native_ask(kind: Literal["open", "save"], suggested: str) -> Path | None:
    """The pywebview file dialog of the desktop window."""
    import webview

    window = app.native.main_window
    assert window is not None
    dialog = webview.FileDialog.OPEN if kind == "open" else webview.FileDialog.SAVE
    result = await window.create_file_dialog(dialog, save_filename=suggested, file_types=FILE_TYPES)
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
    with ui.dialog() as dialog, ui.card().mark("unsaved-dialog"):
        ui.label(f"Save the changes to {name}?").classes("text-base")
        ui.label("Your changes are lost if you do not save them.").classes("text-grey-8")
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=lambda: dialog.submit("cancel")).props("flat").mark(
                "unsaved-cancel"
            )
            ui.button("Don't save", on_click=lambda: dialog.submit("discard")).props(
                "flat color=negative"
            ).mark("unsaved-discard")
            ui.button("Save", on_click=lambda: dialog.submit("save")).mark("unsaved-save")
    answer = await dialog
    dialog.delete()
    return answer or "cancel"
