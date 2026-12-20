"""Issue #54: the desktop window does not close while the title shows unsaved changes."""

import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from freepine.window_guard import EXIT_GRACE, has_unsaved_mark

CHECK = Path(__file__).parent / "window_guard_check.py"


def test_unsaved_mark():
    assert has_unsaved_mark("label.fpine • - Freepine")
    assert not has_unsaved_mark("label.fpine - Freepine")


def test_real_window_close_is_cancelled_then_allowed():
    pytest.importorskip("PySide6.QtWebEngineWidgets")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
    result = subprocess.run(
        [sys.executable, str(CHECK)],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    outcome = json.loads(lines[-1])
    assert outcome["asked"] == 1  # the first close was cancelled and the page was asked
    assert outcome["closed"] is True  # the second close went through


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie is gone for our purpose. The process can exit at any moment, so a missing
    # stat file means it is gone (#309). The state follows the name in parentheses, which
    # can contain spaces.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="uses /proc")
def test_window_process_ends_with_the_app():
    pytest.importorskip("PySide6.QtWebEngineWidgets")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
    script = Path(__file__).parent / "window_exit_check.py"
    process = subprocess.Popen(
        [sys.executable, str(script)], stdout=subprocess.PIPE, text=True, env=env
    )
    # Only the first line: an orphaned window keeps the pipe open.
    line = process.stdout.readline().strip()
    process.wait(timeout=30)
    assert line.isdigit(), "the window did not start"
    child = int(line)
    helpers = [
        int(p.name)
        for p in Path("/proc").iterdir()
        if p.name.isdigit() and _parent(int(p.name)) == child
    ]
    start = time.monotonic()
    while (_alive(child) or any(map(_alive, helpers))) and time.monotonic() - start < 10:
        time.sleep(0.1)
    left = [pid for pid in [child, *helpers] if _alive(pid)]
    for pid in left:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 9)  # do not leave them running after a failure
    assert not left
    # the window closed normally, before the hard-exit fallback
    assert time.monotonic() - start < EXIT_GRACE


def _parent(pid: int) -> int | None:
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
    except (OSError, IndexError, ValueError):
        return None
