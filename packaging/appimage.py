"""Make the Linux AppImage from the PyInstaller folder (ADR-0030).

Usage: python packaging/build.py && python packaging/appimage.py
The result is dist/Freepine-<version>-x86_64.AppImage. The tools are downloaded once to
build/tools and checked against their SHA-256.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from icon import SIZES, render_png

from freepine import __version__

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOLS = {
    "appimagetool": (
        "https://github.com/AppImage/appimagetool/releases/download/1.9.1/"
        "appimagetool-x86_64.AppImage",
        "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
    ),
    "runtime": (
        "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64",
        "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
    ),
}
APPRUN = """#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/freepine/freepine" "$@"
"""


def tool(name: str) -> Path:
    url, sha256 = TOOLS[name]
    path = ROOT / "build" / "tools" / name
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise SystemExit(f"{name}: the download does not match its SHA-256")
        path.write_bytes(data)
    path.chmod(0o755)
    return path


def main() -> int:
    folder = ROOT / "dist" / "freepine"
    if not folder.is_dir():
        raise SystemExit("dist/freepine is missing: run packaging/build.py first")
    appdir = ROOT / "build" / "AppDir"
    shutil.rmtree(appdir, ignore_errors=True)
    shutil.copytree(folder, appdir / "usr" / "lib" / "freepine", symlinks=True)
    icon = ROOT / "src" / "freepine" / "assets" / "freepine.png"
    for size in SIZES:
        icons = appdir / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        icons.mkdir(parents=True)
        (icons / "freepine.png").write_bytes(render_png(size))
    shutil.copy(icon, appdir / "freepine.png")
    shutil.copy(HERE / "freepine.desktop", appdir / "freepine.desktop")
    applications = appdir / "usr" / "share" / "applications"
    applications.mkdir(parents=True)
    shutil.copy(HERE / "freepine.desktop", applications / "freepine.desktop")
    (appdir / "AppRun").write_text(APPRUN)
    (appdir / "AppRun").chmod(0o755)

    output = ROOT / "dist" / f"Freepine-{__version__}-x86_64.AppImage"
    environment = {**os.environ, "ARCH": "x86_64", "APPIMAGE_EXTRACT_AND_RUN": "1"}
    subprocess.run(
        [
            str(tool("appimagetool")), "--no-appstream",
            "--runtime-file", str(tool("runtime")), str(appdir), str(output),
        ],
        check=True,
        env=environment,
    )  # fmt: skip
    print(f"{output.relative_to(ROOT)}: {output.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
