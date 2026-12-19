"""Tests for packaging/notices.py: the third-party notices of the packages (#182)."""

import json
import sys
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import notices  # noqa: E402


def collector() -> notices.Collector:
    return notices.Collector(ROOT, debian=False)


def module_file(module) -> str:
    return str(Path(module.__file__).resolve())


@pytest.mark.parametrize(
    ("licence", "expected"),
    [
        ("GPL-2.0-only", True),
        ("GPL-3.0-or-later", True),
        ("GNU General Public License v2 (GPLv2)", True),
        ("LGPL-3.0-only", False),
        ("GNU Lesser General Public License v3 (LGPLv3)", False),
        ("LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", False),
        ("Apache-2.0 OR GPL-2.0-or-later", False),
        ("MIT", False),
        ("MPL-2.0", False),
        ("", False),
    ],
)
def test_gpl_only(licence, expected):
    assert notices.gpl_only(licence) is expected


def test_own_files_have_no_component():
    c = collector()
    c.add("open_label/__init__.py", str(ROOT / "src/open_label/__init__.py"), "PYMODULE")
    c.add("launcher.py", str(ROOT / "packaging/launcher.py"), "PYSOURCE")
    c.add("qt.conf", str(ROOT / "build/pyinstaller/open-label/qt.conf"), "DATA")
    assert c.components == {}
    assert c.unknown == []


def test_parts_of_openlabel_from_others():
    c = collector()
    konva = ROOT / "src/open_label/canvas/vendor/konva"
    for file in sorted(konva.iterdir())[:2]:
        c.add(f"open_label/canvas/vendor/konva/{file.name}", str(file), "DATA")
    font = next((ROOT / "src/open_label/fonts/noto-sans").glob("*.ttf"))
    c.add(f"open_label/fonts/noto-sans/{font.name}", str(font), "DATA")
    names = {component.name for component in c.components.values()}
    assert names == {"Konva", "Noto Sans"}
    assert all(component.texts for component in c.components.values())
    assert c.check() == []


def test_a_python_distribution():
    import packaging.version

    c = collector()
    c.add("packaging.version", module_file(packaging.version), "PYMODULE")
    (component,) = c.components.values()
    assert component.name == "packaging"
    assert component.version == metadata.version("packaging")
    assert component.licence
    assert component.texts  # its LICENSE files
    assert component.files == {"packaging.version"}


def test_the_standard_library_is_python():
    c = collector()
    c.add("json", module_file(json), "PYMODULE")
    (component,) = c.components.values()
    assert component.name == "Python"
    assert component.licence == "PSF-2.0"


def test_lgpl_distribution_says_where_the_source_is():
    psycopg = pytest.importorskip("psycopg")
    c = collector()
    c.add("psycopg", module_file(psycopg), "PYMODULE")
    (component,) = c.components.values()
    assert "LGPL" in component.licence
    assert component.source.startswith("https://pypi.org/project/psycopg/")


def test_microsoft_runtime_by_file_name(tmp_path):
    dll = tmp_path / "VCRUNTIME140.dll"
    dll.write_bytes(b"")
    c = collector()
    c.add("VCRUNTIME140.dll", str(dll), "BINARY")
    (component,) = c.components.values()
    assert component.name == "Microsoft Visual C++ runtime"
    assert component.texts


def test_an_unknown_file_stops_the_build(tmp_path):
    stray = tmp_path / "libmystery.so.1"
    stray.write_bytes(b"")
    c = collector()
    c.add("libmystery.so.1", str(stray), "BINARY")
    assert c.unknown
    with pytest.raises(notices.NoticeError, match="libmystery"):
        notices.write([("libmystery.so.1", str(stray), "BINARY")], tmp_path / "n.txt", "1.0")


def test_skipped_entries():
    c = collector()
    c.add("libQt6Core.so.6", "PySide6/Qt/lib/libQt6Core.so.6", "SYMLINK")
    c.add("x", None, "BINARY")
    c.add("y", "-", "EXTENSION")
    assert c.components == {} and c.unknown == []


