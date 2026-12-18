"""Issue #54: the desktop window does not close while the title shows unsaved changes."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from open_label.window_guard import has_unsaved_mark

CHECK = Path(__file__).parent / "window_guard_check.py"


def test_unsaved_mark():
    assert has_unsaved_mark("label.olabel • - OpenLabel")
    assert not has_unsaved_mark("label.olabel - OpenLabel")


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
