"""Only OpenLabel's own window may use its local UI server (#229).

The editor runs as a web page served on 127.0.0.1. Without checks, any local program, and
any web page in the user's browser through DNS rebinding, could read the page (with label
data) and send UI events. So:

- Each launch makes a random token. The window opens `/?token=…`. The server answers with an
  HttpOnly, SameSite=Strict cookie and a redirect, so the token leaves the address bar.
- Every HTTP request and every websocket needs that cookie.
- The Host header must name the server's own loopback address and port. A page that reached
  the server through DNS rebinding sends its own host name, and is refused.
- Socket.IO accepts only the server's own origin.
"""

from __future__ import annotations

import hmac
import os
import secrets
from collections.abc import Awaitable, Callable, MutableMapping
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import parse_qsl, urlencode

TOKEN_ENV = "OPEN_LABEL_UI_TOKEN"  # tests fix the token; normally it is random
COOKIE = "open_label_token"
LOOPBACK = ("127.0.0.1", "localhost", "[::1]")

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def new_token() -> str:
    return os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(32)


def allowed_hosts(port: int) -> set[str]:
    return {f"{host}:{port}" for host in LOOPBACK}


def origins(port: int) -> list[str]:
    return [f"http://{host}:{port}" for host in LOOPBACK]


def start_url(port: int, token: str) -> str:
    return f"http://127.0.0.1:{port}/?{urlencode({'token': token})}"


class LocalAccess:
    """ASGI middleware: refuse requests that do not come from OpenLabel's window."""

    def __init__(self, app: ASGIApp, token: str, port: int) -> None:
        self.app = app
        self.token = token
        self.hosts = allowed_hosts(port)
        self.origins = set(origins(port))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)  # lifespan
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if headers.get("host") not in self.hosts:
            await self.refuse(scope, send, "This address is not OpenLabel's own.")
            return
        origin = headers.get("origin")
        if origin is not None and origin not in self.origins:
            await self.refuse(scope, send, "Requests from other web pages are refused.")
            return
        if self.has_cookie(headers.get("cookie", "")):
            await self.app(scope, receive, send)
            return
        query = dict(parse_qsl(scope.get("query_string", b"").decode("latin-1")))
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and self.matches(query.get("token"))
        ):
            await self.enter(scope, query, send)
            return
        await self.refuse(scope, send, "Open OpenLabel from its own window.")

    def matches(self, value: str | None) -> bool:
        return value is not None and hmac.compare_digest(value.encode(), self.token.encode())

    def has_cookie(self, header: str) -> bool:
        cookie = SimpleCookie()
        try:
            cookie.load(header)
        except Exception:  # a malformed header: no cookie
            return False
        morsel = cookie.get(COOKIE)
        return morsel is not None and self.matches(morsel.value)

    async def enter(self, scope: Scope, query: dict[str, str], send: Send) -> None:
        """Set the cookie and send the window to the same address without the token."""
        rest = urlencode({k: v for k, v in query.items() if k != "token"})
        location = scope.get("path", "/") + (f"?{rest}" if rest else "")
        cookie = f"{COOKIE}={self.token}; Path=/; HttpOnly; SameSite=Strict"
        await send(
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [
                    (b"location", location.encode("latin-1")),
                    (b"set-cookie", cookie.encode("latin-1")),
                    (b"cache-control", b"no-store"),
                    (b"content-length", b"0"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    async def refuse(self, scope: Scope, send: Send, message: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = message.encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def protect(app: Any, sio: Any, port: int, token: str) -> None:
    """Add the middleware to the FastAPI app and limit Socket.IO to the app's origin.
    Call before the server starts."""
    app.add_middleware(LocalAccess, token=token, port=port)
    sio.eio.cors_allowed_origins = origins(port)
