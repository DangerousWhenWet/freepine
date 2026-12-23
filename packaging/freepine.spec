# PyInstaller spec for Freepine (ADR-0030). Build with: python packaging/build.py
# A folder build (onedir): dist/freepine/ on Linux, dist/Freepine/ on Windows.
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

WINDOWS = sys.platform == "win32"
NAME = "Freepine" if WINDOWS else "freepine"

datas, binaries, hiddenimports = [], [], []
# Packages with data files, native parts or modules that are imported by name.
for package in ("freepine", "nicegui", "zint", "uharfbuzz", "webview", "psycopg"):
    package_datas, package_binaries, package_imports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_imports
# pywebview's PyInstaller hook is a build-time file. It imports PyInstaller, whose modules
# are GPL and must not be in the package (issue #182).
hiddenimports = [name for name in hiddenimports if "__pyinstaller" not in name]
hiddenimports += collect_submodules("uvicorn")
hiddenimports += ["keyring.backends", "pymysql"]
# Packages that read their own metadata (version, entry points) at run time.
for package in ("nicegui", "keyring", "fastapi", "starlette", "uvicorn", "pywebview"):
    datas += copy_metadata(package)
if WINDOWS:
    hiddenimports += ["webview.platforms.edgechromium", "clr", "pyodbc"]
else:
    hiddenimports += [
        "webview.platforms.qt",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebChannel",
        "PySide6.QtNetwork",
    ]

# PyInstaller, docutils (NiceGUI's unused ui.restructured_text) and readline (GNU
# readline, through Python's optional readline module) are GPL: keep them out (#182).
excludes = ["tkinter", "pytest", "PyQt5", "PyQt6", "PyInstaller", "docutils", "readline"]
if not WINDOWS:
    # Only the Qt modules of pywebview's Qt backend (through qtpy). The others bring
    # QML, 3D, charts and more: hundreds of MB that Freepine does not use. Qt WebEngine
    # still gets the Qt libraries it links to.
    import pkgutil

    import PySide6

    QT_MODULES = {
        "QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtOpenGL", "QtOpenGLWidgets",
        "QtPrintSupport", "QtWebChannel", "QtWebEngineCore", "QtWebEngineWidgets",
        "QtDataVisualization",
    }  # fmt: skip
    excludes += [
        f"PySide6.{m.name}"
        for m in pkgutil.iter_modules(PySide6.__path__)
        if m.name.startswith("Qt") and m.name not in QT_MODULES
    ]

# LGPL packages: their Python modules are plain files in the folder, not in the archive,
# so that a user can replace them (#182). Their native libraries are files anyway.
LGPL_PACKAGES = ["psycopg", "psycopg_binary", "PySide6", "shiboken6"]
analysis = Analysis(
    ["launcher.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=excludes,
    module_collection_mode={name: "py" for name in LGPL_PACKAGES},
)


def _unused_translation(dest: str) -> bool:
    """Qt translations, and Chromium's locales except en-US: the UI is in English."""
    path = dest.replace("\\", "/")
    if "PySide6/Qt/translations/" not in path:
        return False
    return not path.endswith("qtwebengine_locales/en-US.pak")


analysis.datas = [entry for entry in analysis.datas if not _unused_translation(entry[0])]
icon = None
if WINDOWS:  # the program's icon, also shown for .fpine files
    sys.path.insert(0, SPECPATH)
    from icon import make_ico

    icon = str(make_ico(Path(SPECPATH).parent / "build" / "freepine.ico"))

pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=not WINDOWS,  # Windows: no console window; --self-test writes to a file
    icon=icon,
    upx=False,
)
programs = [exe]
if WINDOWS:
    # The same program with a console, for the commands (render, validate, dump): a program
    # without a console cannot show their results.
    programs.append(
        EXE(
            pyz,
            analysis.scripts,
            [],
            exclude_binaries=True,
            name="freepine-cli",
            console=True,
            icon=icon,
            upx=False,
        )
    )
COLLECT(*programs, analysis.binaries, analysis.datas, name=NAME, upx=False)

# Licences: Freepine's own, and the notices of every bundled component (#182).
sys.path.insert(0, SPECPATH)
import notices  # noqa: E402

from freepine import __version__  # noqa: E402
from freepine.revision import checkout_commit  # noqa: E402

folder = Path(DISTPATH) / NAME
commit = checkout_commit(Path(SPECPATH).parent)
if commit:
    (folder / "commit.txt").write_text(commit + "\n", encoding="ascii")
shutil.copyfile(Path(SPECPATH).parent / "LICENSE", folder / "LICENSE.txt")
entries = [(name, src, kind) for name, src, kind in analysis.pure]
entries += list(analysis.binaries) + list(analysis.datas) + list(analysis.scripts)
notices.write(entries, folder / notices.TITLE, __version__, bootloader=Path(exe.name).name)
