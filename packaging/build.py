"""Build the OpenLabel folder with PyInstaller, then run its self-test (ADR-0030).

Usage: python packaging/build.py
Needs: pip install -e ".[build]"
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "OpenLabel" if sys.platform == "win32" else "open-label"


def main() -> int:
    dist, work = ROOT / "dist", ROOT / "build" / "pyinstaller"
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--distpath", str(dist), "--workpath", str(work), str(HERE / "open-label.spec"),
        ],
        check=True,
    )  # fmt: skip
    program = dist / NAME / (NAME + (".exe" if sys.platform == "win32" else ""))
    result = subprocess.run([str(program), "--self-test", str(ROOT / "build" / "self-test")])
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
