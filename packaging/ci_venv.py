"""A virtual environment that the Windows CI job reuses between runs (#273).

The Windows runner runs jobs on the VM itself, one at a time, each in a new folder. A new
venv for each run took about 90 s. This script keeps one venv per set of pinned packages
in the runner user's local app data, and reuses it while the pins stay the same.

Usage: python packaging/ci_venv.py

It prints the venv's folder. In a workflow it also writes OPEN_LABEL_VENV=<folder> to
$GITHUB_ENV, so later steps can run %OPEN_LABEL_VENV%\\Scripts\\python.

The package itself is installed again (editable, without dependencies) on each run: the
job folder changes. Release builds do not use this: they make a new venv.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import lock  # noqa: E402

READY = "ready.txt"  # written last: a venv without it is incomplete and is made again
KEEP = 3  # venvs kept, newest first: branches with other pins can alternate


def home() -> Path:
    base = os.environ.get("OPEN_LABEL_CI_VENVS")
    if base:
        return Path(base)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "open-label-ci"


def key() -> str:
    """Changes when anything that decides the venv's contents changes."""
    digest = hashlib.sha256()
    digest.update(f"{sys.version}\n{sys.executable}\n".encode())
    for path in (lock.lock_file(), ROOT / "pyproject.toml", HERE / "lock.py", Path(__file__)):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args: str | Path) -> None:
    print("+", " ".join(str(a) for a in args), flush=True)
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def make(venv: Path) -> None:
    (venv / READY).unlink(missing_ok=True)
    run(sys.executable, "-m", "venv", "--clear", venv)
    run(python(venv), HERE / "lock.py", "install")
    run(python(venv), "-m", "pip", "install", "-e", ".[dev]")
    (venv / READY).write_text(key() + "\n", encoding="utf-8")


def tidy(current: Path) -> None:
    """Remove all but the newest venvs."""
    others = [p for p in current.parent.glob("venv-*") if p != current and p.is_dir()]
    others.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for old in others[KEEP - 1 :]:
        print(f"Removing {old}", flush=True)
        shutil.rmtree(old, ignore_errors=True)


def main() -> int:
    venv = home() / f"venv-{key()}"
    if (venv / READY).exists():
        print(f"Reusing {venv}", flush=True)
    else:
        print(f"Making {venv}", flush=True)
        make(venv)
    os.utime(venv)  # newest first in tidy()
    # This run's checkout: an editable install points at the job folder.
    run(python(venv), "-m", "pip", "install", "--no-deps", "--no-build-isolation", "-e", ".")
    run(python(venv), HERE / "lock.py", "check", "--extra-ok")
    tidy(venv)
    if env := os.environ.get("GITHUB_ENV"):
        with open(env, "a", encoding="utf-8") as stream:
            stream.write(f"OPEN_LABEL_VENV={venv}\n")
    print(venv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
