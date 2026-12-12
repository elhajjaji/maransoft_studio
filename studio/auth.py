"""Connexion à MaranSoft Studio en mode serveur, avec les comptes Forgejo (OAuth2 + PKCE).

Parcours :
1. /auth/login : le Studio crée un état et un vérificateur PKCE, puis redirige vers Forgejo ;
2. la personne se connecte à Forgejo (et autorise le Studio la première fois) ;
3. /auth/callback : le Studio échange le code contre un jeton, lit l'identité (userinfo), puis calcule le rôle
   avec son propre jeton de service (Forge.role) ; la personne n'obtient une session que si elle a un rôle.

Rôles : « admin » (administrateur Forgejo ou équipe Owners de l'organisation), « user » (équipe du Studio,
`studio` par défaut). Le jeton OAuth de la personne n'est pas conservé : seule son identité l'est.

Sessions en mémoire (8 h) : un redémarrage du Studio demande de se reconnecter. Chaque session a son propre
jeton anti-CSRF, injecté dans la page et exigé en en-tête X-Studio-Token sur chaque appel /api/*.
Bibliothèque standard uniquement.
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

SESSION_COOKIE = "unfabric_session"
LOGIN_COOKIE = "unfabric_login"
SESSION_TTL = 8 * 3600
LOGIN_TTL = 600
MAX_PENDING = 1000
SCOPE = "openid profile email"


class AuthError(Exception):
    """Connexion interrompue ou invalide : la personne peut réessayer."""


class Denied(Exception):
    """Compte Forgejo valide, mais sans accès au Studio."""

    def __init__(self, login: str) -> None:
        super().__init__(login)
        self.login = login


@dataclass(frozen=True)
class User:
    login: str
    name: str
    email: str
    role: str  # "admin" ou "user"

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
        self.config = platform.config
        self.oauth_file = oauth_file
        self.clock = clock
        self.sessions: dict[str, Session] = {}
        self.pending: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()

    # -- configuration
    @property
    def redirect_uri(self) -> str:
        return self.config.public_url(self.config.studio_hosts[0]) + "auth/callback"

    @property
    def secure_cookies(self) -> bool:
        return self.config.scheme == "https"

    def client(self) -> tuple[str, str]:
        """Identifiants de l'application OAuth du Studio (créés par deploy/unfabric.py, relus à chaque usage)."""
        try:
            data = json.loads(self.oauth_file.read_text(encoding="utf-8"))
            return str(data["client_id"]), str(data["client_secret"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise AuthError("Connexion Forgejo non configurée : relancez deploy/unfabric.py up.") from exc

    # -- parcours de connexion
    def begin(self) -> tuple[str, str]:
        """Retourne (état, URL d'autorisation Forgejo)."""
        client_id, _ = self.client()
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        now = self.clock()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            if len(self.pending) >= MAX_PENDING:
                raise AuthError("Trop de connexions en cours : réessayez dans quelques minutes.")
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
            raise AuthError("Connexion interrompue (état invalide) : recommencez.")
        with self.lock:
            entry = self.pending.pop(state, None)
        if not entry or entry[1] <= self.clock():
            raise AuthError("Connexion expirée : recommencez.")
        token = self._exchange(code, entry[0])
        info = self._userinfo(token)
        login = str(info.get("preferred_username") or "").strip()
        if not login:
            raise AuthError("Forgejo n'a pas transmis l'identifiant du compte.")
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
        """Ferme toutes les sessions d'un compte (rôle changé, compte désactivé)."""
        with self.lock:
            ids = [k for k, sess in self.sessions.items() if sess.user.login.lower() == login.lower()]
            for k in ids:
                del self.sessions[k]
        return len(ids)

    def logout(self, session_id: str | None) -> None:
        with self.lock:
            self.sessions.pop(session_id or "", None)

    # -- échanges avec Forgejo (adresse interne)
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
            raise AuthError("Forgejo a refusé le code de connexion : recommencez.")
        return str(token)

    def _userinfo(self, token: str) -> dict[str, Any]:
        data = self._request(
            f"{self.config.forgejo_url}/login/oauth/userinfo",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        if not isinstance(data, dict):
            raise AuthError("Identité Forgejo illisible.")
        return data

    @staticmethod
    def _request(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> Any:
        req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data else "GET")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - URL interne fixée par la configuration
                return json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as exc:
            raise AuthError(f"Forgejo a refusé la connexion ({exc.code}) : recommencez.") from exc
        except (OSError, ValueError) as exc:
            raise AuthError(f"Forgejo injoignable pendant la connexion : {exc}") from exc


def cookie(name: str, value: str, *, max_age: int, secure: bool) -> str:
    """En-tête Set-Cookie : HttpOnly, SameSite=Lax (revient de Forgejo par une navigation), Secure en HTTPS."""
    parts = [f"{name}={value}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)
