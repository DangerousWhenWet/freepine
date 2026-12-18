"""Run a real pywebview (Qt) window with the close guard; print what happened as JSON.

Not a test module: tests/browser/test_window_guard.py runs it in a subprocess.
"""

import json
import os
import sys
import time

os.environ.setdefault("QT_API", "pyside6")

import webview

from open_label.window_guard import guard_window

PAGE = """<html><head><title>label.olabel • - OpenLabel</title></head><body>
<script>window.asked = 0; window.addEventListener('openlabel-close', () => window.asked++);</script>
</body></html>"""

result: dict = {}


def scenario(window) -> None:
    guard_window()
    time.sleep(1.0)
    window.destroy()  # unsaved: the guard cancels this close
    time.sleep(1.0)
    result["asked"] = window.evaluate_js("window.asked")
    window.set_title("label.olabel - OpenLabel")  # what the app does after Save / Don't save
    window.destroy()


window = webview.create_window("label.olabel • - OpenLabel", html=PAGE)
start = time.monotonic()
webview.start(scenario, window, gui="qt")
result["closed"] = True
result["seconds"] = round(time.monotonic() - start, 1)
print(json.dumps(result))
sys.stdout.flush()
