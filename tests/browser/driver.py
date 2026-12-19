"""Run JavaScript steps in a page with Qt WebEngine and print the results as JSON.

Usage: python driver.py URL STEPS_JSON [WIDTH]

STEPS_JSON is a list of JavaScript function bodies. Each runs as an async function with
`canvas` (the label canvas component) in scope. Its return value, or its error, is
recorded. Not a test module: tests/browser/test_*.py run it in a subprocess.

Results come back as console messages. The runJavaScript result callback is not used:
in PySide6 it sometimes never arrives.
"""

import json
import sys

from PySide6.QtCore import QSize, QTimer, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

MARK = "__open_label_step__"
STEP_TIMEOUT_MS = 20000

url, steps = sys.argv[1], json.loads(sys.argv[2])
results: list = []
index = 0
started = False
watchdog: QTimer | None = None


def finish(extra: list | None = None) -> None:
    print(json.dumps(results + (extra or [])), flush=True)
    app.quit()


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source) -> None:
        if message.startswith(MARK):
            results.append(json.loads(message[len(MARK) :]))
            QTimer.singleShot(0, run_next)
        else:
            print(f"console: {message[:500]}", file=sys.stderr, flush=True)


def run_next() -> None:
    global index, watchdog
    if watchdog is not None:
        watchdog.stop()
    if index == len(steps):
        finish()
        return
    body = steps[index]
    index += 1
    view.page().runJavaScript(
        "(async () => {"
        " const canvas = getElement(document.querySelector('.konvajs-content').parentElement);"
        " " + body + " })().then("
        f" r => console.log('{MARK}' + JSON.stringify({{ok: r === undefined ? null : r}})),"
        f" e => console.log('{MARK}' + JSON.stringify({{error: String(e)}})));"
    )
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: finish([{"error": f"timeout in step {index}"}]))
    watchdog.start(STEP_TIMEOUT_MS)


def loaded(ok: bool) -> None:
    global started
    if started:  # loadFinished can fire more than once
        return
    started = True
    if not ok:
        finish([{"error": "page did not load"}])
        return
    QTimer.singleShot(1500, run_next)  # let NiceGUI connect and the canvas mount


app = QApplication(sys.argv)
view = QWebEngineView()
view.setPage(Page(view))
view.resize(QSize(int(sys.argv[3]) if len(sys.argv) > 3 else 1280, 800))
view.show()
view.loadFinished.connect(loaded)
view.page().setUrl(QUrl(url))
app.exec()
