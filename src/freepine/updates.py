"""Update check (ADR-0030, ADR-0033): find a newer release, check its signed checksum file,
and download its package.

The check reads a release list in the format of the Gitea and GitHub APIs
(`GET /repos/OWNER/REPO/releases`) over HTTPS. It sends no data about the user or the
documents. A release is trusted only when one of TRUSTED_KEYS signed its `SHA256SUMS`, and
the signed comment names the version that the release offers. The user interface and the
install step are not in this module.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.version import InvalidVersion, Version

from freepine.appdata import data_dir

# The release list of the public mirror (ADR-0031). FREEPINE_UPDATE_URL and the settings
# file override it. Nothing is read until the user checks or turns on the daily check.
DEFAULT_RELEASES_URL: str | None = "https://api.github.com/repos/DangerousWhenWet/freepine/releases"
RELEASES_URL_ENV = "FREEPINE_UPDATE_URL"

# The public keys of docs/release-keys.md. Both are trusted (ADR-0033).
TRUSTED_KEYS = (
    "RWRXZipQLNyJWhhLQSeU/wuTtauiRJCuGF3LTKn25pfyBroY9JCEnH1a",  # key 1: signs releases
    "RWRSWe5QF/xeWY1x7BkeB7P4YrHG4UOO2BTBPTf3uWBs7JMfxdAIUAfe",  # key 2: standby
)

SUMS = "SHA256SUMS"
SIGNATURE = "SHA256SUMS.minisig"
CHECK_INTERVAL = timedelta(days=1)
SETTINGS_FILE = "update-settings.json"
USER_AGENT = "Freepine"  # GitHub needs one. No version, no system details.
LIST_LIMIT = 4 * 1024 * 1024
SUMS_LIMIT = 256 * 1024
CHUNK = 1024 * 1024
TIMEOUT = 30


class UpdateError(Exception):
    """The check or the download failed. The message is for the user."""


# --- minisign ------------------------------------------------------------------------


@dataclass(frozen=True)
class PublicKey:
    key_id: bytes
    key: Ed25519PublicKey


def public_key(text: str) -> PublicKey:
    """A minisign public key: the base64 line of a `.pub` file."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except binascii.Error as error:
        raise ValueError("not a minisign public key") from error
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise ValueError("not a minisign public key")
    return PublicKey(raw[2:10], Ed25519PublicKey.from_public_bytes(raw[10:]))


def trusted_keys() -> list[PublicKey]:
    return [public_key(k) for k in TRUSTED_KEYS]


def verify_signature(data: bytes, signature: str, keys: Iterable[PublicKey]) -> str:
    """Check a minisign signature of `data`. Return the trusted comment.

    Format (minisign 0.8 and later): an untrusted comment line; base64 of the algorithm
    ("Ed" for the file, "ED" for its BLAKE2b-512 hash), the key ID and the signature; the
    trusted comment line; base64 of the global signature, over the signature and the
    trusted comment."""
    lines = signature.splitlines()
    if len(lines) < 4 or not lines[0].startswith("untrusted comment:"):
        raise UpdateError("The signature file is not in minisign format.")
    try:
        raw = base64.b64decode(lines[1], validate=True)
        global_signature = base64.b64decode(lines[3], validate=True)
    except binascii.Error as error:
        raise UpdateError("The signature file is not in minisign format.") from error
    prefix = "trusted comment: "
    if len(raw) != 74 or len(global_signature) != 64 or not lines[2].startswith(prefix):
        raise UpdateError("The signature file is not in minisign format.")
    algorithm, key_id, value = raw[:2], raw[2:10], raw[10:]
    if algorithm == b"ED":
        message = hashlib.blake2b(data, digest_size=64).digest()
    elif algorithm == b"Ed":
        message = data
    else:
        raise UpdateError("The signature uses an unknown algorithm.")
    key = next((k for k in keys if k.key_id == key_id), None)
    if key is None:
        raise UpdateError("The release was signed with a key that this version does not trust.")
    comment = lines[2][len(prefix) :]
    try:
        key.key.verify(value, message)
        key.key.verify(global_signature, value + comment.encode())
    except InvalidSignature as error:
        raise UpdateError("The signature of the checksum file is not valid.") from error
    return comment


