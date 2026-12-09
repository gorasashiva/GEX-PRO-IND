"""Password login for when the app is reachable from the internet.

Off unless APP_PASSWORD is set (in .env or the environment), so local/desktop use is unchanged.
When on, every /api and /ws request needs a signed session cookie, which /api/login hands out.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from http.cookies import SimpleCookie

from config import DATA_DIR

COOKIE = "gex_session"
SESSION_DAYS = 30
OPEN_PATHS = {"/api/auth", "/api/login", "/api/logout"}
MAX_FAILS, LOCK_SECONDS = 5, 300


def password() -> str:
    return os.environ.get("APP_PASSWORD", "")


def enabled() -> bool:
    return bool(password())


def _secret() -> bytes:
    """Signing key: APP_SECRET if given, else a random one kept in data/ (survives restarts)."""
    env = os.environ.get("APP_SECRET")
    if env:
        return env.encode()
    f = DATA_DIR / ".session_secret"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return f.read_text().strip().encode()


def _sign(payload: str) -> str:
    # tie the signature to the password too, so changing APP_PASSWORD logs every device out
    key = _secret() + b"|" + password().encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def new_session() -> str:
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    return f"{exp}.{_sign(exp)}"


def valid(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, _sign(exp))


def check_password(given: str) -> bool:
    return hmac.compare_digest(given.encode(), password().encode())


# --- brute-force guard (per client IP) ---
_fails: dict[str, tuple[int, float]] = {}


def locked_for(ip: str) -> int:
    n, until = _fails.get(ip, (0, 0.0))
    if n >= MAX_FAILS and until <= time.time():
        _fails.pop(ip, None)  # lock expired: fresh start
        return 0
    return max(0, int(until - time.time())) if n >= MAX_FAILS else 0


def record(ip: str, ok: bool) -> None:
    if ok:
        _fails.pop(ip, None)
        return
    n, _ = _fails.get(ip, (0, 0.0))
    n += 1
    _fails[ip] = (n, time.time() + LOCK_SECONDS if n >= MAX_FAILS else 0.0)


def client_ip(headers: dict[str, str], fallback: str) -> str:
    # behind Caddy on the same host the real client is in X-Forwarded-For
    fwd = headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or fallback


class AuthMiddleware:
    """ASGI middleware (covers WebSockets too, which @app.middleware('http') does not)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not enabled():
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not path.startswith(("/api", "/ws")) or path in OPEN_PATHS:
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        cookie = SimpleCookie(headers.get("cookie", ""))
        if valid(cookie[COOKIE].value if COOKIE in cookie else None):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401})
            return
        body = b'{"detail":"login required"}'
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
