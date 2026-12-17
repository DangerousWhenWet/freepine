"""NiceGUI application shell."""

import os
import sys

from nicegui import app, ui

from open_label import __version__

TITLE = "open-label"
WINDOW_SIZE = (1280, 800)


def root() -> None:
    """Build the main page. Placeholder layout until the editor exists."""
    with ui.header().classes("items-center gap-2 py-1"):
        ui.label(TITLE).classes("text-lg font-medium").mark("app-title")
        ui.space()
        for name, icon in [("New", "note_add"), ("Open", "folder_open"), ("Save", "save")]:
            ui.button(name, icon=icon).props("flat dense color=white").disable()
        ui.button("Print", icon="print").props("flat dense color=white").disable()

    with ui.right_drawer(fixed=True, bordered=True).props("width=300").mark("properties-panel"):
        ui.label("Properties").classes("text-base font-medium")
        ui.label("Nothing selected.").classes("text-grey-7")

    with ui.column().classes("w-full items-center p-8").mark("canvas-area"):
        ui.label("Canvas").classes("text-grey-7")

    with ui.footer().classes("py-0 px-2 bg-grey-2 text-grey-8 text-xs"):
        ui.label(f"open-label {__version__}")


def configure_native_backend() -> None:
    """Select the pywebview backend for this platform.

    Linux uses Qt through PySide6 (LGPL). PyQt6 is GPL, so it must not be used.
    Windows uses the pywebview default (Edge WebView2).
    """
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyside6")
        app.native.start_args["gui"] = "qt"


def run(*, native: bool = True, port: int | None = None) -> None:
    if native:
        configure_native_backend()
        ui.run(
            root,
            title=TITLE,
            native=True,
            window_size=WINDOW_SIZE,
            port=port,
            reload=False,
            show_welcome_message=False,
        )
    else:
        ui.run(root, title=TITLE, host="127.0.0.1", port=port or 8080, reload=False)
