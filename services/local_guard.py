"""Personal-build hardening: keeps the local API to this machine and this app.

Two things live here:

``LocalGuardMiddleware`` refuses every HTTP request and WebSocket that
  - does not come from this machine (peer address is not loopback),
  - was addressed to a name other than 127.0.0.1 / localhost / ::1 (a web
    site whose domain was re-pointed at this PC, "DNS rebinding"), or
  - carries an ``Origin`` header of another site (a web page open in the
    browser trying to talk to Core). The API page at /docs is same-origin and
    keeps working.

``require_local_token`` is a FastAPI dependency for the endpoints that write
API keys. The token is a random string in ``WingmanAI/api_token.txt`` in the
user's app-data folder, created on first use; send it as the
``X-Wingman-Token`` header. A web page cannot read that file.
"""

import hmac
import secrets
from os import path
from typing import Optional

from fastapi import Header, HTTPException

from services.file import get_users_dir

TOKEN_FILE = "api_token.txt"
TOKEN_HEADER = "X-Wingman-Token"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

_token: Optional[str] = None


def is_loopback_host(host: str) -> bool:
    return host.strip().lower().strip("[]") in LOOPBACK_HOSTS


def _hostname(host_header: str) -> str:
    """'127.0.0.1:49111' -> '127.0.0.1', '[::1]:49111' -> '::1'."""
    value = host_header.strip().lower()
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    return value.rsplit(":", 1)[0] if ":" in value else value


def token_file_path() -> str:
    return path.join(get_users_dir(), TOKEN_FILE)


def get_local_token() -> str:
    global _token
    if _token:
        return _token
    file_path = token_file_path()
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            _token = f.read().strip()
    except OSError:
        _token = ""
    if len(_token) < 32:
        _token = secrets.token_urlsafe(32)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(_token)
    return _token


async def require_local_token(
    x_wingman_token: Optional[str] = Header(default=None),
):
    if not x_wingman_token or not hmac.compare_digest(
        x_wingman_token.encode("utf-8"), get_local_token().encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail=f"Missing or wrong {TOKEN_HEADER} header (see {TOKEN_FILE}).",
        )


class LocalGuardMiddleware:
    """Pure ASGI middleware, so it also covers WebSockets (CORS does not)."""

    def __init__(self, app):
        self.app = app

    def _allowed(self, scope) -> bool:
        client = scope.get("client")
        if not client or not is_loopback_host(str(client[0])):
            return False
        headers = {k: v for k, v in scope.get("headers", [])}
        host = headers.get(b"host", b"").decode("latin-1").strip().lower()
        if not host or not is_loopback_host(_hostname(host)):
            return False
        origin = headers.get(b"origin")
        if origin is not None:
            # Only the app's own pages (the /docs page) may send an Origin.
            if origin.decode("latin-1").strip().lower() != f"http://{host}":
                return False
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or self._allowed(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # Closing before accepting makes the server answer 403.
            await send({"type": "websocket.close", "code": 1008})
            return
        body = b'{"detail":"Refused: local requests only."}'
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
