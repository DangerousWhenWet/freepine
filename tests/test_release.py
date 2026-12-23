"""Issue #173: the steps of the release workflow in packaging/release.py."""

import datetime
import hashlib
import importlib.util
import json
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import freepine

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release", ROOT / "packaging" / "release.py")
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

TODAY = datetime.date(2027, 1, 15)


def test_package_version_is_the_one_in_the_package():
    assert release.package_version() == freepine.__version__


def test_tag_must_match_the_version():
    release.check_tag("v1.2.0rc1", "1.2.0rc1")
    with pytest.raises(release.ReleaseError, match=r"tag v1\.2\.0rc1"):
        release.check_tag("v1.2.0-rc1", "1.2.0rc1")
    with pytest.raises(release.ReleaseError):
        release.check_tag("1.2.0", "1.2.0")


@pytest.mark.parametrize(
    ("tag", "pre"),
    [
        ("v1.2.0", False),
        ("v10.0.12", False),
        ("v1.2.0rc1", True),
        ("v1.2.0b2", True),
        ("v0.1.0", True),
    ],
)
def test_prerelease(tag, pre):
    assert release.is_prerelease(tag) is pre


def test_a_plain_0x_release_needs_the_signing_key(tmp_path):
    """A pre-release by ADR-0051, but it must not go out without a signature."""
    today = release.datetime.date(2026, 12, 23)
    assert release.sign(tmp_path, "v0.1.0rc1", {}, today) is False
    with pytest.raises(release.ReleaseError, match="must be signed"):
        release.sign(tmp_path, "v0.1.0", {}, today)


def files(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    (folder / "b.whl").write_bytes(b"wheel")
    (folder / "a.AppImage").write_bytes(b"\x7fELF" * 1000)
    return folder


def test_checksums_have_the_format_of_sha256sum(tmp_path):
    folder = files(tmp_path)
    (folder / "SHA256SUMS.minisig").write_text("old")
    release.write_checksums(folder)
    release.write_checksums(folder)  # again: the old SHA256SUMS is not in it
    expected = "".join(
        f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
        for name in ("a.AppImage", "b.whl")
    )
    assert (folder / "SHA256SUMS").read_text() == expected
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=folder, check=True)


def test_checksums_of_an_empty_folder_fail(tmp_path):
    with pytest.raises(release.ReleaseError, match="No files"):
        release.write_checksums(tmp_path)


def test_without_a_key_only_a_prerelease_goes_on(tmp_path, capsys):
    folder = files(tmp_path)
    release.write_checksums(folder)
    assert release.sign(folder, "v1.0.0rc1", {}, TODAY) is False
    assert "not signed" in capsys.readouterr().err
    with pytest.raises(release.ReleaseError, match="must be signed"):
        release.sign(folder, "v1.0.0", {"MINISIGN_KEY": " "}, TODAY)
    assert not (folder / "SHA256SUMS.minisig").exists()


needs_minisign = pytest.mark.skipif(not shutil.which("minisign"), reason="needs minisign")


def make_key(tmp_path, password):
    """A throwaway key, as in docs/release-keys.md."""
    secret, public = tmp_path / "test.key", tmp_path / "test.pub"
    subprocess.run(
        ["minisign", "-G", "-p", public, "-s", secret],
        input=f"{password}\n{password}\n",
        capture_output=True,
        text=True,
        check=True,
    )
    return secret.read_text(), public


