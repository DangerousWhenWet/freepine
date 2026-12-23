"""Authenticode signing on the Windows runner (ADR-0032, issues #161 and #186).

The certificate is chosen by its SHA-1 thumbprint in WINDOWS_SIGNING_SHA1. It must be in
the current user's store (Cert:\\CurrentUser\\My). Without that variable, nothing is
signed. A self-signed certificate (the rehearsal in docs/ci-setup.md, part 5) is refused
for a plain release tag from v1.0.0 on: only pre-releases may carry it (ADR-0051).
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

TIMESTAMP = "http://time.certum.pl"
ENV = "WINDOWS_SIGNING_SHA1"


def thumbprint(env=os.environ) -> str | None:
    value = env.get(ENV, "").replace(" ", "").upper()
    if not value:
        return None
    if not re.fullmatch(r"[0-9A-F]{40}", value):
        raise SystemExit(f"{ENV} is not a SHA-1 thumbprint (40 hexadecimal digits).")
    return value


def sign_command(signtool: str, thumb: str, file: str) -> list[str]:
    return [
        signtool, "sign", "/fd", "SHA256", "/tr", TIMESTAMP, "/td", "SHA256", "/sha1", thumb, file,
    ]  # fmt: skip


def iscc_sign_tool(signtool: str, thumb: str) -> str:
    """The /S option of ISCC: a sign tool named "signtool". ISCC replaces $f with the quoted
    file name and $q with a quote. Its command line does not accept escaped quotes, so the
    path of signtool.exe is quoted with $q."""
    _, *args = sign_command(signtool, thumb, "$f")
    return "/Ssigntool=" + " ".join([f"$q{signtool}$q", *args])


def refuse_self_signed(subject: str, issuer: str, tag: str | None) -> None:
    if subject == issuer and tag and re.fullmatch(r"v[1-9]\d*\.\d+\.\d+", tag):
        raise SystemExit(f"{tag} is a release: it must not be signed with {subject!r}.")


def find_signtool() -> str:
    found = shutil.which("signtool")
    if found:
        return found
    kits = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Windows Kits"
    candidates = sorted(
        kits.glob("10/bin/10.*/x64/signtool.exe"),
        key=lambda p: tuple(int(n) for n in p.parent.parent.name.split(".")),
    )
    if not candidates:
        raise SystemExit("signtool.exe not found. Install the Windows SDK signing tools.")
    return str(candidates[-1])


def _powershell(script: str) -> list[str]:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip().splitlines()


def check_certificate(thumb: str, tag: str | None) -> str:
    """The certificate must be in the user's store, with its private key. Returns its
    subject."""
    lines = _powershell(
        f"$c = Get-Item -LiteralPath Cert:\\CurrentUser\\My\\{thumb} -ErrorAction Stop; "
        "Write-Output $c.Subject; Write-Output $c.Issuer; Write-Output $c.HasPrivateKey"
    )
    subject, issuer, has_key = [*lines, "", "", ""][:3]
    if has_key != "True":
        raise SystemExit(f"The certificate {thumb} has no private key in this user's store.")
    refuse_self_signed(subject, issuer, tag)
    return subject


def sign(signtool: str, thumb: str, path: Path) -> None:
    subprocess.run(sign_command(signtool, thumb, str(path)), check=True)
    verify(signtool, path)


def verify(signtool: str, path: Path) -> None:
    """The signature must be valid for code signing and have a timestamp."""
    result = subprocess.run(
        [signtool, "verify", "/pa", "/v", str(path)], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"{path.name}: signature not valid:\n{result.stdout}{result.stderr}")
    if "The signature is timestamped" not in result.stdout:
        raise SystemExit(f"{path.name}: the signature has no timestamp.")
    print(f"ok   signed: {path.name}", flush=True)
