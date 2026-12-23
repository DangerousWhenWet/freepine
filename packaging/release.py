"""Steps of the release workflows (ADR-0031, ADR-0033). Uses only the standard library.

Usage:
  python packaging/release.py check-tag TAG    the tag must be "v" + freepine.__version__
  python packaging/release.py checksums DIR    write DIR/SHA256SUMS
  python packaging/release.py sign DIR TAG     write DIR/SHA256SUMS.minisig
  python packaging/release.py draft DIR TAG    make a draft Gitea release with the files in DIR
  python packaging/release.py copy TAG         copy the published Gitea release to GitHub

sign reads the key from MINISIGN_KEY and its passphrase from MINISIGN_PASSWORD. Without a
key, a pre-release is not signed and a release fails.

draft reads GITHUB_SERVER_URL and GITHUB_REPOSITORY (set by Gitea Actions) and GITEA_TOKEN.
copy reads them too, and MIRROR_REPOSITORY and MIRROR_RELEASE_TOKEN for GitHub.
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
import time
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
DRAFT_NOTES = "Made by the release workflow. Check the files, write the notes, then publish."
GITHUB_API = "https://api.github.com"


class ReleaseError(Exception):
    code: int | None = None  # the HTTP status, when a server refused a request


def package_version() -> str:
    text = (ROOT / "src" / "freepine" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE).group(1)


def check_tag(tag: str, version: str) -> None:
    if tag != "v" + version:
        raise ReleaseError(f"Tag {tag} does not match the version {version}: tag v{version}.")


def is_prerelease(tag: str) -> bool:
    """A tag with a suffix, or any version below 1.0.0 (ADR-0051)."""
    return has_suffix(tag) or tag.startswith("v0.")


def has_suffix(tag: str) -> bool:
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
    The trusted comment is "Freepine <version> <date>" (ADR-0033). Returns False if there
    is no key and the tag has a suffix. A plain 0.x version needs the key (ADR-0051)."""
    key = env.get("MINISIGN_KEY", "").strip()
    if not key:
        if has_suffix(tag):
            print(f"warning: MINISIGN_KEY is not set, {tag} is not signed", file=sys.stderr)
            return False
        raise ReleaseError("MINISIGN_KEY is not set. A release must be signed.")
    password = env.get("MINISIGN_PASSWORD", "") + "\n"
    sums = folder / SUMS
    comment = f"Freepine {tag.removeprefix('v')} {today.isoformat()}"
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


def http_error(method: str, path: str, error: urllib.error.HTTPError) -> ReleaseError:
    detail = error.read().decode(errors="replace")[:500]
    failure = ReleaseError(f"{method} {path}: HTTP {error.code} {detail}")
    failure.code = error.code
    return failure


