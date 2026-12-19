"""Steps of the release workflow (ADR-0031, ADR-0033). Uses only the standard library.

Usage:
  python packaging/release.py check-tag TAG    the tag must be "v" + open_label.__version__
  python packaging/release.py checksums DIR    write DIR/SHA256SUMS
  python packaging/release.py sign DIR TAG     write DIR/SHA256SUMS.minisig
  python packaging/release.py draft DIR TAG    make a draft Gitea release with the files in DIR

sign reads the key from MINISIGN_KEY and its passphrase from MINISIGN_PASSWORD. Without a
key, a pre-release is not signed and a release fails.

draft reads GITHUB_SERVER_URL and GITHUB_REPOSITORY (set by Gitea Actions) and GITEA_TOKEN.
"""

import datetime
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUMS = "SHA256SUMS"
SIGNATURE = SUMS + ".minisig"
CHUNK = 1 << 20


class ReleaseError(Exception):
    pass


def package_version() -> str:
    text = (ROOT / "src" / "open_label" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE).group(1)


def check_tag(tag: str, version: str) -> None:
    if tag != "v" + version:
        raise ReleaseError(f"Tag {tag} does not match the version {version}: tag v{version}.")


def is_prerelease(tag: str) -> bool:
    return re.fullmatch(r"v\d+\.\d+\.\d+", tag) is None


def write_checksums(folder: Path) -> Path:
    """SHA256SUMS in the format of sha256sum, one line for each file, sorted by name."""
    lines = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name):  # Windows ignores case
        if path.is_file() and path.name not in (SUMS, SIGNATURE):
            digest = hashlib.sha256()
            with path.open("rb") as file:
                while chunk := file.read(CHUNK):
                    digest.update(chunk)
            lines.append(f"{digest.hexdigest()}  {path.name}\n")
    if not lines:
        raise ReleaseError(f"No files in {folder}.")
    sums = folder / SUMS
    sums.write_text("".join(lines), encoding="utf-8")
    return sums


def sign(folder: Path, tag: str, env: dict[str, str], today: datetime.date) -> bool:
    """Sign SHA256SUMS with minisign, then check the signature with the key's own public key.
    The trusted comment is "OpenLabel <version> <date>" (ADR-0033). Returns False if a
    pre-release has no key."""
    key = env.get("MINISIGN_KEY", "").strip()
    if not key:
        if is_prerelease(tag):
            print(f"warning: MINISIGN_KEY is not set, {tag} is not signed", file=sys.stderr)
            return False
        raise ReleaseError("MINISIGN_KEY is not set. A release must be signed.")
    password = env.get("MINISIGN_PASSWORD", "") + "\n"
    sums = folder / SUMS
    comment = f"OpenLabel {tag.removeprefix('v')} {today.isoformat()}"
    with tempfile.TemporaryDirectory() as work:
        secret, public = Path(work) / "release.key", Path(work) / "release.pub"
        secret.touch(mode=0o600)
        secret.write_text(key + "\n", encoding="utf-8")
        # minisign reads the passphrase from standard input when that is not a terminal.
        run_minisign(["-S", "-s", secret, "-m", sums, "-t", comment], password)
        run_minisign(["-R", "-s", secret, "-p", public], password)
        out = run_minisign(["-V", "-p", public, "-m", sums], "")
    if f"Trusted comment: {comment}" not in out:
        raise ReleaseError(f"The signature does not have the trusted comment {comment!r}.")
    print(f"Signed {sums.name}: {comment}")
    return True


def run_minisign(args: list, stdin: str) -> str:
    result = subprocess.run(
        ["minisign", *map(str, args)], input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ReleaseError(f"minisign {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def tls_context(cafile: str | None = None) -> ssl.SSLContext:
    """The default context without VERIFY_X509_STRICT. Python 3.13 sets that flag, and then
    refuses a private CA whose Basic Constraints are not marked critical (issue #178).
    git and the runner accept such a CA. The certificate chain and the host name are
    still checked."""
    context = ssl.create_default_context(cafile=cafile)
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


class Gitea:
    """The parts of the Gitea API that a draft release needs."""

    def __init__(self, server: str, repository: str, token: str, context=None):
        self.base = f"{server.rstrip('/')}/api/v1/repos/{repository}"
        self.token = token
        self.context = context or tls_context()

    def request(self, method, path, body=None, headers=None, length=None):
        headers = {"Authorization": f"token {self.token}", "Accept": "application/json"} | (
            headers or {}
        )
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if length is not None:
            headers["Content-Length"] = str(length)
        request = urllib.request.Request(self.base + path, body, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=600, context=self.context) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:500]
            raise ReleaseError(f"{method} {path}: HTTP {error.code} {detail}") from None
        return json.loads(data) if data else None

    def releases(self) -> list[dict]:
        """The newest releases. With write access, drafts are included."""
        return self.request("GET", "/releases?limit=50")

    def upload(self, release_id: int, path: Path) -> None:
        boundary = uuid.uuid4().hex
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; '
            f'filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        ).encode()
        tail = f"\r\n--{boundary}--\r\n".encode()

        def body() -> Iterator[bytes]:
            yield head
            with path.open("rb") as file:
                while chunk := file.read(CHUNK):
                    yield chunk
            yield tail

        name = urllib.parse.quote(path.name)
        self.request(
            "POST",
            f"/releases/{release_id}/assets?name={name}",
            body(),
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
            len(head) + path.stat().st_size + len(tail),
        )


def draft(folder: Path, tag: str, gitea: Gitea) -> int:
    """Make a draft release for the tag with every file in the folder. A draft for the same
    tag from an earlier run is deleted first. A published release for the tag stops it."""
    for release in gitea.releases():
        if release["tag_name"] == tag:
            if not release["draft"]:
                raise ReleaseError(f"{tag} already has a published release.")
            gitea.request("DELETE", f"/releases/{release['id']}")
            print(f"Deleted the earlier draft {release['id']}")
    notes = "Made by the release workflow. Check the files, write the notes, then publish."
    if not (folder / SIGNATURE).exists():
        notes += f"\n\n**{SUMS} is not signed.**"
    release = gitea.request(
        "POST",
        "/releases",
        {
            "tag_name": tag,
            "name": f"OpenLabel {tag.removeprefix('v')}",
            "body": notes,
            "draft": True,
            "prerelease": is_prerelease(tag),
        },
    )
    for path in sorted(folder.iterdir(), key=lambda p: p.name):  # Windows ignores case
        if path.is_file():
            print(f"Uploading {path.name} ({path.stat().st_size} bytes)")
            gitea.upload(release["id"], path)
    print(f"Draft release {release['id']} for {tag} is ready.")
    return release["id"]


def main(argv: list[str]) -> int:
    match argv:
        case ["check-tag", tag]:
            check_tag(tag, package_version())
        case ["checksums", folder]:
            print(write_checksums(Path(folder)).read_text(encoding="utf-8"), end="")
        case ["sign", folder, tag]:
            sign(Path(folder), tag, dict(os.environ), datetime.datetime.now(datetime.UTC).date())
        case ["draft", folder, tag]:
            env = os.environ
            gitea = Gitea(env["GITHUB_SERVER_URL"], env["GITHUB_REPOSITORY"], env["GITEA_TOKEN"])
            draft(Path(folder), tag, gitea)
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ReleaseError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
