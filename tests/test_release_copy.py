"""#184: `packaging/release.py copy` copies a published Gitea release to GitHub."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from freepine import updates

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_copy", ROOT / "packaging" / "release.py")
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

TAG = "v0.1.0rc1"
COMMIT = "a" * 40
FILES = {"Freepine-0.1.0rc1-setup.exe": b"MZ" * 5000, "freepine-0.1.0rc1.tar.gz": b"sdist"}


class FakeHosts:
    """Gitea under /gitea and GitHub under /github, on one HTTP server."""

    def __init__(self):
        self.files = dict(FILES)
        self.notes = "First release candidate."
        self.draft = False
        self.tags = [COMMIT]  # what GitHub answers for the tag; the last one stays
        self.github_releases = []
        self.calls = []  # what changed GitHub, in order
        self.uploaded = {}
        self.tokens = {"gitea": set(), "github": set()}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, data=None, raw=None):
                body = raw if raw is not None else json.dumps(data).encode() if data else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                host = self.path.split("/")[1]
                fake.tokens[host].add(self.headers["Authorization"])
                status, data, raw = getattr(fake, host)(self.command, self.path, body)
                self.answer(status, data, raw)

            do_GET = do_POST = do_PATCH = do_DELETE = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def gitea(self, method, path, body):
        if path.endswith(f"/releases/tags/{TAG}"):
            assets = [
                {"name": n, "browser_download_url": f"{self.url}/gitea/files/{n}"}
                for n in self.files
            ]
            data = {"name": "Freepine 0.1.0rc1", "body": self.notes, "draft": self.draft}
            return 200, data | {"assets": assets}, None
        if path.endswith(f"/tags/{TAG}"):
            return 200, {"commit": {"sha": COMMIT}}, None
        return 200, None, self.files[path.rsplit("/", 1)[1]]

    def github(self, method, path, body):
        if "/commits/" in path:
            if not path.endswith(f"/commits/refs/tags/{TAG}"):  # as GitHub: no short form
                return 422, {"message": "No commit found"}, None
            sha = self.tags.pop(0) if len(self.tags) > 1 else self.tags[0]
            return (200, {"sha": sha}, None) if sha else (422, {"message": "No commit"}, None)
        if method == "GET":
            return 200, self.github_releases, b"[]" if not self.github_releases else None
        if "/upload" in path:
            name = path.split("name=")[1]
            self.calls.append(("upload", name))
            self.uploaded[name] = body
            return 201, {"size": len(body)}, None
        self.calls.append((method, json.loads(body) if body else path.rsplit("/", 1)[1]))
        if method == "DELETE":
            return 204, None, None
        upload = f"{self.url}/github/upload{{?name,label}}"
        return 201, {"id": 5, "upload_url": upload, "html_url": "https://example.org/r"}, None

    def copy(self, keys):
        gitea = release.Gitea(f"{self.url}/gitea", "me/freepine", "gitea-token")
        github = release.GitHub("public/freepine", "github-token", f"{self.url}/github")
        release.copy(TAG, gitea, github, keys, pause=0)


@pytest.fixture
def hosts(monkeypatch):
    """Signed files. The signature itself is checked with minisign in its own test."""
    fake = FakeHosts()
    lines = [f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in FILES.items()]
    fake.files["SHA256SUMS"] = "".join(lines).encode()
    fake.files["SHA256SUMS.minisig"] = b"trusted comment: Freepine 0.1.0rc1 2026-12-21\n"
    monkeypatch.setattr(release, "run_minisign", lambda args, stdin: "")
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def test_a_release_is_copied_and_published_after_the_last_upload(hosts):
    hosts.tags = [None, None, COMMIT]  # the mirror is a little late
    hosts.github_releases = [
        {"id": 3, "tag_name": TAG, "draft": True},  # from a run that failed
        {"id": 2, "tag_name": "v0.0.9", "draft": False},
    ]
    hosts.copy(["key"])
    assert hosts.uploaded == hosts.files
    assert hosts.calls[0] == ("DELETE", "3")
    assert hosts.calls[1] == (
        "POST",
        {
            "tag_name": TAG,
            "name": "Freepine 0.1.0rc1",
            "body": "First release candidate.",
            "draft": True,
            "prerelease": True,
        },
    )
    assert hosts.calls[-1] == ("PATCH", {"draft": False})
    assert [c[0] for c in hosts.calls[2:-1]] == ["upload"] * 4
    # each token goes only to its own server
    assert hosts.tokens == {"gitea": {"token gitea-token"}, "github": {"Bearer github-token"}}


def change(**values):
    return lambda hosts: [setattr(hosts, k, v) for k, v in values.items()]


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (lambda h: h.files.pop("SHA256SUMS.minisig"), "is not signed"),
        (lambda h: h.files.update({"extra.txt": b"x"}), "extra.txt"),
        (lambda h: h.files.pop("freepine-0.1.0rc1.tar.gz"), "freepine-0.1.0rc1.tar.gz"),
        (lambda h: h.files.update({"freepine-0.1.0rc1.tar.gz": b"bad"}), "does not match"),
        (
            lambda h: h.files.update({"SHA256SUMS.minisig": b"trusted comment: Freepine 0.1.0 x"}),
            "another version",
        ),
        (change(draft=True), "still a draft"),
        (change(notes=release.DRAFT_NOTES), "Write the release notes"),
        (change(notes=""), "Write the release notes"),
        (change(notes="See http://127.0.0.1/issue"), "name the Gitea server"),
        (change(tags=["b" * 40]), "another commit"),
        (change(tags=[None]), "Synchronize the mirror"),
    ],
)
def test_nothing_reaches_github_when_a_check_fails(hosts, spoil, message):
    spoil(hosts)
    with pytest.raises(release.ReleaseError, match=message):
        hosts.copy(["key"])
    assert hosts.calls == []


def test_a_release_that_github_has_stays_as_it_is(hosts, capsys):
    """Gitea starts the workflow for each edit of the release, too."""
    hosts.github_releases = [{"id": 1, "tag_name": TAG, "draft": False}]
    hosts.notes = "Corrected notes."
    hosts.copy(["key"])
    assert hosts.calls == []
    assert "already has v0.1.0rc1" in capsys.readouterr().out


def test_a_file_on_another_server_gets_no_token(tmp_path):
    gitea = release.Gitea("https://git.example.org", "me/freepine", "secret")
    with pytest.raises(release.ReleaseError, match="not on the Gitea server"):
        gitea.download("https://git.example.org.evil.example/f", tmp_path / "f")


def test_the_keys_are_the_ones_of_the_update_check():
    assert release.app_keys() == list(updates.TRUSTED_KEYS)


@pytest.mark.skipif(not shutil.which("minisign"), reason="needs minisign")
def test_the_signature_must_be_from_a_trusted_key(tmp_path):
    secret, public = tmp_path / "test.key", tmp_path / "test.pub"
    subprocess.run(
        ["minisign", "-G", "-p", public, "-s", secret],
        input="pass\npass\n",
        capture_output=True,
        text=True,
        check=True,
    )
    folder = tmp_path / "files"
    folder.mkdir()
    for name, data in FILES.items():
        (folder / name).write_bytes(data)
    release.write_checksums(folder)
    env = {"MINISIGN_KEY": secret.read_text(), "MINISIGN_PASSWORD": "pass"}
    release.sign(folder, TAG, env, release.datetime.date(2026, 12, 21))
    key = public.read_text().splitlines()[1]
    release.check_files(folder, TAG, [updates.TRUSTED_KEYS[0], key])  # the second one fits
    with pytest.raises(release.ReleaseError, match="No trusted key"):
        release.check_files(folder, TAG, release.app_keys())