class Gitea:
    """The parts of the Gitea API that a draft release needs."""

    def __init__(self, server: str, repository: str, token: str, context=None):
        self.server = server.rstrip("/")
        self.base = f"{self.server}/api/v1/repos/{repository}"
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
            raise http_error(method, path, error) from None
        return json.loads(data) if data else None

    def releases(self) -> list[dict]:
        """The newest releases. With write access, drafts are included."""
        return self.request("GET", "/releases?limit=50")

    def download(self, url: str, path: Path) -> None:
        """Save a release file. The token goes only to this server."""
        if not url.startswith(self.server + "/"):
            raise ReleaseError(f"{path.name} is not on the Gitea server.")
        request = urllib.request.Request(url, headers={"Authorization": f"token {self.token}"})
        try:
            with (
                urllib.request.urlopen(request, timeout=600, context=self.context) as response,
                path.open("wb") as file,
            ):
                while chunk := response.read(CHUNK):
                    file.write(chunk)
        except urllib.error.HTTPError as error:
            raise http_error("GET", path.name, error) from None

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
    notes = DRAFT_NOTES
    if not (folder / SIGNATURE).exists():
        notes += f"\n\n**{SUMS} is not signed.**"
    release = gitea.request(
        "POST",
        "/releases",
        {
            "tag_name": tag,
            "name": f"Freepine {tag.removeprefix('v')}",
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


class GitHub:
    """The parts of the GitHub API that a copy of a release needs."""

    def __init__(self, repository: str, token: str, api: str = GITHUB_API):
        self.base = f"{api}/repos/{repository}"
        self.token = token

    def request(self, method, path, body=None, headers=None):
        """`path` is a path of the repository, or a full upload address."""
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Freepine",
        } | (headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        url = path if "://" in path else self.base + path
        request = urllib.request.Request(url, body, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            raise http_error(method, path, error) from None
        return json.loads(data) if data else None

    def tag_commit(self, tag: str) -> str | None:
        """The commit of a tag. GitHub finds a tag only by its full name, refs/tags/..."""
        try:
            return self.request("GET", f"/commits/refs/tags/{urllib.parse.quote(tag)}")["sha"]
        except ReleaseError as error:
            if error.code in (404, 409, 422):  # no such tag, or an empty repository
                return None
            raise

    def upload(self, release: dict, path: Path) -> None:
        url = release["upload_url"].split("{")[0] + "?name=" + urllib.parse.quote(path.name)
        size = path.stat().st_size
        with path.open("rb") as file:
            asset = self.request(
                "POST",
                url,
                file,
                {"Content-Type": "application/octet-stream", "Content-Length": str(size)},
            )
        if asset["size"] != size:
            raise ReleaseError(f"GitHub has {asset['size']} bytes of {path.name}, not {size}.")


def app_keys() -> list[str]:
    """The public keys that the update check trusts (ADR-0033)."""
    text = (ROOT / "src" / "freepine" / "updates.py").read_text(encoding="utf-8")
    block = re.search(r"^TRUSTED_KEYS = \((.*?)^\)", text, re.MULTILINE | re.DOTALL).group(1)
    return re.findall(r'"([^"]+)"', block)


def check_files(folder: Path, tag: str, keys: list[str]) -> None:
    """Every file is in SHA256SUMS and matches it, and a trusted key signed it for this
    version. The public copy gets nothing else."""
    names = {p.name for p in folder.iterdir()}
    if not {SUMS, SIGNATURE} <= names:
        raise ReleaseError(f"{tag} is not signed. Only signed releases go to GitHub.")
    published = (folder / SUMS).read_text(encoding="utf-8")
    listed = {line.split("  ", 1)[1] for line in published.splitlines()}
    if listed != names - {SUMS, SIGNATURE}:
        wrong = ", ".join(sorted(listed ^ (names - {SUMS, SIGNATURE})))
        raise ReleaseError(f"The files of {tag} are not the ones in {SUMS}: {wrong}")
    signature = (folder / SIGNATURE).read_text(encoding="utf-8")
    if f"trusted comment: Freepine {tag.removeprefix('v')} " not in signature:
        raise ReleaseError(f"{SUMS} is signed for another version, not for {tag}.")
    for line in published.splitlines():
        digest, name = line.split("  ", 1)
        with (folder / name).open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise ReleaseError(f"{name} does not match {SUMS}.")
    for key in keys:
        try:
            run_minisign(["-V", "-P", key, "-m", folder / SUMS], "")
            return
        except ReleaseError:
            continue
    raise ReleaseError(f"No trusted key signed {SUMS} of {tag}.")


def check_notes(notes: str, server: str) -> None:
    """The notes become public: they are written, and do not name the Gitea server."""
    if not notes.strip() or DRAFT_NOTES in notes:
        raise ReleaseError("Write the release notes in Gitea first, then run this job again.")
    host = urllib.parse.urlsplit(server).hostname
    if host and host.lower() in notes.lower():
        raise ReleaseError("The release notes name the Gitea server. Remove that first.")


def wait_for_tag(github: GitHub, tag: str, commit: str, tries: int = 20, pause: float = 30) -> None:
    """Wait until the mirror has the tag at the same commit. Without the tag, GitHub would
    make one from its default branch."""
    for attempt in range(tries):
        found = github.tag_commit(tag)
        if found == commit:
            return
        if found is not None:
            raise ReleaseError(f"{tag} is another commit on GitHub: {found}, not {commit}.")
        if attempt + 1 < tries:
            print(f"GitHub does not have {tag} yet.")
            time.sleep(pause)
    raise ReleaseError(f"GitHub does not have {tag}. Synchronize the mirror, then run this again.")


def copy(tag: str, gitea: Gitea, github: GitHub, keys: list[str], pause: float = 30) -> None:
    """Copy a published Gitea release with all its files to GitHub. It stays a draft there
    until every file is uploaded. A draft from an earlier run is deleted first. A release
    that GitHub already has stays as it is."""
    release = gitea.request("GET", f"/releases/tags/{urllib.parse.quote(tag)}")
    if release["draft"]:
        raise ReleaseError(f"{tag} is still a draft in Gitea.")
    earlier = [r for r in github.request("GET", "/releases?per_page=100") if r["tag_name"] == tag]
    if any(not r["draft"] for r in earlier):
        print(f"GitHub already has {tag}. Nothing is changed.")
        return
    check_notes(release["body"] or "", gitea.server)
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        for asset in release["assets"]:
            name = asset["name"]
            if Path(name).name != name or name in (".", ".."):
                raise ReleaseError(f"{name!r} is not a file name.")
            gitea.download(asset["browser_download_url"], folder / name)
        check_files(folder, tag, keys)
        commit = gitea.request("GET", f"/tags/{urllib.parse.quote(tag)}")["commit"]["sha"]
        wait_for_tag(github, tag, commit, pause=pause)
        for other in earlier:
            github.request("DELETE", f"/releases/{other['id']}")
            print(f"Deleted the earlier GitHub draft {other['id']}")
        made = github.request(
            "POST",
            "/releases",
            {
                "tag_name": tag,
                "name": release["name"],
                "body": release["body"],
                "draft": True,
                "prerelease": is_prerelease(tag),
            },
        )
        for path in sorted(folder.iterdir(), key=lambda p: p.name):
            print(f"Uploading {path.name} ({path.stat().st_size} bytes)")
            github.upload(made, path)
        published = github.request("PATCH", f"/releases/{made['id']}", {"draft": False})
    print(f"Published {published['html_url']}")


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
        case ["copy", tag]:
            env = os.environ
            if not env.get("MIRROR_RELEASE_TOKEN"):
                raise ReleaseError("The secret MIRROR_RELEASE_TOKEN is not set.")
            gitea = Gitea(env["GITHUB_SERVER_URL"], env["GITHUB_REPOSITORY"], env["GITEA_TOKEN"])
            github = GitHub(env["MIRROR_REPOSITORY"], env["MIRROR_RELEASE_TOKEN"])
            copy(tag, gitea, github, app_keys())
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
