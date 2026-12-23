"""Issue #156: the update check finds a newer release, checks the signed checksum file and
downloads the package. No network: a fake server answers the requests."""

import base64
import hashlib
import io
import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from packaging.version import Version

from freepine import updates
from freepine.updates import UpdateError, UpdateSettings

LIST = "https://releases.test/api/releases"


class Key:
    """A minisign key pair made for one test."""

    def __init__(self, key_id: bytes = b"\x01\x02\x03\x04\x05\x06\x07\x08"):
        self.key_id = key_id
        self.private = Ed25519PrivateKey.generate()
        raw = self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.line = base64.b64encode(b"Ed" + key_id + raw).decode()
        self.public = updates.public_key(self.line)

    def sign(self, data: bytes, comment: str, prehash: bool = True) -> str:
        message = hashlib.blake2b(data, digest_size=64).digest() if prehash else data
        value = self.private.sign(message)
        algorithm = b"ED" if prehash else b"Ed"
        global_signature = self.private.sign(value + comment.encode())
        return (
            "untrusted comment: signature from minisign secret key\n"
            + base64.b64encode(algorithm + self.key_id + value).decode()
            + f"\ntrusted comment: {comment}\n"
            + base64.b64encode(global_signature).decode()
            + "\n"
        )


class Server:
    """Answers URLs from a dictionary, like `updates.fetch` and `updates.open_url`."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.requests: list[str] = []

    def get(self, url: str, limit: int) -> bytes:
        self.requests.append(url)
        data = self.files[url]
        if len(data) > limit:
            raise UpdateError("too large")
        return data

    def stream(self, url: str):
        self.requests.append(url)
        return io.BytesIO(self.files[url])


def release_json(version: str, files: dict[str, bytes], **extra) -> dict:
    base = f"https://releases.test/download/v{version}"
    return {
        "tag_name": f"v{version}",
        "body": f"Notes for {version}",
        "html_url": f"https://releases.test/v{version}",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": n, "browser_download_url": f"{base}/{n}", "size": len(d)}
            for n, d in files.items()
        ],
    } | extra


def publish(server: Server, key: Key, version: str, comment: str | None = None, **extra):
    """Put a signed release with an AppImage and an installer on the server."""
    packages = {
        f"Freepine-{version}-x86_64.AppImage": b"appimage " + version.encode(),
        f"Freepine-{version}-setup.exe": b"setup " + version.encode(),
    }
    sums = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in packages.items())
    files = packages | {
        "SHA256SUMS": sums.encode(),
        "SHA256SUMS.minisig": key.sign(
            sums.encode(), comment or f"Freepine {version} 2027-01-15"
        ).encode(),
    }
    item = release_json(version, files, **extra)
    for asset in item["assets"]:
        server.files[asset["browser_download_url"]] = files[asset["name"]]
    return item


# --- signatures -------------------------------------------------------------------------


def test_the_built_in_keys_are_the_documented_keys():
    keys = updates.trusted_keys()
    assert [k.key_id.hex().upper() for k in keys] == ["57662A502CDC895A", "5259EE5017FC5E59"]
    # minisign prints the key ID in little-endian order
    assert [k.key_id[::-1].hex().upper() for k in keys] == [
        "5A89DC2C502A6657",
        "595EFC1750EE5952",
    ]


def test_the_signed_release_checks_with_the_built_in_keys():
    """The checksum file and signature of v0.1.0rc1 (2026-12-21), signed with key 1 in CI by
    the minisign program."""
    folder = Path(__file__).parent / "fixtures" / "release-0.1.0rc1"
    data = (folder / "SHA256SUMS").read_bytes()
    signature = (folder / "SHA256SUMS.minisig").read_text()
    comment = updates.verify_signature(data, signature, updates.trusted_keys())
    assert comment == "Freepine 0.1.0rc1 2026-12-21"
    assert updates.comment_version(comment) == Version("0.1.0rc1")
    assert "Freepine-0.1.0rc1-x86_64.AppImage" in updates.parse_checksums(data.decode())
    with pytest.raises(UpdateError, match="not valid"):
        updates.verify_signature(data + b"\n", signature, updates.trusted_keys())


@pytest.mark.parametrize("prehash", [True, False])
def test_a_valid_signature_returns_the_trusted_comment(prehash):
    key = Key()
    signature = key.sign(b"data", "Freepine 1.2.0 2027-01-15", prehash)
    assert updates.verify_signature(b"data", signature, [key.public]) == (
        "Freepine 1.2.0 2027-01-15"
    )


def test_changed_data_is_refused():
    key = Key()
    signature = key.sign(b"data", "Freepine 1.2.0 2027-01-15")
    with pytest.raises(UpdateError, match="not valid"):
        updates.verify_signature(b"date", signature, [key.public])


def test_a_changed_trusted_comment_is_refused():
    key = Key()
    signature = key.sign(b"data", "Freepine 1.2.0 2027-01-15")
    changed = signature.replace("1.2.0", "9.9.9")
    with pytest.raises(UpdateError, match="not valid"):
        updates.verify_signature(b"data", changed, [key.public])


def test_an_unknown_key_is_refused():
    signer, other = Key(b"AAAAAAAA"), Key(b"BBBBBBBB")
    signature = signer.sign(b"data", "Freepine 1.2.0 2027-01-15")
    with pytest.raises(UpdateError, match="does not trust"):
        updates.verify_signature(b"data", signature, [other.public])


def test_a_key_with_a_known_id_but_other_bytes_is_refused():
    signer, impostor = Key(), Key()  # same key ID
    signature = impostor.sign(b"data", "Freepine 1.2.0 2027-01-15")
    with pytest.raises(UpdateError, match="not valid"):
        updates.verify_signature(b"data", signature, [signer.public])


@pytest.mark.parametrize(
    "text", ["", "not a signature", "untrusted comment: x\n!!!\ntrusted comment: y\n!!!\n"]
)
def test_a_damaged_signature_file_is_refused(text):
    with pytest.raises(UpdateError, match="minisign format"):
        updates.verify_signature(b"data", text, [Key().public])


@pytest.mark.skipif(shutil.which("minisign") is None, reason="minisign is not installed")
def test_a_signature_from_the_minisign_program_is_accepted(tmp_path):
    secret, public, data = tmp_path / "k.key", tmp_path / "k.pub", tmp_path / "SHA256SUMS"
    subprocess.run(
        ["minisign", "-G", "-W", "-s", secret, "-p", public], check=True, capture_output=True
    )
    data.write_bytes(b"0" * 64 + b"  Freepine-1.2.0-x86_64.AppImage\n")
    comment = "Freepine 1.2.0 2027-01-15"
    subprocess.run(
        ["minisign", "-S", "-s", secret, "-m", data, "-t", comment],
        check=True,
        capture_output=True,
    )
    key = updates.public_key(public.read_text().splitlines()[1])
    signature = (tmp_path / "SHA256SUMS.minisig").read_text()
    assert updates.verify_signature(data.read_bytes(), signature, [key]) == comment


def test_checksums_in_sha256sum_format():
    digest = "a" * 64
    assert updates.parse_checksums(f"{digest}  a.zip\n{digest.upper()} *b c.exe\n") == {
        "a.zip": digest,
        "b c.exe": digest,
    }
    with pytest.raises(UpdateError):
        updates.parse_checksums("abc  a.zip\n")


# --- releases ---------------------------------------------------------------------------


def test_the_newest_release_after_the_current_version():
    server, key = Server(), Key()
    server.files[LIST] = json.dumps(
        [
            publish(server, key, "1.1.0"),
            publish(server, key, "1.3.0", draft=True),
            publish(server, key, "1.2.0rc1", prerelease=True),
            publish(server, key, "1.0.0"),
            {"tag_name": "nightly", "assets": []},
        ]
    ).encode()
    found = updates.check(LIST, "1.0.0", get=server.get)
    assert found.version == Version("1.1.0")
    assert found.notes == "Notes for 1.1.0"
    assert found.page == "https://releases.test/v1.1.0"
    assert updates.check(LIST, "1.0.0", prereleases=True, get=server.get).tag == "v1.2.0rc1"
    # a pre-release user is offered pre-releases
    assert updates.check(LIST, "1.1.0rc2", get=server.get).tag == "v1.2.0rc1"
    assert updates.check(LIST, "1.1.0", get=server.get) is None


def test_a_0x_version_is_offered_plain_0x_versions_without_prereleases():
    """ADR-0051: 0.x releases are published as pre-releases."""
    server, key = Server(), Key()
    listed = [
        publish(server, key, "0.1.0", prerelease=True),
        publish(server, key, "0.3.0rc1", prerelease=True),
    ]
    server.files[LIST] = json.dumps(listed).encode()
    assert updates.check(LIST, "0.1.0", get=server.get) is None
    assert updates.check(LIST, "0.1.0rc2", get=server.get).tag == "v0.3.0rc1"
    listed.append(publish(server, key, "0.2.0", prerelease=True))
    server.files[LIST] = json.dumps(listed).encode()
    assert updates.check(LIST, "0.1.0", get=server.get).tag == "v0.2.0"
    assert updates.check(LIST, "0.1.0", prereleases=True, get=server.get).tag == "v0.3.0rc1"
    listed.append(publish(server, key, "1.0.0"))
    server.files[LIST] = json.dumps(listed).encode()
    assert updates.check(LIST, "0.1.0", get=server.get).tag == "v1.0.0"


def test_no_release_address():
    with pytest.raises(UpdateError, match="No release address"):
        updates.check(None, "1.0.0")


def test_a_release_list_that_is_not_json():
    server = Server()
    server.files[LIST] = b"<html>"
    with pytest.raises(UpdateError, match="expected format"):
        updates.check(LIST, "1.0.0", get=server.get)


def test_the_package_for_each_platform():
    release = updates.parse_releases([publish(Server(), Key(), "1.1.0")])[0]
    assert release.package("linux").name == "Freepine-1.1.0-x86_64.AppImage"
    assert release.package("win32").name == "Freepine-1.1.0-setup.exe"
    assert release.package("darwin") is None


def test_only_https(monkeypatch):
    with pytest.raises(UpdateError, match="HTTPS"):
        updates.fetch("http://releases.test/api/releases", 100)


# --- download ---------------------------------------------------------------------------


def download(server, key, item, tmp_path, platform="linux", **kwargs):
    release = updates.parse_releases([item])[0]
    return updates.download(
        release,
        release.package(platform),
        tmp_path,
        keys=[key.public],
        get=server.get,
        stream=server.stream,
        **kwargs,
    )


def test_download_checks_the_signed_checksum(tmp_path):
    server, key = Server(), Key()
    item = publish(server, key, "1.1.0")
    seen = []
    path = download(server, key, item, tmp_path, progress=lambda d, t: seen.append((d, t)))
    assert path == tmp_path / "Freepine-1.1.0-x86_64.AppImage"
    assert path.read_bytes() == b"appimage 1.1.0"
    assert seen[-1] == (14, 14)
    assert list(tmp_path.iterdir()) == [path]


def test_a_changed_package_is_removed(tmp_path):
    server, key = Server(), Key()
    item = publish(server, key, "1.1.0")
    url = item["assets"][0]["browser_download_url"]
    server.files[url] = b"appimage 6.6.6"  # same size, other content
    with pytest.raises(UpdateError, match="does not match"):
        download(server, key, item, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_package_larger_than_listed_is_refused(tmp_path):
    server, key = Server(), Key()
    item = publish(server, key, "1.1.0")
    server.files[item["assets"][0]["browser_download_url"]] += b"more"
    with pytest.raises(UpdateError, match="larger"):
        download(server, key, item, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_an_old_signed_release_cannot_pose_as_a_new_one(tmp_path):
    """ADR-0033: the trusted comment must name the offered version."""
    server, key = Server(), Key()
    item = publish(server, key, "2.0.0", comment="Freepine 1.0.0 2026-01-01")
    with pytest.raises(UpdateError, match="another version"):
        download(server, key, item, tmp_path)


def test_an_unsigned_release_is_refused(tmp_path):
    server, key = Server(), Key()
    item = publish(server, key, "1.1.0")
    item["assets"] = [a for a in item["assets"] if a["name"] != "SHA256SUMS.minisig"]
    with pytest.raises(UpdateError, match="not signed"):
        download(server, key, item, tmp_path)


def test_a_release_signed_by_an_untrusted_key_is_refused(tmp_path):
    server, signer = Server(), Key(b"AAAAAAAA")
    item = publish(server, signer, "1.1.0")
    with pytest.raises(UpdateError, match="does not trust"):
        download(server, Key(b"BBBBBBBB"), item, tmp_path)


# --- settings ---------------------------------------------------------------------------


def test_the_automatic_check_is_off_by_default(tmp_path):
    settings = UpdateSettings(tmp_path / "s.json")
    assert not settings.automatic
    assert not settings.due()


def test_the_automatic_check_runs_once_a_day(tmp_path):
    now = datetime(2027, 1, 15, 12, tzinfo=UTC)
    settings = UpdateSettings(tmp_path / "s.json")
    settings.automatic = True
    assert settings.due(now)
    settings.checked(now)
    again = UpdateSettings(tmp_path / "s.json")
    assert again.automatic
    assert again.last_check == now
    assert not again.due(now + timedelta(hours=23))
    assert again.due(now + timedelta(hours=25))
    assert again.due(now - timedelta(days=3))  # the clock went back


def test_the_release_address_can_be_set(tmp_path, monkeypatch):
    monkeypatch.delenv(updates.RELEASES_URL_ENV, raising=False)
    settings = UpdateSettings(tmp_path / "s.json")
    assert settings.url() == updates.DEFAULT_RELEASES_URL
    settings.releases_url = "https://releases.test/a"
    settings.save()
    assert UpdateSettings(tmp_path / "s.json").url() == "https://releases.test/a"
    monkeypatch.setenv(updates.RELEASES_URL_ENV, "https://releases.test/b")
    assert UpdateSettings(tmp_path / "s.json").url() == "https://releases.test/b"


@pytest.mark.parametrize("text", ["", "[]", '{"automatic": "yes", "last_check": 5}'])
def test_damaged_settings_are_ignored(tmp_path, text):
    path = tmp_path / "s.json"
    path.write_text(text)
    settings = UpdateSettings(path)
    assert not settings.automatic
    assert settings.last_check is None
