"""Issue #153: `open-label --self-test` checks an installation without a window."""

import io
import os
import subprocess
import sys

import pytest

from open_label import selftest
from open_label.__main__ import main


def test_self_test_passes_and_keeps_its_output(tmp_path):
    """The whole self-test in its own process, as CI runs it on a package. The web engine
    check starts Qt, which must not stay in the test process."""
    if sys.platform == "win32":
        pytest.importorskip("webview.platforms.winforms")
    else:
        pytest.importorskip("PySide6.QtWebEngineWidgets")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    result = subprocess.run(
        [sys.executable, "-m", "open_label", "--self-test", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr[-2000:]
    lines = result.stdout.splitlines()
    assert lines[-1] == "Self-test passed."
    assert [line.split(":")[0] for line in lines[:-1]] == [
        "ok   imports",
        "ok   data files",
        "ok   fonts",
        "ok   render",
        "ok   update check",
        "ok   web engine",
    ]
    assert (tmp_path / "out" / "self-test.pdf").read_bytes().startswith(b"%PDF")
    assert (tmp_path / "out" / "self-test.png").read_bytes().startswith(b"\x89PNG")


def test_a_failed_check_is_reported_and_the_others_still_run(monkeypatch):
    monkeypatch.setattr(selftest, "MODULES", ["skia", "no_such_module_7f3a"])
    monkeypatch.setattr(selftest, "_web_engine", lambda: "not run in the test process")
    out = io.StringIO()
    assert selftest.run(out) == 1
    text = out.getvalue()
    assert "FAIL imports: ModuleNotFoundError" in text
    assert "ok   render:" in text
    assert text.splitlines()[-1] == "Self-test failed: 1 check."


def test_without_a_console_the_report_goes_to_a_file(monkeypatch, tmp_path):
    """The packaged Windows program has no console: sys.stdout is None."""

    def fake_run(out, out_dir):
        out.write("Self-test passed.\n")
        return 0

    monkeypatch.setattr(selftest, "run", fake_run)
    monkeypatch.setattr(sys, "stdout", None)
    assert main(["--self-test"]) == 0
    assert main(["--self-test", str(tmp_path / "out")]) == 0
    report = tmp_path / "out" / "self-test.txt"
    assert report.read_text(encoding="utf-8") == "Self-test passed.\n"


def test_the_web_engine_check_for_each_system(monkeypatch):
    """Issue #180: Linux checks Qt WebEngine, Windows checks WebView2."""
    monkeypatch.setattr(selftest, "_qt_web_engine", lambda: "qt")
    monkeypatch.setattr(selftest, "_webview2", lambda: "webview2")
    for platform, expected in (("linux", "qt"), ("win32", "webview2")):
        monkeypatch.setattr(sys, "platform", platform)
        assert selftest._web_engine() == expected
    monkeypatch.setattr(sys, "platform", "darwin")
    assert selftest._web_engine() == "skipped: no check on darwin"


def test_the_command_line_option_runs_it(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(selftest, "run", lambda out, out_dir: calls.append(out_dir) or 0)
    assert main(["--self-test"]) == 0
    assert main(["--self-test", str(tmp_path)]) == 0
    assert calls == [None, tmp_path]
