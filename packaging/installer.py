"""The Windows installer and portable zip of Freepine (ADR-0030, issue #155).

Usage, on Windows, after packaging/build.py:
  python packaging/installer.py          make dist/Freepine-<version>-setup.exe and
                                          dist/Freepine-<version>-windows-x64.zip
  python packaging/installer.py --fast   the same with fast compression (CI builds)
  python packaging/installer.py --test   install the installer silently for the current
                                          user, self-test the installed program, uninstall

Needs Inno Setup 6 or later (ISCC.exe on PATH or in Program Files). With
WINDOWS_SIGNING_SHA1 set, the programs, the installer and its uninstaller are signed
(packaging/signing.py).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import signing  # noqa: E402
from build import self_test  # noqa: E402
from icon import make_ico  # noqa: E402

DIST = ROOT / "dist"
APP_DIR = DIST / "Freepine"
PROGRAMS = ("Freepine.exe", "freepine-cli.exe")  # the window, and the commands
TOOLS = ROOT / "build" / "tools"
# Microsoft's Evergreen bootstrapper for the WebView2 runtime. Microsoft allows it to be
# redistributed. The file changes, so it is checked by its signature, not by a hash.
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_SETUP = TOOLS / "MicrosoftEdgeWebview2Setup.exe"


def package_version() -> str:
    text = (ROOT / "src" / "freepine" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE).group(1)


def numeric_version(version: str) -> str:
    """The four numbers of a Windows version resource: 1.2.0rc1 -> 1.2.0.0."""
    major, minor, patch = re.match(r"(\d+)\.(\d+)\.(\d+)", version).groups()
    return f"{major}.{minor}.{patch}.0"


def find_iscc() -> str:
    found = shutil.which("ISCC")
    if found:
        return found
    for folder in ("Inno Setup 7", "Inno Setup 6"):
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES")):
            if base and (Path(base) / folder / "ISCC.exe").exists():
                return str(Path(base) / folder / "ISCC.exe")
    raise SystemExit("ISCC.exe not found. Install Inno Setup (docs/ci-setup.md, part 4).")


def check_microsoft_signature(path: Path) -> str:
    """The Authenticode signature must be valid and from Microsoft. Returns the signer."""
    script = (
        f"$s = Get-AuthenticodeSignature -LiteralPath '{path}'; "
        "Write-Output $s.Status; Write-Output $s.SignerCertificate.Subject"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        check=True,
    )
    status, _, subject = result.stdout.strip().partition("\n")
    if status.strip() != "Valid" or "O=Microsoft Corporation" not in subject:
        raise SystemExit(f"{path.name}: signature is {status.strip()!r}, signer {subject!r}")
    return subject.strip()


def webview2_setup() -> Path:
    if not WEBVIEW2_SETUP.exists():
        TOOLS.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {WEBVIEW2_URL}", flush=True)
        with urllib.request.urlopen(WEBVIEW2_URL, timeout=120) as response:
            WEBVIEW2_SETUP.write_bytes(response.read())
    try:
        signer = check_microsoft_signature(WEBVIEW2_SETUP)
    except SystemExit:
        WEBVIEW2_SETUP.unlink()  # download it again next time
        raise
    print(f"WebView2 bootstrapper signed by {signer}", flush=True)
    return WEBVIEW2_SETUP


def build(fast: bool = False) -> None:
    version = package_version()
    if not all((APP_DIR / name).exists() for name in PROGRAMS):
        raise SystemExit(f"{APP_DIR} is missing: run packaging/build.py first.")
    sign_options = []
    if thumb := signing.thumbprint():
        signtool = signing.find_signtool()
        subject = signing.check_certificate(thumb, os.environ.get("GITHUB_REF_NAME"))
        print(f"Signing with {subject}", flush=True)
        for name in PROGRAMS:
            signing.sign(signtool, thumb, APP_DIR / name)
        sign_options = ["/DSign", signing.iscc_sign_tool(signtool, thumb)]
    zip_base = DIST / f"Freepine-{version}-windows-x64"
    print(shutil.make_archive(str(zip_base), "zip", DIST, "Freepine"), flush=True)
    icon = make_ico(ROOT / "build" / "freepine.ico")
    subprocess.run(
        [
            find_iscc(),
            f"/DAppVersion={version}",
            f"/DNumericVersion={numeric_version(version)}",
            f"/DAppDir={APP_DIR}",
            f"/DIconFile={icon}",
            f"/DWebView2Setup={webview2_setup()}",
            f"/DOutputDir={DIST}",
            *(["/DFast"] if fast else []),
            *sign_options,
            str(HERE / "freepine.iss"),
        ],
        check=True,
    )
    if thumb:
        signing.verify(signtool, DIST / f"Freepine-{version}-setup.exe")


def _registry_value(path: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "")[0]
    except OSError:
        return None


def command_works(program: Path) -> bool:
    """The console program checks an example label, and its output can be read."""
    label = ROOT / "examples" / "part-label.fpine"
    try:
        result = subprocess.run(
            [str(program), "validate", str(label), "--format", "json"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        report = json.loads(result.stdout)
        ok = report["printing"] == report["records"] > 0 and result.returncode in (0, 3)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"{program.name}: {error}")
        return False
    if not ok:
        print(ascii(result.stdout + result.stderr))
    return ok


def test() -> int:
    """Install for the current user into build/installed, check it, then uninstall."""
    setup = DIST / f"Freepine-{package_version()}-setup.exe"
    target = ROOT / "build" / "installed"
    uninstaller = target / "unins000.exe"
    shortcut = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Freepine.lnk"
    log = ROOT / "build" / "install.log"
    shutil.rmtree(target, ignore_errors=True)
    flags = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    subprocess.run(
        [str(setup), *flags, "/CURRENTUSER", f"/DIR={target}", f"/LOG={log}"],
        check=True,
        timeout=600,
    )
    failures = []
    try:
        command = _registry_value(r"Software\Classes\Freepine.Document\shell\open\command")
        for name, ok in (
            ("Freepine.exe", (target / "Freepine.exe").exists()),
            ("freepine-cli.exe", command_works(target / "freepine-cli.exe")),
            ("LICENSE.txt", (target / "LICENSE.txt").exists()),
            ("THIRD-PARTY-NOTICES.txt", (target / "THIRD-PARTY-NOTICES.txt").exists()),
            ("Start menu shortcut", shortcut.exists()),
            (".fpine", _registry_value(r"Software\Classes\.fpine") == "Freepine.Document"),
            ("open command", f'"{target / "Freepine.exe"}" "%1"' == command),
        ):
            print(f"{'ok  ' if ok else 'FAIL'} installed: {name}")
            if not ok:
                failures.append(name)
        if signing.thumbprint():
            signtool = signing.find_signtool()
            for name in (*PROGRAMS, "unins000.exe"):
                signing.verify(signtool, target / name)
        if self_test(target / "Freepine.exe", ROOT / "build" / "installed-self-test") != 0:
            failures.append("self-test")
    finally:
        # The uninstaller starts a copy of itself and returns at once: wait for it.
        subprocess.run([str(uninstaller), *flags], check=True, timeout=600)
        for _ in range(120):
            if not uninstaller.exists():
                break
            time.sleep(1)
    for name, ok in (
        ("program files", not any((target / name).exists() for name in PROGRAMS)),
        ("Start menu shortcut", not shortcut.exists()),
        (".fpine association", _registry_value(r"Software\Classes\Freepine.Document") is None),
    ):
        print(f"{'ok  ' if ok else 'FAIL'} uninstalled: {name}")
        if not ok:
            failures.append(f"uninstall: {name}")
    print("Installer test passed." if not failures else f"Installer test failed: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        sys.exit(test())
    if sys.argv[1:] not in ([], ["--fast"]):
        sys.exit(__doc__)
    build(fast=sys.argv[1:] == ["--fast"])
