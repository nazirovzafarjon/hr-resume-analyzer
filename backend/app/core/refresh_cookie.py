"""Refresh tokens in an HttpOnly cookie instead of the JSON body (opt-in).

A browser client that sends ``X-Refresh-Token-Transport: cookie`` never sees a
refresh token: every JSON response that carries one (sign-in, Google, role
switch, email verification, refresh, Telegram Mini App session, ...) has it
moved into a cookie that page scripts cannot read, so an XSS cannot steal a
long-lived credential. The access token stays in the body (short-lived).

* HR refresh tokens: cookie ``yl_refresh``, ``Path=<API_PREFIX>/auth``.
* Candidate refresh tokens: ``yl_candidate_refresh``,
  ``Path=<API_PREFIX>/candidate/auth``.

The path scope means the browser sends the cookie only to the refresh/logout
endpoints, never to the rest of the API. ``HttpOnly``; ``SameSite=Strict`` so a
cross-site page cannot make the browser present it; ``Secure`` on HTTPS. The
refresh and logout endpoints read the cookie when the body has no token
(:func:`presented_refresh_token`); logout and a refused refresh clear it.

Clients that do not send the header (the Telegram bot, scripts, the test
suite, an older CRM still holding a token in localStorage) keep getting the
token in the body, unchanged.

Plain ASGI middleware. It buffers only JSON responses of opted-in requests
under the auth, candidate profile and Telegram prefixes; everything else streams through.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

import jwt
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.security import TOKEN_PURPOSE_CANDIDATE_REFRESH, TOKEN_PURPOSE_REFRESH

TRANSPORT_HEADER = "x-refresh-token-transport"
TRANSPORT_COOKIE = "cookie"


@dataclass(frozen=True)
class CookieSpec:
    name: str
    path: str


HR = CookieSpec("yl_refresh", f"{settings.API_PREFIX}/auth")
CANDIDATE = CookieSpec("yl_candidate_refresh", f"{settings.API_PREFIX}/candidate/auth")
_BY_PURPOSE = {TOKEN_PURPOSE_REFRESH: HR, TOKEN_PURPOSE_CANDIDATE_REFRESH: CANDIDATE}

# Only responses under these prefixes can carry a refresh token.
_TOKEN_PREFIXES = (
    f"{settings.API_PREFIX}/auth/",
    f"{settings.API_PREFIX}/candidate/auth/",
    # Password and email changes answer with a fresh pair too.
    f"{settings.API_PREFIX}/candidate/profile/",
    f"{settings.API_PREFIX}/telegram/",
)


def presented_refresh_token(request: Request, body_token: str | None, spec: CookieSpec) -> str | None:
    """The refresh token of a refresh/logout call: the body's, else the cookie's."""
    return body_token or request.cookies.get(spec.name) or None


def _spec_for_path(path: str) -> CookieSpec:
    return CANDIDATE if path.startswith(CANDIDATE.path + "/") else HR


def _cookie(spec: CookieSpec, value: str, max_age: int, secure: bool) -> str:
    parts = [
        f"{spec.name}={value}",
        f"Path={spec.path}",
        f"Max-Age={max_age}",
        "HttpOnly",
        "SameSite=Strict",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def _set_cookie_for(token: str, secure: bool) -> str | None:
    """A Set-Cookie value for ``token``, or ``None`` when it is no refresh token."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    purpose = claims.get("typ")
    spec = _BY_PURPOSE.get(purpose) if isinstance(purpose, str) else None
    if spec is None:
        return None
    # The token itself expires; the cookie should not outlive it.
    max_age = max(0, int(claims.get("exp", 0) - time.time()))
    return _cookie(spec, token, max_age, secure)


def _move_token_to_cookie(body: bytes, secure: bool) -> tuple[bytes, str | None]:
    try:
        data = json.loads(body)
    except ValueError:
        return body, None
    if not isinstance(data, dict) or not isinstance(data.get("refresh_token"), str):
        return body, None
    set_cookie = _set_cookie_for(data["refresh_token"], secure)
    if set_cookie is None:
        return body, None
    data["refresh_token"] = None
    return json.dumps(data, separators=(",", ":")).encode(), set_cookie


class RefreshCookieMiddleware:
    """Move refresh tokens of opted-in requests into an HttpOnly cookie."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        opted_in = Headers(scope=scope).get(TRANSPORT_HEADER, "").lower() == TRANSPORT_COOKIE
        if not opted_in or not path.startswith(_TOKEN_PREFIXES):
            await self.app(scope, receive, send)
            return

        secure = scope.get("scheme") == "https"
        is_logout = path in (f"{HR.path}/logout", f"{CANDIDATE.path}/logout")
        is_refresh = path in (f"{HR.path}/refresh", f"{CANDIDATE.path}/refresh")
        start: Message | None = None
        buffering = False
        chunks: list[bytes] = []

        async def send_wrapper(message: Message) -> None:
            nonlocal start, buffering
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(raw=list(message["headers"]))
                # Logging out, or a refused refresh: the stored token is over.
                if (is_logout and status < 400) or (is_refresh and status == 401):
                    headers.append("set-cookie", _cookie(_spec_for_path(path), "", 0, secure))
                message["headers"] = headers.raw
                content_type = headers.get("content-type", "")
                if status in (200, 201) and content_type.startswith("application/json"):
                    start, buffering = message, True
                    return
                await send(message)
                return

            if message["type"] == "http.response.body" and buffering:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                assert start is not None
                body, set_cookie = _move_token_to_cookie(b"".join(chunks), secure)
                headers = MutableHeaders(raw=list(start["headers"]))
                if set_cookie is not None:
                    headers.append("set-cookie", set_cookie)
                headers["content-length"] = str(len(body))
                start["headers"] = headers.raw
                await send(start)
                await send({"type": "http.response.body", "body": body, "more_body": False})
                return

            await send(message)

        await self.app(scope, receive, send_wrapper)
