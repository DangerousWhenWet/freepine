import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
DRIVER = Path(__file__).parent / "driver.py"
TOKEN = "browser-tests"
# No printers, as in CI: the machine's own CUPS queues would change barcode sizes on the
# canvas, which follow the editor's printer (#275).
NO_CUPS_SERVER = "127.0.0.1:1"


# Ports for the app servers. Each pytest-xdist worker has its own range, below the
# ranges that Linux (32768-60999) and Windows (49152-65535) give to new connections. A port
# from bind(0) is free only until it is released: another worker could then start its
# server on it, and this test would talk to that server.
PORTS_PER_WORKER = 400
_worker = os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw")
_ports = itertools.count(20000 + PORTS_PER_WORKER * (int(_worker) if _worker.isdigit() else 0))


def _free_port() -> int:
    for _ in range(PORTS_PER_WORKER):
        port = next(_ports)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue  # used by another program
        return port
    raise RuntimeError("no free port for the app server")


def _clean_env() -> dict[str, str]:
    """NiceGUI does not start a server when it sees that pytest runs."""
    return {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}


@pytest.fixture
def serve():
    """Start the app in browser mode for a document; return its URL."""
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except ImportError:
        pytest.skip("Qt WebEngine is not available")
    servers: list[subprocess.Popen] = []

    def start(document: Path) -> str:
        for _ in range(3):  # a server that exits at once could not use its port
            if url := attempt(document):
                return url
        pytest.fail("the app did not start")

    def attempt(document: Path) -> str | None:
        port = _free_port()
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "open_label",
                "--browser",
                "--no-show",
                "--port",
                str(port),
                str(document),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**_clean_env(), "OPEN_LABEL_UI_TOKEN": TOKEN, "CUPS_SERVER": NO_CUPS_SERVER},
        )
        servers.append(server)
        url = f"http://127.0.0.1:{port}/?token={TOKEN}"  # the window's address (#229)
        for _ in range(100):
            if server.poll() is not None:
                return None
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            except urllib.error.HTTPError:
                pass  # 403 without the cookie: the server answers
            except OSError:
                time.sleep(0.1)
                continue
            time.sleep(0.2)
            return url if server.poll() is None else None  # the answer came from this server
        pytest.fail("the app did not start")

    yield start
    for server in servers:
        server.terminate()
        server.wait(timeout=10)


@pytest.fixture
def example(tmp_path) -> Path:
    """A copy of the example document and its CSV."""
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(ROOT / "examples" / name, tmp_path / name)
    return tmp_path / "part-label.olabel"


@pytest.fixture
def run_steps():
    def run(url: str, steps: list[str | dict], *, width: int = 1280) -> list:
        env = {**_clean_env(), "QT_QPA_PLATFORM": "offscreen"}
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
        result = subprocess.run(
            [sys.executable, str(DRIVER), url, json.dumps(steps), str(width)],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
        lines = [line for line in result.stdout.splitlines() if line.startswith("[")]
        assert lines, f"driver failed: {result.stderr[-1500:]}"
        results = json.loads(lines[-1])
        errors = [r for r in results if "error" in r]
        assert not errors, f"{errors}\n{result.stderr[-3000:]}"
        return [r["ok"] for r in results]

    return run


# Workers for the Qt browser tests. Concurrent WebEngine processes can delay pointer
# events and timers on a busy runner (#255): with one group, the browser tests took
# most of the CI pytest time. The CI VM has 6 vCPUs now; two groups are safe (#277).
BROWSER_GROUPS = 2


def pytest_collection_modifyitems(items):
    """Deal the browser tests to BROWSER_GROUPS xdist groups in turn. Neighbouring tests
    in a file are often alike in cost, so taking turns keeps the groups even. The order
    of collection is the same on every worker."""
    here = Path(__file__).parent
    browser = [item for item in items if here in Path(item.fspath).parents]
    for number, item in enumerate(browser):
        item.add_marker(pytest.mark.xdist_group(f"browser-{number % BROWSER_GROUPS}"))
