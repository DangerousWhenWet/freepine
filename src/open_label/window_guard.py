"""Runs in the desktop window's process: keep unsaved changes from closing with the window.

NiceGUI opens the pywebview window in a child process and does not forward the `closing`
event (#54). `guard_close` is passed as `webview.start(func=...)`, so it runs in that
process. A close is cancelled while the window title shows the unsaved-changes mark;
the page then asks the user. After Save or Don't save, the app sets a title without the
mark and closes the window again, and this time the close goes through.

Keep this module light: it is imported in the window process.
"""

from __future__ import annotations

import threading

UNSAVED_MARK = " •"  # the bullet after the document name in the title
CLOSE_EVENT = "openlabel-close"


def has_unsaved_mark(title: str) -> bool:
    return UNSAVED_MARK in title


def guard_close() -> None:
    import webview

    for window in webview.windows:
        _guard(window)


def _guard(window) -> None:  # a webview.Window
    def ask_page() -> None:
        window.evaluate_js(f"window.dispatchEvent(new Event({CLOSE_EVENT!r}))")

    def closing() -> bool | None:
        if not has_unsaved_mark(window.title):
            return None
        # This runs on the GUI thread; evaluate_js waits for it, so use another thread.
        threading.Thread(target=ask_page, daemon=True).start()
        return False  # cancel this close

    window.events.closing += closing
