"""Mode serveur de MaranSoft Studio : dépôts Forgejo, images publiées dans son registre, applications en conteneurs.

Activé par UNFABRIC_MODE=server (voir deploy/docker-compose.yml). Variables :

| Variable              | Défaut                        | Rôle                                                      |
|-----------------------|-------------------------------|-----------------------------------------------------------|
| UNFABRIC_STUDIO_HOSTS   | studio.localhost              | en-têtes Host acceptés (liste séparée par des virgules)   |
| UNFABRIC_APPS_DOMAIN    | localhost                     | les applications répondent sur <nom>.<domaine>            |
| UNFABRIC_PUBLIC_SCHEME  | http                          | schéma des URL publiques                                  |
| UNFABRIC_PUBLIC_PORT    | 80                            | port public de Caddy (omis dans les URL si 80/443)        |
| UNFABRIC_APPS_NETWORK   | unfabric-apps                   | réseau Docker partagé par Caddy et les applications       |
| UNFABRIC_PROXY_URL      | http://caddy                  | Caddy vu depuis le Studio (tests des applications)        |
| UNFABRIC_REGISTRY       | localhost:3000                | registre d'images vu par le moteur Docker                 |
| FORGEJO_URL           | http://forgejo:3000           | Forgejo vu depuis le conteneur du Studio (API, git push)  |
| FORGEJO_PUBLIC_URL    | http://localhost:3000         | Forgejo vu par les utilisateurs (liens, git clone)        |
| FORGEJO_ORG           | di                            | organisation qui reçoit les dépôts et les images          |
| FORGEJO_USER          | unfabric-admin                  | compte technique du Studio                                |
| FORGEJO_TOKEN_FILE    | /run/secrets/forgejo_token    | jeton d'accès de ce compte (secret Docker, jamais loggé)  |
| UNFABRIC_TEAM           | studio                        | équipe Forgejo des utilisateurs du Studio                 |
| UNFABRIC_OAUTH_FILE     | /run/secrets/unfabric_oauth     | application OAuth du Studio (connexion, voir auth.py)     |

Le jeton ne figure jamais sur une ligne de commande : git le reçoit par variables d'environnement
(GIT_CONFIG_*), docker login par l'entrée standard.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

Log = Callable[[str], None]
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,38}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("admin", "user", "none")
COMPOSE_FILE = "docker-compose.yml"


def _quiet(_line: str) -> None:
    return None


@dataclass(frozen=True)
class ServerConfig:
    studio_hosts: tuple[str, ...]
    apps_domain: str
    scheme: str
    port: int
    network: str
    proxy_url: str
    registry: str
    forgejo_url: str
    forgejo_public_url: str
    org: str
    user: str
    token_file: Path
    team: str = "studio"
    oauth_file: Path = Path("/run/secrets/unfabric_oauth")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ServerConfig | None:
        env = dict(os.environ if env is None else env)
        if env.get("UNFABRIC_MODE", "").lower() != "server":
            return None
        hosts = env.get("UNFABRIC_STUDIO_HOSTS", "studio.localhost")
        return cls(
            studio_hosts=tuple(h.strip().lower() for h in hosts.split(",") if h.strip()),
            apps_domain=env.get("UNFABRIC_APPS_DOMAIN", "localhost").strip(".").lower(),
            scheme=env.get("UNFABRIC_PUBLIC_SCHEME", "http"),
            port=int(env.get("UNFABRIC_PUBLIC_PORT", "80")),
            network=env.get("UNFABRIC_APPS_NETWORK", "unfabric-apps"),
            proxy_url=env.get("UNFABRIC_PROXY_URL", "http://caddy").rstrip("/") + "/",
            registry=env.get("UNFABRIC_REGISTRY", "localhost:3000"),
            forgejo_url=env.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/"),
            forgejo_public_url=env.get("FORGEJO_PUBLIC_URL", "http://localhost:3000").rstrip("/"),
            org=env.get("FORGEJO_ORG", "di"),
            user=env.get("FORGEJO_USER", "unfabric-admin"),
            token_file=Path(env.get("FORGEJO_TOKEN_FILE", "/run/secrets/forgejo_token")),
            team=env.get("UNFABRIC_TEAM", "studio").strip().lower(),
            oauth_file=Path(env.get("UNFABRIC_OAUTH_FILE", "/run/secrets/unfabric_oauth")),
        )

    def public_url(self, host: str) -> str:
        default = (self.scheme == "http" and self.port == 80) or (self.scheme == "https" and self.port == 443)
        return f"{self.scheme}://{host}{'' if default else f':{self.port}'}/"

    def app_url(self, name: str) -> str:
        return self.public_url(f"{name}.{self.apps_domain}")

    def repo_url(self, slug: str) -> str:
        return f"{self.forgejo_public_url}/{self.org}/{slug}"

    def image(self, name: str, tag: str) -> str:
        return f"{self.registry}/{self.org}/{name}:{tag}"


def run(
    cmd: list[str],
    log: Log,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    timeout: int = 900,
) -> int:
    """Exécute une commande sans shell et transmet sa sortie au journal (la commande est affichée telle quelle)."""
    log("$ " + " ".join(cmd))
    try:
        proc = subprocess.run(  # noqa: S603 - exécutable fixe, arguments validés
            cmd,
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env={**os.environ, **(env or {})},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"Erreur : {exc}")
        return 1
    for line in (proc.stdout + proc.stderr).splitlines():
        log(line)
    return proc.returncode


def commit(dest: Path, message: str, log: Log, author: tuple[str, str] | None, fallback_email: str) -> bool:
    """Commit initial de l'application (une seule fois : réutilisé par chaque dépôt distant)."""
    if (dest / ".git").exists() and run(["git", "rev-parse", "-q", "--verify", "HEAD"], _quiet, cwd=dest, timeout=30) == 0:
        return True
    name, email = author if author and author[0] else ("MaranSoft Studio", "")
    identity = ["-c", f"user.name={name}", "-c", f"user.email={email or fallback_email}"]
    steps = [] if (dest / ".git").exists() else [["git", "init", "-q", "-b", "main"]]
    steps += [["git", "add", "-A"], ["git", *identity, "commit", "-q", "-m", message]]
    return all(run(cmd, log, cwd=dest, timeout=120) == 0 for cmd in steps)


