import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
DRIVER = Path(__file__).parent / "driver.py"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
            env=_clean_env(),
        )
        servers.append(server)
        url = f"http://127.0.0.1:{port}/"
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=1)
                return url
            except OSError:
                time.sleep(0.1)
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
    def run(url: str, steps: list[str], *, width: int = 1280) -> list:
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
        assert not errors, errors
        return [r["ok"] for r in results]

    return run


def pytest_collection_modifyitems(items):
    """The browser tests depend on timing. In parallel runs (pytest -n) the tests of one
    file share one worker, one after the other."""
    here = Path(__file__).parent
    for item in items:
        path = Path(item.fspath)
        if here in path.parents:
            item.add_marker(pytest.mark.xdist_group(f"browser-{path.stem}"))
