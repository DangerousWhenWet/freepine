"""`open-label --self-test`: check an installed OpenLabel without a window (ADR-0030).

CI runs it on each built package. It checks that the native libraries, the shipped
fonts and the data files are in the package, and that a label renders to PDF and PNG.
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import traceback
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import TextIO

# Modules with native code or data that PyInstaller must bundle.
MODULES = [
    "skia",
    "uharfbuzz",
    "zint",
    "nicegui",
    "webview",
    "psycopg",
    "pymysql",
    "keyring",
    "open_label.app",
]
if sys.platform.startswith("linux"):
    MODULES.append("webview.platforms.qt")  # the desktop window on Linux
elif sys.platform == "win32":
    # The desktop window on Windows: pythonnet, WinForms and the WebView2 DLLs; and ODBC.
    MODULES += ["clr", "webview.platforms.edgechromium", "webview.platforms.winforms", "pyodbc"]
DATA_FILES = [
    ("open_label.canvas", "label_canvas.js"),
    ("open_label.canvas", "vendor/konva"),
    ("open_label.media", "builtin_media.json"),
    ("open_label.printing", "builtin_profiles.json"),
]


def _imports() -> str:
    for name in MODULES:
        importlib.import_module(name)
    return f"{len(MODULES)} modules"


def _data_files() -> str:
    for package, name in DATA_FILES:
        if not resources.files(package).joinpath(name).is_file() and not (
            resources.files(package).joinpath(name).is_dir()
        ):
            raise FileNotFoundError(f"{package}: {name}")
    return f"{len(DATA_FILES)} files"


def _fonts() -> str:
    from open_label.text.fonts import DEFAULT_FAMILY, SHIPPED_FONTS, FontLibrary

    library = FontLibrary()
    face = library.face(DEFAULT_FAMILY)
    if not library.is_shipped(face):
        raise RuntimeError(f"{DEFAULT_FAMILY} is not the shipped font")
    count = len(list(SHIPPED_FONTS.glob("*/*.ttf")))
    return f"{DEFAULT_FAMILY}, {count} shipped files"


def _document():
    from open_label.document.model import (
        AiPart,
        BarcodeElement,
        LabelDocument,
        LiteralPart,
        LiteralRun,
        Media,
        ShapeElement,
        TextElement,
    )

    return LabelDocument(
        media=Media(kind="tape", width=70, height=24),
        elements=[
            TextElement(
                id="text", x=2, y=2, width=40, height=6, runs=[LiteralRun(text="OpenLabel ✓ Größe")]
            ),
            BarcodeElement(
                id="qr", x=48, y=2, symbology="qr", data=[LiteralPart(text="self-test")]
            ),
            BarcodeElement(
                id="code128",
                x=2,
                y=9,
                symbology="code128",
                module_size=0.25,
                quiet_zone=0,
                bar_height=6,
                data=[LiteralPart(text="PN-0042")],
            ),
            BarcodeElement(
                id="gs1",
                x=38,
                y=9,
                symbology="gs1_datamatrix",
                quiet_zone=1,
                data=[AiPart(ai="01"), LiteralPart(text="9501101530003")],
            ),
            ShapeElement(id="frame", shape="rectangle", x=0.5, y=0.5, width=69, height=23),
        ],
    )


def _render(out_dir: Path) -> str:
    from open_label.render.scene import build_scene
    from open_label.render.skia_output import to_pdf, to_png
    from open_label.text.fonts import FontLibrary

    fonts = FontLibrary()
    scene = build_scene(_document(), None, fonts, 300)
    errors = [n.error for n in (scene.find(i) for i in ("qr", "code128", "gs1")) if n.error]
    if errors:
        raise RuntimeError("; ".join(errors))
    pdf = to_pdf(scene, fonts)
    png = to_png(scene, fonts, 300)
    if not pdf.startswith(b"%PDF") or not png.startswith(b"\x89PNG"):
        raise RuntimeError("the output is not a PDF and a PNG")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "self-test.pdf").write_bytes(pdf)
    (out_dir / "self-test.png").write_bytes(png)
    return f"PDF {len(pdf)} bytes, PNG {len(png)} bytes"


WEB_PAGE = "<title>OpenLabel</title><script>document.title += ':' + (6 * 7)</script>"


def _update_check() -> str:
    """The update check can check a minisign signature (cryptography) and open the
    system's certificate store (truststore). No network."""
    import base64
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from open_label import updates

    keys = updates.trusted_keys()
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    key_id = b"selftest"
    key = updates.public_key(base64.b64encode(b"Ed" + key_id + raw).decode())
    data, comment = b"self-test", "OpenLabel 0 self-test"
    value = private.sign(hashlib.blake2b(data, digest_size=64).digest())
    signature = (
        "untrusted comment: self-test\n"
        + base64.b64encode(b"ED" + key_id + value).decode()
        + f"\ntrusted comment: {comment}\n"
        + base64.b64encode(private.sign(value + comment.encode())).decode()
    )
    if updates.verify_signature(data, signature, [key]) != comment:
        raise RuntimeError("the signature check returned the wrong comment")
    updates.tls_context()
    detail = f"{len(keys)} trusted keys"
    if sys.platform == "win32":  # WinVerifyTrust works. Only release builds are signed.
        from open_label import update_install

        result = update_install.win_verify_trust(Path(sys.executable))
        detail += ", own Authenticode signature " + (
            "valid" if result == 0 else update_install.TRUST_ERRORS.get(result, f"0x{result:08X}")
        )
    return detail