def parse_checksums(text: str) -> dict[str, str]:
    """`sha256sum` output: file name to lowercase hex digest."""
    sums = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
        if match is None:
            raise UpdateError("The checksum file has a line that is not valid.")
        sums[match[2]] = match[1].lower()
    return sums


def comment_version(comment: str) -> Version:
    """The version in the trusted comment `Freepine <version> <date>`."""
    parts = comment.split()
    if len(parts) != 3 or parts[0] != "Freepine":
        raise UpdateError(f"The signed comment is not for a Freepine release: {comment!r}")
    try:
        return Version(parts[1])
    except InvalidVersion as error:
        raise UpdateError(f"The signed comment has no valid version: {comment!r}") from error


# --- releases --------------------------------------------------------------------------


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int


@dataclass(frozen=True)
class Release:
    version: Version
    tag: str
    notes: str
    page: str
    prerelease: bool
    assets: dict[str, Asset] = field(default_factory=dict)

    def package(self, platform: str = sys.platform) -> Asset | None:
        """The file that updates this platform: the installer on Windows, the AppImage on
        Linux."""
        suffix = {"win32": "-setup.exe", "linux": "-x86_64.AppImage"}.get(platform)
        if suffix is None:
            return None
        return self.assets.get(f"Freepine-{self.version}{suffix}")


def parse_releases(data: object) -> list[Release]:
    """Releases from a Gitea or GitHub release list. Drafts and tags that are not a version
    are left out."""
    if not isinstance(data, list):
        raise UpdateError("The release list is not in the expected format.")
    releases = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = str(item.get("tag_name", ""))
        try:
            version = Version(tag.removeprefix("v"))
        except InvalidVersion:
            continue
        assets = {}
        for a in item.get("assets") or []:
            if isinstance(a, dict) and a.get("name") and a.get("browser_download_url"):
                assets[str(a["name"])] = Asset(
                    str(a["name"]), str(a["browser_download_url"]), int(a.get("size") or 0)
                )
        releases.append(
            Release(
                version=version,
                tag=tag,
                notes=str(item.get("body") or ""),
                page=str(item.get("html_url") or ""),
                prerelease=bool(item.get("prerelease")) or version.is_prerelease,
                assets=assets,
            )
        )
    return releases


def newest(releases: Iterable[Release], current: str, prereleases: bool = False) -> Release | None:
    """The newest release after `current`. Pre-releases count when `prereleases` is set or
    when the current version is a pre-release. A 0.x version also gets plain 0.x versions,
    which are published as pre-releases (ADR-0051)."""
    now = Version(current)
    allow = prereleases or now.is_prerelease

    def offered(r: Release) -> bool:
        plain_0x = now.major == 0 and r.version.major == 0 and not r.version.is_prerelease
        return allow or plain_0x or not r.prerelease

    newer = [r for r in releases if r.version > now and offered(r)]
    return max(newer, key=lambda r: r.version, default=None)


# --- network ---------------------------------------------------------------------------

Fetch = Callable[[str, int], bytes]


