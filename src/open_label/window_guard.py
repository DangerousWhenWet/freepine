"""Runs in the desktop window's process: close safely, and never outlive the app.

NiceGUI opens the pywebview window in a child process. `guard_window` is passed as
`webview.start(func=...)`, so it runs in that process. It does two things:

Unsaved changes (#54): NiceGUI does not forward the `closing` event. A close is cancelled
while the window title shows the unsaved-changes mark; the page then asks the user. After
Save or Don't save, the app sets a title without the mark and closes the window again,
and this time the close goes through.

Main process gone (#34): when the app process ends for any reason (SIGTERM, SIGINT, a
crash), the window closes too, and Qt ends its web engine processes.

Keep this module light: it is imported in the window process.
"""

from __future__ import annotations

import multiprocessing
import os
import threading

UNSAVED_MARK = " \u2022"  # the bullet after the document name in the title
CLOSE_EVENT = "openlabel-close"


def has_unsaved_mark(title: str) -> bool:
    return UNSAVED_MARK in title


EXIT_GRACE = 5.0  # seconds to close normally before the process exits hard
_app_gone = threading.Event()


def guard_window() -> None:
    import webview

    for window in webview.windows:
        _guard(window)
    parent = multiprocessing.parent_process()
    if parent is not None:
        threading.Thread(target=_close_with, args=(parent,), daemon=True).start()


def _close_with(parent: multiprocessing.process.BaseProcess) -> None:
    import webview

    parent.join()  # returns when the main process has ended
    _app_gone.set()  # nobody can answer a question now
    timer = threading.Timer(EXIT_GRACE, os._exit, args=(0,))
    timer.daemon = True
    timer.start()
    for window in list(webview.windows):
        window.destroy()


def _guard(window) -> None:  # a webview.Window
    def ask_page() -> None:
        window.evaluate_js(f"window.dispatchEvent(new Event({CLOSE_EVENT!r}))")

    def closing() -> bool | None:
        if _app_gone.is_set() or not has_unsaved_mark(window.title):
            return None
        # This runs on the GUI thread; evaluate_js waits for it, so use another thread.
        threading.Thread(target=ask_page, daemon=True).start()
        return False  # cancel this close

    window.events.closing += closing