def _web_engine() -> str:
    """Load a page in the web engine of the desktop window, without showing it, and read
    a value that JavaScript set."""
    if sys.platform.startswith("linux"):
        return _qt_web_engine()
    if sys.platform == "win32":
        return _webview2()
    return f"skipped: no check on {sys.platform}"


def _qt_web_engine() -> str:
    """Qt WebEngine, through pywebview's Qt backend (Linux)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    if os.geteuid() == 0:  # Chromium's sandbox does not run as root, as in containers
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    from PySide6.QtCore import QCoreApplication, Qt, QTimer
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([])
    view = QWebEngineView()
    found: list[str] = []

    def done(value: object) -> None:
        found.append(str(value))
        app.quit()

    page = view.page()
    view.loadFinished.connect(lambda ok, page=page: page.runJavaScript("document.title", 0, done))
    QTimer.singleShot(30_000, app.quit)
    view.setHtml(WEB_PAGE)
    app.exec()
    del page, view  # delete the page before Qt ends the web engine; otherwise it crashes
    app.processEvents()
    if found != ["OpenLabel:42"]:
        raise RuntimeError(f"the page did not run: {found or 'no answer in 30 s'}")
    return "a page ran JavaScript"


def _webview2() -> str:
    """WebView2, through pywebview as the app uses it (Windows). The window is hidden."""
    import webview
    from webview.platforms import winforms  # it chooses the renderer

    if winforms.renderer != "edgechromium":
        raise RuntimeError(f"no WebView2 runtime: pywebview would use {winforms.renderer}")
    try:
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment

        version = f"WebView2 {CoreWebView2Environment.GetAvailableBrowserVersionString()}"
    except Exception as error:
        version = f"WebView2 (version unknown: {type(error).__name__})"
    found: list[str] = []
    window = webview.create_window("OpenLabel self-test", html=WEB_PAGE, hidden=True)

    def check() -> None:
        try:
            if window.events.loaded.wait(30):
                found.append(str(window.evaluate_js("document.title")))
        finally:
            window.destroy()

    webview.start(check, gui="edgechromium", private_mode=True)
    if found != ["OpenLabel:42"]:
        raise RuntimeError(f"the page did not run: {found or 'not loaded in 30 s'}")
    return f"a page ran JavaScript in {version}"


def run(out: TextIO, out_dir: Path | None = None) -> int:
    """Run all checks, write one line per check, and return the exit status."""
    with tempfile.TemporaryDirectory() as scratch:
        target = out_dir or Path(scratch)
        checks: list[tuple[str, Callable[[], str]]] = [
            ("imports", _imports),
            ("data files", _data_files),
            ("fonts", _fonts),
            ("render", lambda: _render(target)),
            ("update check", _update_check),
            ("web engine", _web_engine),
        ]
        failed = 0
        for name, check in checks:
            try:
                detail = check()
            except Exception as error:
                failed += 1
                out.write(f"FAIL {name}: {type(error).__name__}: {error}\n")
                out.write(traceback.format_exc())
            else:
                out.write(f"ok   {name}: {detail}\n")
            out.flush()
    noun = "check" if failed == 1 else "checks"
    out.write("Self-test passed.\n" if not failed else f"Self-test failed: {failed} {noun}.\n")
    return 1 if failed else 0
