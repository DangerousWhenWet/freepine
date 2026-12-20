"""Issue #229: only OpenLabel's own window may use its local UI server."""

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from open_label import local_access
from open_label.local_access import COOKIE, LocalAccess

PORT = 8123
TOKEN = "secret-token"
HOST = f"127.0.0.1:{PORT}"


def call(scope_type="http", path="/", query="", host=HOST, method="GET", **headers):
    """Run the middleware on one request. Return (reached the app, messages sent)."""
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request"}

    raw = [(b"host", host.encode())] if host else []
    raw += [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    scope = {
        "type": scope_type,
        "path": path,
        "query_string": query.encode(),
        "headers": raw,
        "method": method,
    }
    asyncio.run(LocalAccess(app, TOKEN, PORT)(scope, receive, send))
    return bool(reached), sent


def status(sent):
    return sent[0].get("status") if sent else None


def header(sent, name):
    return dict(sent[0]["headers"]).get(name.encode(), b"").decode()


def test_the_token_sets_a_cookie_and_leaves_the_address():
    reached, sent = call(query=f"token={TOKEN}&record=3")
    assert not reached
    assert status(sent) == 303
    assert header(sent, "location") == "/?record=3"
    cookie = header(sent, "set-cookie")
    assert cookie.startswith(f"{COOKIE}={TOKEN};")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_the_cookie_lets_requests_through():
    reached, sent = call(path="/_nicegui/x.js", cookie=f"other=1; {COOKIE}={TOKEN}")
    assert reached and sent == []


@pytest.mark.parametrize(
    ("query", "headers"),
    [
        ("", {}),  # nothing
        ("token=wrong", {}),
        ("", {"cookie": f"{COOKIE}=wrong"}),
        ("", {"cookie": "malformed;;=="}),
    ],
)
def test_requests_without_the_token_are_refused(query, headers):
    reached, sent = call(query=query, **headers)
    assert not reached and status(sent) == 403


def test_the_token_is_not_accepted_in_a_post():
    reached, sent = call(query=f"token={TOKEN}", method="POST")
    assert not reached and status(sent) == 403


@pytest.mark.parametrize("host", ["evil.example:8123", "127.0.0.1:9999", "127.0.0.1", ""])
def test_another_host_name_is_refused_even_with_the_cookie(host):
    """DNS rebinding: the page reached the server under its own host name."""
    reached, sent = call(host=host, cookie=f"{COOKIE}={TOKEN}")
    assert not reached and status(sent) == 403


@pytest.mark.parametrize("host", ["localhost:8123", "[::1]:8123"])
def test_other_loopback_names_are_accepted(host):
    reached, _ = call(host=host, cookie=f"{COOKIE}={TOKEN}")
    assert reached


def test_a_foreign_origin_is_refused_even_with_the_cookie():
    reached, sent = call(origin="http://evil.example", cookie=f"{COOKIE}={TOKEN}")
    assert not reached and status(sent) == 403
    reached, _ = call(origin=f"http://{HOST}", cookie=f"{COOKIE}={TOKEN}")
    assert reached


def test_websockets_need_the_cookie():
    reached, sent = call("websocket", path="/_nicegui_ws/socket.io/")
    assert not reached and sent == [{"type": "websocket.close", "code": 1008}]
    reached, _ = call(
        "websocket",
        path="/_nicegui_ws/socket.io/",
        cookie=f"{COOKIE}={TOKEN}",
        origin=f"http://{HOST}",
    )
    assert reached


def test_lifespan_events_pass():
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["type"])

    asyncio.run(LocalAccess(app, TOKEN, PORT)({"type": "lifespan"}, None, None))
    assert reached == ["lifespan"]


def test_protect_limits_socket_io_to_the_app_origin():
    added = []
    fastapi = SimpleNamespace(add_middleware=lambda cls, **kw: added.append((cls, kw)))
    sio = SimpleNamespace(eio=SimpleNamespace(cors_allowed_origins="*"))
    local_access.protect(fastapi, sio, PORT, TOKEN)
    assert added == [(LocalAccess, {"token": TOKEN, "port": PORT})]
    assert sio.eio.cors_allowed_origins == [
        f"http://127.0.0.1:{PORT}",
        f"http://localhost:{PORT}",
        f"http://[::1]:{PORT}",
    ]


def test_each_launch_has_its_own_token(monkeypatch):
    monkeypatch.delenv(local_access.TOKEN_ENV, raising=False)
    assert local_access.new_token() != local_access.new_token()
    assert len(local_access.new_token()) >= 40


# --- the real server ---------------------------------------------------------------------


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, **headers):
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=5) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def test_the_running_app_refuses_other_pages(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env |= {"OPEN_LABEL_DATA_DIR": str(tmp_path), "OPEN_LABEL_UI_TOKEN": TOKEN}
    example = Path(__file__).parent.parent / "examples" / "part-label.olabel"
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "open_label",
            "--browser",
            "--no-show",
            "--port",
            str(port),
            str(example),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(base, timeout=1)
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(0.1)
        assert request(base + "/")[0] == 403
        assert request(base + "/", Host=f"evil.example:{port}")[0] == 403
        code, headers, _ = request(f"{base}/?token={TOKEN}")
        assert code == 303
        cookie = headers["set-cookie"].split(";")[0]
        code, _, page = request(base + "/", Cookie=cookie)
        assert code == 200 and b"<html" in page.lower()
        assert request(base + "/", Cookie=cookie, Host=f"evil.example:{port}")[0] == 403
        socket_io = f"{base}/_nicegui_ws/socket.io/?EIO=4&transport=polling"
        assert request(socket_io, Cookie=cookie, Origin="http://evil.example")[0] == 403
    finally:
        server.terminate()
        out, _ = server.communicate(timeout=10)
    assert f"{base}/?token={TOKEN}" in out  # browser mode prints the address with the token