def tls_context():
    """The system's certificate store, also inside the packages (truststore)."""
    import ssl

    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def open_url(url: str):
    """Open a URL over HTTPS. Redirects must stay on HTTPS."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise UpdateError(f"Updates are only read over HTTPS, not from {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        response = urllib.request.urlopen(request, timeout=TIMEOUT, context=tls_context())
    except OSError as error:  # URLError, HTTPError, timeouts and TLS errors
        raise UpdateError(f"Cannot read {url}: {error}") from error
    if urllib.parse.urlsplit(response.geturl()).scheme != "https":
        response.close()
        raise UpdateError(f"{url} redirected away from HTTPS.")
    return response


def fetch(url: str, limit: int) -> bytes:
    """Read a small file over HTTPS, at most `limit` bytes."""
    with open_url(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError(f"{url} is larger than expected.")
    return data


def fetch_releases(url: str, get: Fetch = fetch) -> list[Release]:
    try:
        data = json.loads(get(url, LIST_LIMIT))
    except ValueError as error:
        raise UpdateError("The release list is not in the expected format.") from error
    return parse_releases(data)


def check(
    url: str | None, current: str, prereleases: bool = False, get: Fetch = fetch
) -> Release | None:
    """The newest release after `current`, or None when this version is the newest."""
    if not url:
        raise UpdateError("No release address is set for the update check.")
    return newest(fetch_releases(url, get), current, prereleases)


def verified_checksums(
    release: Release, keys: Iterable[PublicKey] | None = None, get: Fetch = fetch
) -> dict[str, str]:
    """The checksums of a release, after the signature and its version are checked."""
    sums, signature = release.assets.get(SUMS), release.assets.get(SIGNATURE)
    if sums is None or signature is None:
        raise UpdateError(f"Release {release.tag} is not signed.")
    data = get(sums.url, SUMS_LIMIT)
    try:
        text = get(signature.url, SUMS_LIMIT).decode("utf-8")
        checksums = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UpdateError("The checksum file or its signature is not text.") from error
    comment = verify_signature(data, text, trusted_keys() if keys is None else keys)
    if comment_version(comment) != release.version:
        raise UpdateError(
            f"The checksum file is signed for another version ({comment!r}), "
            f"not for {release.version}."
        )
    return parse_checksums(checksums)


def download(
    release: Release,
    asset: Asset,
    folder: str | os.PathLike,
    keys: Iterable[PublicKey] | None = None,
    get: Fetch = fetch,
    stream: Callable[[str], object] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Download a file of the release into `folder` and check it against the signed
    checksums. The file appears under its own name only after the check; until then it is
    `<name>.part`. Return its path."""
    checksums = verified_checksums(release, keys, get)
    expected = checksums.get(asset.name)
    if expected is None:
        raise UpdateError(f"{asset.name} is not in the signed checksum file.")
    target = Path(folder) / asset.name
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    done = 0
    limit = asset.size if asset.size > 0 else None
    try:
        with (stream or open_url)(asset.url) as response, partial.open("wb") as out:
            while chunk := response.read(CHUNK):
                done += len(chunk)
                if limit is not None and done > limit:
                    raise UpdateError(f"{asset.name} is larger than the release says.")
                digest.update(chunk)
                out.write(chunk)
                if progress is not None:
                    progress(done, asset.size)
        if digest.hexdigest() != expected:
            raise UpdateError(f"{asset.name} does not match the signed checksum.")
        os.replace(partial, target)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Cannot save {asset.name}: {error}") from error
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return target


# --- settings --------------------------------------------------------------------------


class UpdateSettings:
    """Kept on this machine. The automatic check is off until the user turns it on."""

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else data_dir() / SETTINGS_FILE
        self.automatic = False
        self.prereleases = False
        self.last_check: datetime | None = None
        self.releases_url: str | None = None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # no settings yet, or unreadable: start again
        if not isinstance(data, dict):
            return
        self.automatic = data.get("automatic") is True
        self.prereleases = data.get("prereleases") is True
        if isinstance(data.get("releases_url"), str) and data["releases_url"]:
            self.releases_url = data["releases_url"]
        try:
            last = datetime.fromisoformat(data["last_check"])
        except (KeyError, TypeError, ValueError):
            return
        self.last_check = last if last.tzinfo else last.replace(tzinfo=UTC)

    def url(self) -> str | None:
        """The release list: the environment variable, then this file, then the default."""
        return os.environ.get(RELEASES_URL_ENV) or self.releases_url or DEFAULT_RELEASES_URL

    def due(self, now: datetime | None = None) -> bool:
        """Whether the automatic check runs now: on, and not in the last day."""
        if not self.automatic:
            return False
        now = now or datetime.now(UTC)
        return self.last_check is None or not (now - CHECK_INTERVAL < self.last_check <= now)

    def checked(self, now: datetime | None = None) -> None:
        self.last_check = now or datetime.now(UTC)
        self.save()

    def save(self) -> None:
        data: dict[str, object] = {"automatic": self.automatic, "prereleases": self.prereleases}
        if self.last_check is not None:
            data["last_check"] = self.last_check.isoformat()
        if self.releases_url:
            data["releases_url"] = self.releases_url
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
