"""Start a guarded pywebview window in a child process like NiceGUI does, then end the parent.

Not a test module: tests/browser/test_window_guard.py runs it in a subprocess. It prints
the child's PID; the test checks that the child and its web engine processes end.
"""

import multiprocessing
import os
import sys
import time

TITLE = "label.olabel • - OpenLabel"  # unsaved changes: the guard must not hold the close


def open_window(ready) -> None:
    os.environ.setdefault("QT_API", "pyside6")
    import webview

    from open_label.window_guard import guard_window

    def started() -> None:
        guard_window()
        ready.set()

    webview.create_window(TITLE, html="<html><body>window</body></html>")
    webview.start(started, gui="qt")


if __name__ == "__main__":
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    child = context.Process(target=open_window, args=(ready,), daemon=True)
    child.start()
    if not ready.wait(30):
        sys.exit("the window did not start")
    time.sleep(1)
    print(child.pid, flush=True)
    os._exit(0)  # end without cleanup, like SIGKILL: no atexit, no daemon reaping
