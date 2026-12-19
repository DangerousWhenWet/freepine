"""Issue #164: OpenLabel starts on Linux without the CUPS client tools."""

import subprocess

from open_label.printing import cups, jobs

make_backend = jobs.make_backend  # the autouse printing fixture replaces it in jobs


def test_without_lpstat_printing_is_unavailable(monkeypatch):
    monkeypatch.setattr(jobs.sys, "platform", "linux")
    monkeypatch.setattr(jobs.shutil, "which", lambda name: None)
    backend = make_backend()
    assert backend.unavailable == jobs.NO_CUPS
    assert backend.printers() == [] and backend.default() is None


def test_with_the_cups_client_printing_uses_cups(monkeypatch):
    monkeypatch.setattr(jobs.sys, "platform", "linux")
    monkeypatch.setattr(jobs.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert isinstance(make_backend(), jobs.CupsBackend)


def test_lpstat_that_is_missing_or_hangs_gives_no_printers(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("lpstat")

    monkeypatch.setattr(cups.subprocess, "run", missing)
    assert cups.printers() == []
    assert cups.queues() == []

    def hangs(*args, **kwargs):
        raise subprocess.TimeoutExpired("lpstat", 10)

    monkeypatch.setattr(cups.subprocess, "run", hangs)
    assert cups.printers() == []