@needs_minisign
def test_sign_with_a_key_and_passphrase(tmp_path):
    folder = files(tmp_path)
    release.write_checksums(folder)
    key, public = make_key(tmp_path, "correct horse battery staple")
    env = {"MINISIGN_KEY": key, "MINISIGN_PASSWORD": "correct horse battery staple"}
    assert release.sign(folder, "v1.0.0", env, TODAY) is True
    result = subprocess.run(
        ["minisign", "-V", "-p", public, "-m", folder / "SHA256SUMS"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Trusted comment: Freepine 1.0.0 2027-01-15" in result.stdout


@needs_minisign
def test_sign_with_a_wrong_passphrase_fails(tmp_path):
    folder = files(tmp_path)
    release.write_checksums(folder)
    key, _ = make_key(tmp_path, "right")
    with pytest.raises(release.ReleaseError, match="minisign -S failed"):
        release.sign(folder, "v1.0.0", {"MINISIGN_KEY": key, "MINISIGN_PASSWORD": "wrong"}, TODAY)
    assert not (folder / "SHA256SUMS.minisig").exists()


class FakeGitea:
    """An HTTP server with the release endpoints of the Gitea API. It records requests."""

    def __init__(self, releases, get_status=200, tls=None):
        self.releases = releases
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, data=None):
                body = json.dumps(data).encode() if data is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def record(self):
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                fake.requests.append((self.command, self.path, dict(self.headers), body))
                return body

            def do_GET(self):
                self.record()
                self.answer(get_status, fake.releases if get_status == 200 else {"message": "no"})

            def do_DELETE(self):
                self.record()
                self.answer(204)

            def do_POST(self):
                self.record()
                self.answer(201, {"id": 9})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        if tls:
            self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        scheme = "https" if tls else "http"
        self.url = f"{scheme}://localhost:{self.server.server_address[1]}/"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_gitea():
    servers = []

    def start(releases, get_status=200, tls=None):
        servers.append(FakeGitea(releases, get_status, tls))
        return servers[-1]

    yield start
    for server in servers:
        server.close()


def test_draft_replaces_an_earlier_draft_and_uploads_every_file(tmp_path, fake_gitea):
    gitea = fake_gitea(
        [
            {"id": 7, "tag_name": "v1.0.0rc1", "draft": True},
            {"id": 3, "tag_name": "v0.9.0", "draft": False},
        ]
    )
    folder = files(tmp_path)
    release.write_checksums(folder)
    api = release.Gitea(gitea.url, "owner/freepine", "secret-token")
    assert release.draft(folder, "v1.0.0rc1", api) == 9

    calls = [(method, path) for method, path, _, _ in gitea.requests]
    base = "/api/v1/repos/owner/freepine"
    assert calls == [
        ("GET", f"{base}/releases?limit=50"),
        ("DELETE", f"{base}/releases/7"),
        ("POST", f"{base}/releases"),
        ("POST", f"{base}/releases/9/assets?name=SHA256SUMS"),
        ("POST", f"{base}/releases/9/assets?name=a.AppImage"),
        ("POST", f"{base}/releases/9/assets?name=b.whl"),
    ]
    assert all(h["Authorization"] == "token secret-token" for _, _, h, _ in gitea.requests)
    created = json.loads(gitea.requests[2][3])
    assert created["tag_name"] == "v1.0.0rc1"
    assert created["name"] == "Freepine 1.0.0rc1"
    assert created["draft"] is True
    assert created["prerelease"] is True
    assert "SHA256SUMS is not signed" in created["body"]

    _, _, headers, body = gitea.requests[4]
    boundary = headers["Content-Type"].split("boundary=")[1]
    assert body.startswith(f"--{boundary}\r\n".encode())
    assert b'name="attachment"; filename="a.AppImage"' in body
    assert b"\r\n\r\n" + (folder / "a.AppImage").read_bytes() + b"\r\n" in body
    assert body.endswith(f"\r\n--{boundary}--\r\n".encode())


def test_draft_of_a_signed_release(tmp_path, fake_gitea):
    gitea = fake_gitea([])
    folder = files(tmp_path)
    release.write_checksums(folder)
    (folder / "SHA256SUMS.minisig").write_text("signature")
    release.draft(folder, "v1.0.0", release.Gitea(gitea.url, "o/r", "t"))
    created = json.loads(gitea.requests[1][3])
    assert created["prerelease"] is False
    assert "not signed" not in created["body"]
    assert any(path.endswith("name=SHA256SUMS.minisig") for _, path, _, _ in gitea.requests)


def test_draft_stops_at_a_published_release(tmp_path, fake_gitea):
    gitea = fake_gitea([{"id": 4, "tag_name": "v1.0.0", "draft": False}])
    folder = files(tmp_path)
    with pytest.raises(release.ReleaseError, match="already has a published release"):
        release.draft(folder, "v1.0.0", release.Gitea(gitea.url, "o/r", "t"))
    assert [method for method, *_ in gitea.requests] == ["GET"]


def test_api_errors_name_the_request(tmp_path, fake_gitea):
    gitea = fake_gitea([], get_status=401)
    with pytest.raises(release.ReleaseError, match=r"GET /releases\?limit=50: HTTP 401 .*no"):
        release.draft(files(tmp_path), "v1.0.0", release.Gitea(gitea.url, "o/r", "t"))


def make_ca_and_server_cert(folder, ca_name, host):
    """A CA whose Basic Constraints are not marked critical, as some private CAs have, and
    a server certificate from it."""
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def name(text):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])

    now = datetime.datetime.now(datetime.UTC)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = (
        x509.CertificateBuilder()
        .subject_name(name(ca_name))
        .issuer_name(name(ca_name))
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)
        .sign(ca_key, hashes.SHA256())
    )  # fmt: skip
    cert = (
        x509.CertificateBuilder()
        .subject_name(name(host))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    (folder / "ca.pem").write_bytes(ca.public_bytes(pem))
    (folder / "server.pem").write_bytes(
        cert.public_bytes(pem)
        + key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(folder / "server.pem")
    return str(folder / "ca.pem"), server


def test_tls_accepts_a_ca_without_critical_basic_constraints(tmp_path, fake_gitea):
    """Issue #178: Python 3.13 refuses such a CA by default; the release upload must not."""
    cafile, server = make_ca_and_server_cert(tmp_path, "Test Root CA", "localhost")
    gitea = fake_gitea([], tls=server)
    if ssl.create_default_context().verify_flags & ssl.VERIFY_X509_STRICT:
        strict = release.Gitea(gitea.url, "o/r", "t", ssl.create_default_context(cafile=cafile))
        with pytest.raises(OSError, match="not marked critical"):
            strict.releases()
    assert release.Gitea(gitea.url, "o/r", "t", release.tls_context(cafile)).releases() == []


def test_tls_still_checks_the_chain_and_the_host_name(tmp_path, fake_gitea):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, server = make_ca_and_server_cert(tmp_path / "a", "Test Root CA", "localhost")
    other_ca, _ = make_ca_and_server_cert(tmp_path / "b", "Other CA", "localhost")
    gitea = fake_gitea([], tls=server)
    with pytest.raises(OSError, match="CERTIFICATE_VERIFY_FAILED"):
        release.Gitea(gitea.url, "o/r", "t", release.tls_context(other_ca)).releases()

    (tmp_path / "c").mkdir()
    cafile, wrong_host = make_ca_and_server_cert(tmp_path / "c", "Test Root CA", "example.org")
    gitea = fake_gitea([], tls=wrong_host)
    with pytest.raises(OSError, match="mismatch"):
        release.Gitea(gitea.url, "o/r", "t", release.tls_context(cafile)).releases()
