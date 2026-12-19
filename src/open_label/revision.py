"""Identify builds that share a release version."""

import re
import subprocess
import sys
from pathlib import Path

from open_label import __version__


def checkout_commit(root: Path) -> str:
    """Only inspect the project checkout, never an enclosing repository."""
    if not (root / ".git").exists():
        return ""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def display_version() -> str:
    if getattr(sys, "frozen", False):
        try:
            commit = Path(sys.executable).with_name("commit.txt").read_text("ascii").strip()
        except (OSError, UnicodeError):
            commit = ""
    else:
        commit = checkout_commit(Path(__file__).resolve().parents[2])
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        return f"{__version__} ({commit[:8]})"
    return __version__
