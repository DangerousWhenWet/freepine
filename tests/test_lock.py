"""Tests for packaging/lock.py: the pinned build packages (#193)."""

import re
import sys
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import lock  # noqa: E402

HASH = "0" * 64


def item(name, version, archive=None, directory=False):
    info = {"dir_info": {}} if directory else {"archive_info": archive or {}}
    return {"metadata": {"name": name, "version": version}, "download_info": info}


def test_pins_from_a_pip_report():
    report = {
        "install": [
            item("Jinja2", "3.1.6", {"hashes": {"sha256": HASH}}),
            item("proxy_tools", "0.1.0", {"hash": "sha256=" + "1" * 64}),
            item("open-label", "0.0.1", directory=True),
        ]
    }
    pins = lock.pins_from_report(report)
    assert pins == {
        "jinja2": ("Jinja2", "3.1.6", HASH),
        "proxy-tools": ("proxy_tools", "0.1.0", "1" * 64),
    }


def test_a_report_without_a_hash_is_refused():
    with pytest.raises(SystemExit, match="no sha256"):
        lock.pins_from_report({"install": [item("x", "1", {"hashes": {"md5": "a"}})]})


def test_render_and_read_back(tmp_path):
    pins = {"b-pkg": ("B_pkg", "2.0", HASH), "a": ("A", "1.0", "f" * 64)}
    path = tmp_path / "linux.txt"
    path.write_text(lock.render(pins, "linux"))
    text = path.read_text()
    assert text.startswith(
        f"# Pinned packages for the linux package build, Python {lock.python_version()}."
    )
    assert text.index("A==1.0") < text.index("B_pkg==2.0")  # sorted
    assert f"    --hash=sha256:{HASH}" in text
    assert lock.read_pins(path) == {"a": ("A", "1.0"), "b-pkg": ("B_pkg", "2.0")}
    assert lock.lock_python(path) == lock.python_version()


def test_tool_lines(tmp_path):
    pins = {
        "pip": ("pip", "26.0", HASH),
        "nicegui": ("nicegui", "4.2.0", HASH),
        "setuptools": ("setuptools", "84.0", "e" * 64),
    }
    path = tmp_path / "x.txt"
    path.write_text(lock.render(pins, "linux"))
    tools = lock.tool_lines(path)
    assert "pip==26.0 \\" in tools and "setuptools==84.0 \\" in tools
    assert "nicegui" not in tools
    assert tools.count("--hash=") == 2


def test_problems(tmp_path):
    pytest_version = metadata.version("pytest")
    path = tmp_path / "x.txt"
    path.write_text(
        f"pytest=={pytest_version} \\\n    --hash=sha256:{HASH}\n"
        f"ruff==0.0.0 \\\n    --hash=sha256:{HASH}\n"
        f"not-installed-pkg==1.0 \\\n    --hash=sha256:{HASH}\n"
    )
    found = lock.problems(path, extra_ok=True)
    assert found == [
        "not-installed-pkg 1.0 is not installed",
        f"ruff is {metadata.version('ruff')}, not 0.0.0",
    ]
    # Without extra_ok, every other installed package is a problem too.
    assert any("is installed but not pinned" in p for p in lock.problems(path))


def test_a_lock_for_another_python_is_refused(tmp_path):
    path = tmp_path / "x.txt"
    path.write_text("# Pinned packages for the linux package build, Python 2.7.\n")
    with pytest.raises(SystemExit, match=r"Python 2\.7"):
        lock.check_python(path)


def test_platform_names():
    assert lock.lock_file("linux").name == "linux.txt"
    assert lock.lock_file("win32").name == "windows.txt"
    with pytest.raises(SystemExit):
        lock.platform_name("darwin")


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_the_committed_locks(platform):
    path = lock.lock_file(platform)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("Python 3.13.")
    pins = lock.read_pins(path)
    for tool in lock.TOOLS:
        assert tool in pins
    assert "pyinstaller" in pins and "nicegui" in pins
    assert lock.PROJECT not in pins
    # Each pin is followed by exactly one sha256 hash.
    pin_lines = [i for i, line in enumerate(lines) if lock.PIN.match(line)]
    for i in pin_lines:
        assert lines[i].endswith(" \\")
        assert re.fullmatch(r"    --hash=sha256:[0-9a-f]{64}", lines[i + 1])
    assert len(pin_lines) == len(pins)


def test_platform_packages_are_in_their_lock():
    linux = lock.read_pins(lock.lock_file("linux"))
    windows = lock.read_pins(lock.lock_file("win32"))
    assert "pyside6-essentials" in linux and "pyside6-essentials" not in windows
    assert "pythonnet" in windows and "pythonnet" not in linux


def test_build_requires():
    assert any(r.startswith("setuptools") for r in lock.build_requires())


def test_the_build_jobs_install_the_pins():
    for name in ("ci.yml", "release.yml"):
        text = (ROOT / ".gitea" / "workflows" / name).read_text(encoding="utf-8")
        assert 'pip install -e ".[build]"' not in text
        assert "pip install -e .[build]" not in text and "[dev,build]" not in text
        assert "lock.py install" in text
    release = (ROOT / ".gitea/workflows/release.yml").read_text(encoding="utf-8")
    assert "python -m build --no-isolation" in release
