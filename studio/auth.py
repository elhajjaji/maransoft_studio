"""Sign-in to MaranSoft Studio in server mode, with Forgejo accounts (OAuth2 + PKCE).

Parcours :
1. /auth/login: the Studio creates a state and a PKCE verifier, then redirects to Forgejo;
2. the person signs in to Forgejo (and authorises the Studio the first time);
3. /auth/callback: the Studio exchanges the code for a token, reads the identity (userinfo), then computes the role
   with its own service token (Forge.role); the person only gets a session if they have a role.

Roles: "admin" (Forgejo administrator or the organisation's Owners team), "user" (the Studio team,
`studio` by default). The person's OAuth token is not kept: only their identity is.

Sessions in memory (8 h): a Studio restart requires signing in again. Each session has its own
anti-CSRF token, injected into the page and required in the X-Studio-Token header on every /api/* call.
Standard library only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import forge

SESSION_COOKIE = "maransoft_session"
LOGIN_COOKIE = "maransoft_login"
SESSION_TTL = 8 * 3600
LOGIN_TTL = 600
MAX_PENDING = 1000
SCOPE = "openid profile email"


class AuthError(Exception):
    """Sign-in interrupted or invalid: the person can try again."""


class Denied(Exception):
    """Valid Forgejo account, but without access to the Studio."""

    def __init__(self, login: str) -> None:
        super().__init__(login)
        self.login = login


@dataclass(frozen=True)
class User:
    login: str
    name: str
    email: str
    role: str  # "admin" or "user"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def public(self) -> dict[str, str]:
        return {"login": self.login, "name": self.name, "role": self.role}


@dataclass(frozen=True)
class Session:
    id: str
    user: User
    csrf: str
    expires: float


class Auth:
    def __init__(self, platform: forge.Forge, oauth_file: Path, clock: Callable[[], float] = time.time) -> None:
        self.platform = platform
        self.oauth_file = oauth_file
        self.clock = clock
        self.sessions: dict[str, Session] = {}
        self.pending: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()

    # -- configuration
    @property
    def config(self) -> forge.ServerConfig:
        """The platform's current configuration (the addresses can change in Settings > Publication)."""
        return self.platform.config

    def registered(self) -> list[str]:
        """Return addresses Forgejo accepts (written by deploy/maransoft.py into the credentials file)."""
        try:
            data = json.loads(self.oauth_file.read_text(encoding="utf-8"))
            return [str(u) for u in data.get("redirect_uris") or []]
        except (OSError, ValueError, AttributeError, TypeError):
            return []

    @property
    def redirect_uri(self) -> str:
        """The first Studio address known to Forgejo: a new address (Settings > Publication) is only used once
        `deploy/maransoft.py up` has registered it, so changing it never locks the administrators out."""
        options = [self.config.public_url(h) + "auth/callback" for h in self.config.studio_hosts]
        known = self.registered()
        return next((u for u in options if u in known), known[0] if known else options[0])

    @property
    def secure_cookies(self) -> bool:
        return self.config.scheme == "https"

    def client(self) -> tuple[str, str]:
        """Credentials of the Studio's OAuth application (created by deploy/maransoft.py, re-read on each use)."""
        try:
            data = json.loads(self.oauth_file.read_text(encoding="utf-8"))
            return str(data["client_id"]), str(data["client_secret"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise AuthError("Forgejo sign-in not configured: run deploy/maransoft.py up again.") from exc

    # -- sign-in flow
    def begin(self) -> tuple[str, str]:
        """Returns (state, Forgejo authorisation URL)."""
        client_id, _ = self.client()
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        now = self.clock()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            if len(self.pending) >= MAX_PENDING:
                raise AuthError("Too many sign-ins in progress: try again in a few minutes.")
            self.pending[state] = (verifier, now + LOGIN_TTL)
        query = urllib.parse.urlencode(
            {
                "client_id": client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return state, f"{self.config.forgejo_public_url}/login/oauth/authorize?{query}"

    def finish(self, code: str, state: str, cookie_state: str) -> Session:
        if not code or not state or not hmac.compare_digest(state.encode(), cookie_state.encode()):
            raise AuthError("Sign-in interrupted (invalid state): start again.")
        with self.lock:
            entry = self.pending.pop(state, None)
        if not entry or entry[1] <= self.clock():
            raise AuthError("Sign-in expired: start again.")
        token = self._exchange(code, entry[0])
        info = self._userinfo(token)
        login = str(info.get("preferred_username") or "").strip()
        if not login:
            raise AuthError("Forgejo did not provide the account identifier.")
        role = self.platform.role(login)
        if role is None:
            raise Denied(login)
        user = User(login, str(info.get("name") or login), str(info.get("email") or ""), role)
        return self._open(user)

    def _open(self, user: User) -> Session:
        now = self.clock()
        session = Session(secrets.token_urlsafe(32), user, secrets.token_urlsafe(32), now + SESSION_TTL)
        with self.lock:
            self.sessions = {k: s for k, s in self.sessions.items() if s.expires > now}
            self.sessions[session.id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        with self.lock:
            session = self.sessions.get(session_id)
            if session and session.expires <= self.clock():
                del self.sessions[session_id]
                return None
        return session

    def revoke(self, login: str) -> int:
        """Closes all sessions of an account (role changed, account deactivated)."""
        with self.lock:
            ids = [k for k, sess in self.sessions.items() if sess.user.login.lower() == login.lower()]
            for k in ids:
                del self.sessions[k]
        return len(ids)

    def logout(self, session_id: str | None) -> None:
        with self.lock:
            self.sessions.pop(session_id or "", None)

    # -- exchanges with Forgejo (internal address)
    def _exchange(self, code: str, verifier: str) -> str:
        client_id, client_secret = self.client()
        form = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
                "code_verifier": verifier,
            }
        ).encode()
        data = self._request(
            f"{self.config.forgejo_url}/login/oauth/access_token",
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        token = data.get("access_token") if isinstance(data, dict) else None
        if not token:
            raise AuthError("Forgejo refused the sign-in code: start again.")
        return str(token)

    def _userinfo(self, token: str) -> dict[str, Any]:
        data = self._request(
            f"{self.config.forgejo_url}/login/oauth/userinfo",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        if not isinstance(data, dict):
            raise AuthError("Unreadable Forgejo identity.")
        return data

    @staticmethod
    def _request(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> Any:
        req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data else "GET")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - internal URL set by the configuration
                return json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as exc:
            raise AuthError(f"Forgejo refused the sign-in ({exc.code}): start again.") from exc
        except (OSError, ValueError) as exc:
            raise AuthError(f"Forgejo unreachable during sign-in: {exc}") from exc


def cookie(name: str, value: str, *, max_age: int, secure: bool) -> str:
    """Set-Cookie header: HttpOnly, SameSite=Lax (comes back from Forgejo via a navigation), Secure over HTTPS."""
    parts = [f"{name}={value}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)
