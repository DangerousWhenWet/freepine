"""Pinned Python packages for the package builds (issue #193).

packaging/requirements/<platform>.txt pins every package that a package build installs:
the build tools (pip, setuptools), OpenLabel's dependencies and the [build] extra, with
their dependencies. Each pin has the hash of its file. CI and the release install from
it, so the tag decides the versions. pip resolves for the platform and Python version it
runs on, so each platform has its own file, made on that platform.

Usage, in a virtual environment with the Python of the builds:

  python packaging/lock.py update   # resolve again: newest versions in pyproject's ranges
  python packaging/lock.py install  # install the pins, then OpenLabel without dependencies
  python packaging/lock.py check    # the installed packages are exactly the pins

Stdlib only: `install` runs before anything else is installed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = "open-label"
EXTRAS = "build"
TOOLS = ("pip", "setuptools")  # installed first: setuptools builds the sdists
PLATFORMS = {"linux": "linux", "win32": "windows"}
PIN = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>\S+)")


def platform_name(platform: str = sys.platform) -> str:
    if platform not in PLATFORMS:
        raise SystemExit(f"no pinned packages for {platform}")
    return PLATFORMS[platform]


def lock_file(platform: str = sys.platform) -> Path:
    return HERE / "requirements" / f"{platform_name(platform)}.txt"


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def python_version() -> str:
    return f"{sys.version_info[0]}.{sys.version_info[1]}"


def build_requires(pyproject: Path = ROOT / "pyproject.toml") -> list[str]:
    with pyproject.open("rb") as file:
        return tomllib.load(file)["build-system"]["requires"]


def pins_from_report(report: dict) -> dict[str, tuple[str, str, str]]:
    """{canonical name: (name, version, sha256)} of a `pip install --report`.

    OpenLabel itself (a local folder, no archive) is left out.
    """
    pins = {}
    for item in report["install"]:
        archive = item.get("download_info", {}).get("archive_info")
        if archive is None:
            continue
        hashes = archive.get("hashes") or {}
        sha256 = hashes.get("sha256")
        if sha256 is None and archive.get("hash", "").startswith("sha256="):
            sha256 = archive["hash"].removeprefix("sha256=")
        if sha256 is None:
            raise SystemExit(f"pip reported no sha256 for {item['metadata']['name']}")
        name, version = item["metadata"]["name"], item["metadata"]["version"]
        pins[canonical(name)] = (name, version, sha256)
    return pins


def render(pins: dict[str, tuple[str, str, str]], platform: str) -> str:
    lines = [
        f"# Pinned packages for the {platform_name(platform)} package build, Python "
        f"{python_version()}.",
        "# Made by: python packaging/lock.py update. Do not edit by hand.",
        "# Install with: python packaging/lock.py install",
    ]
    for key in sorted(pins):
        name, version, sha256 = pins[key]
        lines.append(f"{name}=={version} \\")
        lines.append(f"    --hash=sha256:{sha256}")
    return "\n".join(lines) + "\n"


def read_pins(path: Path) -> dict[str, tuple[str, str]]:
    """{canonical name: (name, version)} of a lock file."""
    pins = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := PIN.match(line):
            pins[canonical(match["name"])] = (match["name"], match["version"])
    return pins


def lock_python(path: Path) -> str | None:
    first = path.read_text(encoding="utf-8").splitlines()[:1]
    match = re.search(r"Python (\d+\.\d+)", first[0]) if first else None
    return match[1] if match else None


def tool_lines(path: Path) -> str:
    """The pins of TOOLS, with their hashes, from a lock file."""
    keep, out = False, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := PIN.match(line):
            keep = canonical(match["name"]) in TOOLS
        elif not line.startswith("    "):
            keep = False
        if keep:
            out.append(line)
    return "\n".join(out) + "\n"


def pip(*args: str, **kwargs) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "pip", "--disable-pip-version-check", *args]
    return subprocess.run(command, check=True, **kwargs)


def resolve(*requirements: str, constraints: Path | None = None) -> dict:
    """pip's install report for the requirements, without installing anything."""
    with tempfile.TemporaryDirectory() as folder:
        # A file, not standard output: the Windows console cannot encode every
        # character of the package descriptions in the report.
        report = Path(folder) / "report.json"
        args = ["install", "--dry-run", "--ignore-installed", "--quiet", "--report", str(report)]
        if constraints:
            args += ["--constraint", str(constraints)]
        pip(*args, *requirements, cwd=ROOT)
        return json.loads(report.read_text(encoding="utf-8"))


def update(platform: str = sys.platform) -> Path:
    tools = pins_from_report(resolve(*TOOLS, *build_requires()))
    with tempfile.TemporaryDirectory() as folder:
        constraints = Path(folder) / "tools.txt"
        constraints.write_text("".join(f"{n}=={v}\n" for n, v, _ in tools.values()))
        pins = pins_from_report(resolve(f".[{EXTRAS}]", constraints=constraints))
    pins.update(tools)
    path = lock_file(platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(pins, platform), encoding="utf-8", newline="\n")
    print(f"{path.relative_to(ROOT)}: {len(pins)} packages")
    return path


def install(path: Path) -> None:
    check_python(path)
    with tempfile.TemporaryDirectory() as folder:
        tools = Path(folder) / "tools.txt"
        tools.write_text(tool_lines(path), encoding="utf-8")
        pip("install", "--require-hashes", "--no-deps", "-r", str(tools))
    # --no-build-isolation: sdists are built with the pinned setuptools, not a newer one.
    flags = ["--no-deps", "--no-build-isolation"]
    pip("install", "--require-hashes", *flags, "-r", str(path))
    pip("install", *flags, "-e", str(ROOT))


def check_python(path: Path) -> None:
    if (wanted := lock_python(path)) and wanted != python_version():
        raise SystemExit(f"{path.name} is for Python {wanted}, not {python_version()}")


def problems(path: Path, extra_ok: bool = False) -> list[str]:
    pins = read_pins(path)
    found = []
    installed = {canonical(d.metadata["Name"]): d.version for d in metadata.distributions()}
    for key, (name, version) in sorted(pins.items()):
        if key not in installed:
            found.append(f"{name} {version} is not installed")
        elif installed[key] != version:
            found.append(f"{name} is {installed[key]}, not {version}")
    if not extra_ok:
        for key in sorted(set(installed) - set(pins) - {PROJECT}):
            found.append(f"{key} {installed[key]} is installed but not pinned")
    return found


def check(path: Path, extra_ok: bool = False) -> int:
    check_python(path)
    found = problems(path, extra_ok)
    consistent = subprocess.run([sys.executable, "-m", "pip", "check"]).returncode == 0
    for problem in found:
        print(f"FAIL {problem}")
    if found or not consistent:
        print(f"The installed packages do not match {path.relative_to(ROOT)}.")
        print("Install with: python packaging/lock.py install")
        return 1
    print(f"ok   {len(read_pins(path))} packages match {path.relative_to(ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["update", "install", "check"])
    parser.add_argument(
        "--extra-ok", action="store_true", help="check: allow packages that are not pinned"
    )
    parser.add_argument("--print", action="store_true", help="update: print the file too")
    args = parser.parse_args(argv)
    if args.command == "update":
        path = update()
        if args.print:
            print(path.read_text(encoding="utf-8"), end="")
        return 0
    path = lock_file()
    if not path.exists():
        raise SystemExit(f"{path.relative_to(ROOT)} is missing: run update on this platform")
    if args.command == "install":
        install(path)
        return 0
    return check(path, args.extra_ok)


if __name__ == "__main__":
    sys.exit(main())