class Forge:
    """Forgejo (dépôts Git + registre d'images) et moteur Docker du serveur."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config

    # -- secrets
    def token(self) -> str:
        try:
            value = self.config.token_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"Jeton Forgejo illisible ({self.config.token_file}) : lancez deploy/unfabric.py up.") from exc
        if not value:
            raise RuntimeError("Jeton Forgejo vide : relancez deploy/unfabric.py up.")
        return value

    def _git_env(self) -> dict[str, str]:
        basic = base64.b64encode(f"{self.config.user}:{self.token()}".encode()).decode()
        return {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
            "GIT_TERMINAL_PROMPT": "0",
        }

    # -- API Forgejo
    def api(self, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 20) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310 - URL interne fixée par la configuration
            f"{self.config.forgejo_url}/api/v1{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"token {self.token()}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw) if raw else None
            except ValueError:
                return exc.code, None
        except OSError as exc:
            raise RuntimeError(f"Forgejo injoignable ({self.config.forgejo_url}) : {exc}") from exc

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.config.forgejo_url}/api/healthz", timeout=3) as resp:  # noqa: S310
                return resp.status == 200
        except OSError:
            return False

    def role(self, login: str) -> str | None:
        """Rôle dans le Studio : « admin » (administrateur Forgejo ou équipe Owners), « user » (équipe du Studio),
        None sinon. Calculé avec le jeton de service, à chaque connexion."""
        user = urllib.parse.quote(login, safe="")
        status, data = self.api("GET", f"/users/{user}")
        if status != 200 or not isinstance(data, dict):
            return None
        if data.get("prohibit_login"):
            return None  # compte désactivé
        if data.get("is_admin"):
            return "admin"
        status, teams = self.api("GET", f"/orgs/{self.config.org}/teams?limit=50")
        if status != 200 or not isinstance(teams, list):
            return None
        ids = {str(t.get("name", "")).lower(): t.get("id") for t in teams if isinstance(t, dict)}
        for team, role in (("owners", "admin"), (self.config.team, "user")):
            if ids.get(team) is not None and self.api("GET", f"/teams/{ids[team]}/members/{user}")[0] == 200:
                return role
        return None

    # -- comptes Forgejo (comptes « basic » : identifiant et mot de passe)
    def _teams(self) -> dict[str, int]:
        status, teams = self.api("GET", f"/orgs/{self.config.org}/teams?limit=50")
        if status != 200 or not isinstance(teams, list):
            raise RuntimeError(f"Équipes de l'organisation {self.config.org} illisibles ({status}).")
        return {str(t.get("name", "")).lower(): int(t["id"]) for t in teams if isinstance(t, dict) and "id" in t}

    def _members(self, team_id: int) -> set[str]:
        logins: set[str] = set()
        for page in range(1, 41):
            status, data = self.api("GET", f"/teams/{team_id}/members?limit=50&page={page}")
            if status != 200 or not isinstance(data, list) or not data:
                break
            logins.update(str(u.get("login", "")).lower() for u in data if isinstance(u, dict))
            if len(data) < 50:
                break
        return logins

    def list_users(self) -> list[dict[str, Any]]:
        """Comptes Forgejo avec leur rôle dans le Studio (le compte technique est exclu)."""
        teams = self._teams()
        owners = self._members(teams["owners"]) if "owners" in teams else set()
        users = self._members(teams[self.config.team]) if self.config.team in teams else set()
        out: list[dict[str, Any]] = []
        for page in range(1, 41):
            status, data = self.api("GET", f"/admin/users?limit=50&page={page}")
            if status != 200 or not isinstance(data, list):
                raise RuntimeError(f"Liste des comptes refusée par Forgejo ({status}) : relancez deploy/unfabric.py up.")
            for u in data:
                login = str(u.get("login", ""))
                if not login or login.lower() == self.config.user.lower():
                    continue
                key = login.lower()
                role = "admin" if (u.get("is_admin") or key in owners) else "user" if key in users else "none"
                out.append(
                    {
                        "login": login,
                        "name": u.get("full_name") or "",
                        "email": u.get("email") or "",
                        "role": role,
                        "site_admin": bool(u.get("is_admin")),
                        "active": not u.get("prohibit_login") and u.get("active", True) is not False,
                        "last_login": u.get("last_login") or "",
                        "created": u.get("created") or "",
                    }
                )
            if len(data) < 50:
                break
        return sorted(out, key=lambda u: (u["name"] or u["login"]).lower())

    def _check_login(self, login: str) -> str:
        if not isinstance(login, str) or not LOGIN.match(login):
            raise ValueError("Identifiant invalide : lettres, chiffres, points et tirets (40 caractères au maximum).")
        if login.lower() == self.config.user.lower():
            raise ValueError("Le compte technique du Studio ne se gère pas ici.")
        return login

    def create_user(self, login: str, name: str, email: str, role: str) -> str:
        """Crée un compte avec un mot de passe provisoire (à changer à la 1re connexion), retourne ce mot de passe."""
        login = self._check_login(login)
        if not isinstance(email, str) or not EMAIL.match(email):
            raise ValueError("Adresse e-mail invalide.")
        if role not in ROLES:
            raise ValueError("Rôle inconnu.")
        password = secrets.token_urlsafe(12)
        body = {
            "username": login,
            "email": email.strip(),
            "full_name": (name or "").strip()[:100],
            "password": password,
            "must_change_password": True,
            "send_notify": False,
            "visibility": "private",
        }
        status, data = self.api("POST", "/admin/users", body)
        if status == 422:
            raise RuntimeError(f"Compte refusé : {data.get('message', 'identifiant ou e-mail déjà utilisé') if isinstance(data, dict) else 'déjà existant'}.")
        if status != 201:
            raise RuntimeError(f"Création du compte refusée par Forgejo ({status}).")
        self.set_role(login, role)
        return password

    def set_role(self, login: str, role: str) -> None:
        login = self._check_login(login)
        if role not in ROLES:
            raise ValueError("Rôle inconnu.")
        teams = self._teams()
        wanted = {"admin": "owners", "user": self.config.team, "none": None}[role]
        user = urllib.parse.quote(login, safe="")
        for team in ("owners", self.config.team):
            if team not in teams:
                continue
            method = "PUT" if team == wanted else "DELETE"
            status, _ = self.api(method, f"/teams/{teams[team]}/members/{user}")
            if status not in (200, 204, 404):
                raise RuntimeError(f"Équipe « {team} » : modification refusée par Forgejo ({status}).")

    def reset_password(self, login: str) -> str:
        login = self._check_login(login)
        password = secrets.token_urlsafe(12)
        body = {"password": password, "must_change_password": True, "login_name": login, "source_id": 0}
        status, _ = self.api("PATCH", f"/admin/users/{urllib.parse.quote(login, safe='')}", body)
        if status != 200:
            raise RuntimeError(f"Réinitialisation refusée par Forgejo ({status}).")
        return password

    def set_active(self, login: str, active: bool) -> None:
        login = self._check_login(login)
        body = {"prohibit_login": not active, "login_name": login, "source_id": 0}
        status, _ = self.api("PATCH", f"/admin/users/{urllib.parse.quote(login, safe='')}", body)
        if status != 200:
            raise RuntimeError(f"Modification du compte refusée par Forgejo ({status}).")

    def ensure_org(self) -> None:
        status, _ = self.api("GET", f"/orgs/{self.config.org}")
        if status == 404:
            status, data = self.api("POST", "/orgs", {"username": self.config.org, "visibility": "private"})
            if status not in (201, 422):
                raise RuntimeError(f"Création de l'organisation {self.config.org} refusée ({status}) : {data}")
        elif status != 200:
            raise RuntimeError(f"Organisation {self.config.org} inaccessible ({status}).")

    def create_repo(self, slug: str, description: str) -> str:
        self.ensure_org()
        body = {"name": slug, "description": description[:255], "private": True, "default_branch": "main", "auto_init": False}
        status, data = self.api("POST", f"/orgs/{self.config.org}/repos", body)
        if status == 409:
            raise RuntimeError(f"Le dépôt {self.config.org}/{slug} existe déjà dans Forgejo.")
        if status != 201:
            detail = data.get("message", data) if isinstance(data, dict) else data
            raise RuntimeError(f"Création du dépôt refusée ({status}) : {detail}")
        return self.config.repo_url(slug)

    def push(self, dest: Path, slug: str, message: str, log: Log, author: tuple[str, str] | None = None) -> bool:
        """Premier commit de l'application (signé par la personne connectée) et push vers Forgejo (branche main)."""
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        if not commit(dest, message, log, author, f"{self.config.user}@unfabric.local"):
            return False
        return run(["git", "push", "-q", url, "HEAD:main"], log, cwd=dest, env=self._git_env(), timeout=300) == 0

    def push_update(
        self, dest: Path, slug: str, paths: list[Path], message: str, author: tuple[str, str] | None = None
    ) -> bool:
        """Commit de quelques fichiers (ex. la description de l'application) et push sur main. Rien à valider : succès."""
        if not (dest / ".git").exists():
            return False
        name, email = author if author and author[0] else ("MaranSoft Studio", "")
        identity = ["-c", f"user.name={name}", "-c", f"user.email={email or f'{self.config.user}@unfabric.local'}"]
        files = [p.as_posix() for p in paths]
        if run(["git", "add", "--", *files], _quiet, cwd=dest, timeout=60) != 0:
            return False
        if run(["git", "diff", "--cached", "--quiet"], _quiet, cwd=dest, timeout=30) == 0:
            return True
        if run(["git", *identity, "commit", "-q", "-m", message, "--", *files], _quiet, cwd=dest, timeout=60) != 0:
            return False
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        return run(["git", "push", "-q", url, "HEAD:main"], _quiet, cwd=dest, env=self._git_env(), timeout=300) == 0

    # -- images et conteneurs
    def login(self, log: Log) -> bool:
        cmd = ["docker", "login", self.config.registry, "--username", self.config.user, "--password-stdin"]
        return run(cmd, log, stdin=self.token(), timeout=60) == 0

    def build_and_push(self, dest: Path, name: str, version: str, log: Log) -> str | None:
        """Construit l'image une fois, la publie avec sa version et « latest ». Retourne la référence versionnée."""
        refs = [self.config.image(name, version), self.config.image(name, "latest")]
        build = ["docker", "build", "-q", *(arg for ref in refs for arg in ("-t", ref)), "."]
        if run(build, log, cwd=dest, timeout=1800) != 0 or not self.login(log):
            return None
        if all(run(["docker", "push", "-q", ref], log, timeout=900) == 0 for ref in refs):
            return refs[0]
        return None

    def start_app(self, name: str, image: str, log: Log, alias: str | None = None) -> bool:
        """(Re)crée le conteneur de l'application sur le réseau de Caddy. Caddy envoie <hôte>.<domaine> au conteneur
        nommé <hôte> : l'alias (nom court de l'application, sans préfixe Docker) donne l'adresse <alias>.<domaine> ;
        le nom du conteneur (<préfixe>-<nom>) reste joignable."""
        for value in (name, alias or name):
            if not NAME.match(value):
                raise RuntimeError(f"Nom de conteneur invalide : {value}")
        run(["docker", "rm", "-f", name], _quiet, timeout=60)
        network = [self.config.network] if not alias or alias == name else [self.config.network, "--network-alias", alias]
        cmd = [
            "docker", "run", "-d", "--name", name, "--network", *network,
            "--restart", "unless-stopped", "--label", "unfabric.studio=app", image,
        ]  # fmt: skip
        return run(cmd, log, timeout=300) == 0

    def container_state(self, name: str) -> str | None:
        """running, exited… ou None si le conteneur n'existe pas."""
        try:
            proc = subprocess.run(  # noqa: S603 - arguments fixes
                ["docker", "inspect", "-f", "{{.State.Status}}", name],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.strip() or None

    def delete_repo(self, slug: str) -> bool:
        """Supprime le dépôt de l'application dans le Forgejo du Studio. True s'il n'existe plus."""
        status, data = self.api("DELETE", f"/repos/{self.config.org}/{slug}")
        if status in (204, 404):
            return True
        detail = data.get("message", data) if isinstance(data, dict) else data
        raise RuntimeError(f"Suppression du dépôt refusée ({status}) : {detail}")

    def remove_app(self, name: str, image: str | None, log: Log = _quiet) -> bool:
        """Conteneurs, volumes, réseau privé et image locale de l'application, puis sa surcharge Compose."""
        if not NAME.match(name):
            raise RuntimeError(f"Nom de conteneur invalide : {name}")
        ok = run(["docker", "compose", "-p", name, "down", "-v", "--remove-orphans"], log, timeout=300) == 0
        run(["docker", "rm", "-f", "-v", name], _quiet, timeout=60)  # ancien conteneur unique (avant Compose)
        if image:
            run(["docker", "image", "rm", image], _quiet, timeout=120)
        folder = Path(os.environ.get("APP_HARNESS_HOME") or tempfile.gettempdir()) / "compose"
        (folder / f"{name}.yml").unlink(missing_ok=True)
        return ok

    def stop_app(self, name: str) -> None:
        """Arrête tous les conteneurs de l'application (projet Compose), et l'ancien conteneur unique s'il existe."""
        run(["docker", "compose", "-p", name, "stop"], _quiet, timeout=120)
        run(["docker", "stop", name], _quiet, timeout=60)

    def resume_app(self, name: str, image: str | None, alias: str | None = None, dest: Path | None = None) -> bool:
        if self.container_state(name):
            if run(["docker", "compose", "-p", name, "start"], _quiet, timeout=180) != 0:
                run(["docker", "start", name], _quiet, timeout=60)
            return self.container_state(name) == "running"
        if image and dest is not None and (dest / COMPOSE_FILE).is_file():
            return self.deploy_app(dest, name, alias or name, str(image), _quiet)
        return bool(image) and self.start_app(name, str(image), _quiet, alias)

    def compose_override(self, name: str, alias: str, image: str) -> str:
        """Surcharge Compose du serveur : image publiée, pas de port sur l'hôte, service `api` (seul) sur le réseau de
        Caddy sous les noms <nom> et <préfixe>-<nom>. Les autres services (base de données…) restent sur le réseau
        privé du projet."""
        return (
            "services:\n"
            "  api:\n"
            f"    image: {json.dumps(image)}\n"
            f"    container_name: {json.dumps(name)}\n"
            "    restart: unless-stopped\n"
            "    ports: !reset []\n"
            "    networks:\n"
            "      default: {}\n"
            "      unfabric_apps:\n"
            f"        aliases: [{json.dumps(alias)}]\n"
            "networks:\n"
            "  unfabric_apps:\n"
            f"    name: {json.dumps(self.config.network)}\n"
            "    external: true\n"
        )

    def deploy_app(self, dest: Path, name: str, alias: str, image: str, log: Log) -> bool:
        """Lance l'application avec ses propres conteneurs (docker-compose.yml du dépôt + surcharge du serveur)."""
        for value in (name, alias):
            if not NAME.match(value):
                raise RuntimeError(f"Nom de conteneur invalide : {value}")
        folder = Path(os.environ.get("APP_HARNESS_HOME") or tempfile.gettempdir()) / "compose"
        folder.mkdir(parents=True, exist_ok=True)
        override = folder / f"{name}.yml"
        override.write_text(self.compose_override(name, alias, image), encoding="utf-8")
        run(["docker", "rm", "-f", name], _quiet, timeout=60)  # ancien conteneur unique (avant Compose)
        cmd = [
            "docker", "compose", "-p", name, "--project-directory", str(dest),
            "-f", str(dest / COMPOSE_FILE), "-f", str(override),
            "up", "-d", "--no-build", "--remove-orphans", "--wait", "--wait-timeout", "240",
        ]  # fmt: skip
        return run(cmd, log, cwd=dest, timeout=600) == 0
