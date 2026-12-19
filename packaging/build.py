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
    return self_test(program, ROOT / "build" / "self-test")


def self_test(program: Path, out_dir: Path) -> int:
    """Run `program --self-test out_dir` and print its report. Returns the exit status."""
    report = out_dir / "self-test.txt"  # only a program without a console writes it
    report.unlink(missing_ok=True)
    try:
        # On Windows a crash can open a message box, which nobody closes in CI.
        result = subprocess.run([str(program), "--self-test", str(out_dir)], timeout=300)
    except subprocess.TimeoutExpired:
        print("The self-test did not end in 5 minutes.", file=sys.stderr)
        return 1
    finally:
        if report.exists():
            text = report.read_text(encoding="utf-8")
            print(text.encode("ascii", "backslashreplace").decode(), flush=True)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