def test_gpl_is_refused():
    c = collector()
    component = c.component("dist:x", lambda: notices.Component("x", "1", "GPL-3.0-only"))
    component.texts.append(("LICENSE", "text"))
    assert c.check() == ["x: GPL (GPL-3.0-only) is not allowed in the package"]


def test_a_component_without_licence_text_stops_the_build():
    c = collector()
    c.component("dist:x", lambda: notices.Component("x", "1", "MIT"))
    assert c.check() == ["x: no licence text"]


def test_pyinstaller_bootloader_is_allowed_but_not_pyinstaller():
    pyinstaller = pytest.importorskip("PyInstaller")
    from PyInstaller import loader

    c = collector()
    c.add_bootloader("open-label")
    loader_file = Path(loader.__file__).parent / "pyiboot01_bootstrap.py"
    c.add("pyiboot01_bootstrap", str(loader_file), "PYSOURCE")
    (component,) = c.components.values()
    assert component.gpl_exception
    assert component.files == {"open-label", "pyiboot01_bootstrap"}
    assert c.check() == []

    c.add("PyInstaller", module_file(pyinstaller), "PYMODULE")
    assert any("GPL" in problem for problem in c.check())


def test_debian_licences():
    text = "Files: *\nLicense: MIT\n\nFiles: debian/*\nLicense: GPL-2+\n Some text.\n"
    assert notices.debian_licences(text) == ["MIT", "GPL-2+"]


def test_every_licence_text_named_in_the_tables_exists():
    names = [t for k in notices.VENDORED + notices.EXTRA for t in k.texts]
    names += [t for k in notices.DIST_EXTRA.values() for t in k.texts]
    names += [t for texts in notices.DIST_TEXTS.values() for t in texts]
    for name in names:
        assert (notices.LICENSES / name).is_file(), name


def test_vendored_library_names():
    c = collector()
    dist = metadata.distribution("packaging")  # any distribution: only the name is used
    c.add_distribution(dist, "x.libs/libpq-2d6290c1.so.5.18", "libpq-2d6290c1.so.5.18")
    c.add_distribution(dist, "x.libs/libssl-3-x64-1a2b3c4d.dll", "libssl-3-x64-1a2b3c4d.dll")
    windows = "x.libs/libcrypto-3-x64-eca894ffde4e51e10363e5502ebbd31d.dll"
    c.add_distribution(dist, windows, Path(windows).name)
    runtime = "x.libs/msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll"
    c.add_distribution(dist, runtime, Path(runtime).name)
    names = {component.name for component in c.components.values()}
    assert names == {"PostgreSQL libpq", "OpenSSL", "Microsoft Visual C++ runtime"}
    c.add_distribution(dist, "x.libs/libother-0123abcd.so.1", "libother-0123abcd.so.1")
    assert c.unknown == ["x.libs/libother-0123abcd.so.1 (a library bundled by packaging)"]


def test_written_notices(tmp_path):
    import packaging.version

    output = notices.write(
        [
            ("packaging.version", module_file(packaging.version), "PYMODULE"),
            ("json", module_file(json), "PYMODULE"),
        ],
        tmp_path / notices.TITLE,
        "1.2.0",
    )
    text = output.read_text(encoding="utf-8")
    assert text.startswith("OpenLabel 1.2.0: third-party notices")
    assert "- packaging " in text and "- Python " in text
    assert "--- LICENSE" in text
    windows = notices.render([], "1.2.0", windows=True)
    assert "MicrosoftEdgeWebview2Setup.exe" in windows
    assert "MicrosoftEdgeWebview2Setup.exe" not in notices.render([], "1.2.0")


def test_the_spec_writes_the_notices_and_the_licence():
    spec = (ROOT / "packaging/open-label.spec").read_text(encoding="utf-8")
    assert "notices.write(" in spec
    assert '"LICENSE.txt"' in spec
    for name in ("PyInstaller", "docutils", "readline"):
        assert f'"{name}"' in spec  # excluded: GPL
