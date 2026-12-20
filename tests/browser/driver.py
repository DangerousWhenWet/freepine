"""Run JavaScript steps in a page with Qt WebEngine and print the results as JSON.

Usage: python driver.py URL STEPS_JSON [WIDTH]

STEPS_JSON is a list of JavaScript function bodies. Each runs as an async function with
`canvas` (the label canvas component) in scope. Its return value, or its error, is
recorded. A step {"width": N} instead resizes the window and loads the page again, with
no result: one driver can test several widths (#277). Not a test module:
tests/browser/test_*.py run it in a subprocess.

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
READY = "__open_label_ready__"
READY_TIMEOUT_MS = 30000
READY_ATTEMPTS = 2
STEP_TIMEOUT_MS = 20000
LOAD_ATTEMPTS = 4
HEIGHT = 800

url, steps = sys.argv[1], json.loads(sys.argv[2])
results: list = []
index = 0
started = False
ready_failures: list[str] = []
failed_loads: list[str] = []
watchdog: QTimer | None = None


def finish(extra: list | None = None) -> None:
    print(json.dumps(results + (extra or [])), flush=True)
    app.quit()


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source) -> None:
        if message.startswith(MARK):
            results.append(json.loads(message[len(MARK) :]))
            QTimer.singleShot(0, run_next)
        elif message.startswith(READY):
            error = message[len(READY) :]
            if not error:
                QTimer.singleShot(0, run_next)
                return
            ready_failures.append(error)
            if len(ready_failures) >= READY_ATTEMPTS:
                finish([{"error": "; ".join(ready_failures)}])
            else:  # load the page again, and wait again
                global started
                started = False
                view.reload()
        else:
            print(f"console: {message[:500]}", file=sys.stderr, flush=True)


def run_next() -> None:
    global index, watchdog, started
    if watchdog is not None:
        watchdog.stop()
    if index == len(steps):
        finish()
        return
    body = steps[index]
    index += 1
    if isinstance(body, dict):  # a new window width, and a new page: loaded() goes on
        view.resize(QSize(int(body["width"]), HEIGHT))
        started = False
        view.reload()
        return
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
    if not ok:
        # On a busy machine the first load can fail or be cut off. Load again.
        if len(failed_loads) >= LOAD_ATTEMPTS:
            finish([{"error": f"page did not load: {'; '.join(failed_loads)}"}])
        else:
            QTimer.singleShot(1000, view.reload)
        return
    started = True
    # Start when NiceGUI is connected and the canvas is mounted. A fixed wait is too
    # short on a busy machine: a step's events are lost before the socket connects.
    view.page().runJavaScript(
        "(async () => { const start = Date.now();"
        " while (!(window.socket && window.socket.connected"
        " && document.querySelector('.konvajs-content'))) {"
        f"  if (Date.now() - start > {READY_TIMEOUT_MS}) throw new Error('page not ready:"
        " socket ' + !!(window.socket && window.socket.connected)"
        " + ', canvas ' + !!document.querySelector('.konvajs-content'));"
        "  await new Promise(r => setTimeout(r, 100)); }"
        " await new Promise(r => setTimeout(r, 300)); })().then("
        f" () => console.log('{READY}'), e => console.log('{READY}' + String(e)));"
    )


app = QApplication(sys.argv)
view = QWebEngineView()
view.setPage(Page(view))
view.resize(QSize(int(sys.argv[3]) if len(sys.argv) > 3 else 1280, HEIGHT))
view.show()
view.loadFinished.connect(loaded)
view.page().loadingChanged.connect(
    lambda info: (
        failed_loads.append(f"{info.errorDomain().name} {info.errorCode()} {info.errorString()}")
        if info.status() == info.LoadStatus.LoadFailedStatus
        else None
    )
)
view.page().setUrl(QUrl(url))
app.exec()
