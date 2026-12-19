# PyInstaller spec for OpenLabel (ADR-0030). Build with: python packaging/build.py
# A folder build (onedir): dist/open-label/ on Linux, dist/OpenLabel/ on Windows.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

WINDOWS = sys.platform == "win32"
NAME = "OpenLabel" if WINDOWS else "open-label"

datas, binaries, hiddenimports = [], [], []
# Packages with data files, native parts or modules that are imported by name.
for package in ("open_label", "nicegui", "zint", "uharfbuzz", "webview", "psycopg"):
    package_datas, package_binaries, package_imports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_imports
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

excludes = ["tkinter", "pytest", "PyQt5", "PyQt6"]
if not WINDOWS:
    # Only the Qt modules of pywebview's Qt backend (through qtpy). The others bring
    # QML, 3D, charts and more: hundreds of MB that OpenLabel does not use. Qt WebEngine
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

analysis = Analysis(
    ["launcher.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=excludes,
)


def _unused_translation(dest: str) -> bool:
    """Qt translations, and Chromium's locales except en-US: the UI is in English."""
    path = dest.replace("\\", "/")
    if "PySide6/Qt/translations/" not in path:
        return False
    return not path.endswith("qtwebengine_locales/en-US.pak")


analysis.datas = [entry for entry in analysis.datas if not _unused_translation(entry[0])]
icon = None
if WINDOWS:  # the program's icon, also shown for .olabel files
    sys.path.insert(0, SPECPATH)
    from icon import make_ico

    icon = str(make_ico(Path(SPECPATH).parent / "build" / "open-label.ico"))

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
COLLECT(exe, analysis.binaries, analysis.datas, name=NAME, upx=False)
