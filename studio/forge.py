"""UtilsParc Studio server mode: Forgejo repositories, images published to its registry, applications in containers.

Enabled by UTILSPARC_MODE=server (see deploy/docker-compose.yml). Variables:

| Variable              | Default                       | Role                                                      |
|-----------------------|-------------------------------|-----------------------------------------------------------|
| UTILSPARC_STUDIO_HOSTS   | studio.localhost              | accepted Host headers (comma-separated list)              |
| UTILSPARC_APPS_DOMAIN    | localhost                     | applications answer at <name>.<domain>                    |
| UTILSPARC_PUBLIC_SCHEME  | http                          | scheme of public URLs                                     |
| UTILSPARC_PUBLIC_PORT    | 80                            | Caddy's public port (omitted from URLs if 80/443)         |
| UTILSPARC_APPS_NETWORK   | utilsparc-apps                   | Docker network shared by Caddy and the applications       |
| UTILSPARC_PROXY_URL      | http://caddy                  | Caddy as seen from the Studio (application tests)         |
| UTILSPARC_REGISTRY       | localhost:3000                | image registry as seen by the Docker engine               |
| FORGEJO_URL           | http://forgejo:3000           | Forgejo as seen from the Studio container (API, git push) |
| FORGEJO_PUBLIC_URL    | http://localhost:3000         | Forgejo as seen by users (links, git clone)               |
| FORGEJO_ORG           | di                            | organisation that receives the repositories and images    |
| FORGEJO_USER          | utilsparc-admin                  | the Studio's technical account                            |
| FORGEJO_TOKEN_FILE    | /run/secrets/forgejo_token    | this account's access token (Docker secret, never logged) |
| UTILSPARC_TEAM           | studio                        | Forgejo team of the Studio's users                        |
| UTILSPARC_OAUTH_FILE     | /run/secrets/utilsparc_oauth     | the Studio's OAuth application (sign-in, see auth.py)     |

The token never appears on a command line: git receives it through environment variables
(GIT_CONFIG_*), docker login through standard input.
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
# Technical accounts of earlier product names (written in pieces so that a global rename does not catch them).
OLD_TECHNICAL_ACCOUNTS = frozenset({"un" + "fab" + "ric-admin", "fab" + "ric-admin"})
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("admin", "user", "none")
COMPOSE_FILE = "docker-compose.yml"


RECENT_COMMITS = 15
MAX_REPO_PAGES = 10  # 500 repositories at most
PACKAGE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+-]{0,127}$")


def _quiet(_line: str) -> None:
    return None


def version_key(version: str) -> tuple[int, ...]:
    """Sort key of a version like 1.2.10 (non-numeric parts count as 0)."""
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.+-]", version))


def _docker_lines(cmd: list[str]) -> list[str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)  # noqa: S603 - fixed arguments
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()] if proc.returncode == 0 else []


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
    oauth_file: Path = Path("/run/secrets/utilsparc_oauth")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ServerConfig | None:
        env = dict(os.environ if env is None else env)
        if env.get("UTILSPARC_MODE", "").lower() != "server":
            return None
        hosts = env.get("UTILSPARC_STUDIO_HOSTS", "studio.localhost")
        return cls(
            studio_hosts=tuple(h.strip().lower() for h in hosts.split(",") if h.strip()),
            apps_domain=env.get("UTILSPARC_APPS_DOMAIN", "localhost").strip(".").lower(),
            scheme=env.get("UTILSPARC_PUBLIC_SCHEME", "http"),
            port=int(env.get("UTILSPARC_PUBLIC_PORT", "80")),
            network=env.get("UTILSPARC_APPS_NETWORK", "utilsparc-apps"),
            proxy_url=env.get("UTILSPARC_PROXY_URL", "http://caddy").rstrip("/") + "/",
            registry=env.get("UTILSPARC_REGISTRY", "localhost:3000"),
            forgejo_url=env.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/"),
            forgejo_public_url=env.get("FORGEJO_PUBLIC_URL", "http://localhost:3000").rstrip("/"),
            org=env.get("FORGEJO_ORG", "di"),
            user=env.get("FORGEJO_USER", "utilsparc-admin"),
            token_file=Path(env.get("FORGEJO_TOKEN_FILE", "/run/secrets/forgejo_token")),
            team=env.get("UTILSPARC_TEAM", "studio").strip().lower(),
            oauth_file=Path(env.get("UTILSPARC_OAUTH_FILE", "/run/secrets/utilsparc_oauth")),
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
    """Runs a command without a shell and sends its output to the log (the command is shown as is)."""
    log("$ " + " ".join(cmd))
    try:
        proc = subprocess.run(  # noqa: S603 - fixed executable, validated arguments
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
        log(f"Error: {exc}")
        return 1
    for line in (proc.stdout + proc.stderr).splitlines():
        log(line)
    return proc.returncode


def commit(dest: Path, message: str, log: Log, author: tuple[str, str] | None, fallback_email: str) -> bool:
    """Initial commit of the application (only once: reused by each remote repository)."""
    if (dest / ".git").exists() and run(["git", "rev-parse", "-q", "--verify", "HEAD"], _quiet, cwd=dest, timeout=30) == 0:
        return True
    name, email = author if author and author[0] else ("UtilsParc Studio", "")
    identity = ["-c", f"user.name={name}", "-c", f"user.email={email or fallback_email}"]
    steps = [] if (dest / ".git").exists() else [["git", "init", "-q", "-b", "main"]]
    steps += [["git", "add", "-A"], ["git", *identity, "commit", "-q", "-m", message]]
    return all(run(cmd, log, cwd=dest, timeout=120) == 0 for cmd in steps)


def commit_all(dest: Path, message: str, log: Log, author: tuple[str, str] | None, fallback_email: str) -> bool:
    """Commit of every change of an existing repository (files ignored by .gitignore excluded). Nothing to commit: success."""
    if not (dest / ".git").exists():
        return False
    name, email = author if author and author[0] else ("UtilsParc Studio", "")
    identity = ["-c", f"user.name={name}", "-c", f"user.email={email or fallback_email}"]
    if run(["git", "add", "-A"], log, cwd=dest, timeout=120) != 0:
        return False
    if run(["git", "diff", "--cached", "--quiet"], _quiet, cwd=dest, timeout=30) == 0:
        return True
    return run(["git", *identity, "commit", "-q", "-m", message], log, cwd=dest, timeout=120) == 0


def restore(dest: Path, log: Log) -> bool:
    """Puts the working tree back to the last commit: changes and new files deleted (ignored files kept: .venv…)."""
    if not (dest / ".git").exists():
        return False
    steps = [["git", "reset", "-q", "--hard", "HEAD"], ["git", "clean", "-q", "-fd"]]
    return all(run(cmd, log, cwd=dest, timeout=120) == 0 for cmd in steps)


class Forge:
    """Forgejo (Git repositories + image registry) and the server's Docker engine."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        # Direct access by port (Settings > Publication): (listening address, port) for an application, or None.
        self.direct: Callable[[str], tuple[str, int] | None] = lambda _alias: None

    # -- secrets
    def token(self) -> str:
        try:
            value = self.config.token_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"Unreadable Forgejo token ({self.config.token_file}): run deploy/utilsparc.py up.") from exc
        if not value:
            raise RuntimeError("Empty Forgejo token: run deploy/utilsparc.py up again.")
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
        req = urllib.request.Request(  # noqa: S310 - internal URL set by the configuration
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
            raise RuntimeError(f"Forgejo unreachable ({self.config.forgejo_url}): {exc}") from exc

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.config.forgejo_url}/api/healthz", timeout=3) as resp:  # noqa: S310
                return resp.status == 200
        except OSError:
            return False

    def role(self, login: str) -> str | None:
        """Role in the Studio: "admin" (Forgejo administrator or Owners team), "user" (the Studio team),
        None otherwise. Computed with the service token, at each sign-in."""
        user = urllib.parse.quote(login, safe="")
        status, data = self.api("GET", f"/users/{user}")
        if status != 200 or not isinstance(data, dict):
            return None
        if data.get("prohibit_login"):
            return None  # account deactivated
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

    # -- Forgejo accounts ("basic" accounts: username and password)
    def _teams(self) -> dict[str, int]:
        status, teams = self.api("GET", f"/orgs/{self.config.org}/teams?limit=50")
        if status != 200 or not isinstance(teams, list):
            raise RuntimeError(f"Teams of the organisation {self.config.org} unreadable ({status}).")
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
        """Forgejo accounts with their role in the Studio (the technical account is excluded)."""
        teams = self._teams()
        owners = self._members(teams["owners"]) if "owners" in teams else set()
        users = self._members(teams[self.config.team]) if self.config.team in teams else set()
        out: list[dict[str, Any]] = []
        for page in range(1, 41):
            status, data = self.api("GET", f"/admin/users?limit=50&page={page}")
            if status != 200 or not isinstance(data, list):
                raise RuntimeError(f"Account list refused by Forgejo ({status}): run deploy/utilsparc.py up again.")
            for u in data:
                login = str(u.get("login", ""))
                if not login or self._technical(login):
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
            raise ValueError("Invalid username: letters, digits, dots and hyphens (40 characters at most).")
        if self._technical(login):
            raise ValueError("The Studio's technical account is not managed here.")
        return login

    def _technical(self, login: str) -> bool:
        """The Studio's technical account, current or from before a rename of the product."""
        return login.lower() in {self.config.user.lower(), *OLD_TECHNICAL_ACCOUNTS}

    def create_user(self, login: str, name: str, email: str, role: str) -> str:
        """Creates an account with a temporary password (to change at first sign-in), returns that password."""
        login = self._check_login(login)
        if not isinstance(email, str) or not EMAIL.match(email):
            raise ValueError("Invalid e-mail address.")
        if role not in ROLES:
            raise ValueError("Unknown role.")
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
            raise RuntimeError(f"Account refused: {data.get('message', 'username or e-mail already used') if isinstance(data, dict) else 'already exists'}.")
        if status != 201:
            raise RuntimeError(f"Account creation refused by Forgejo ({status}).")
        self.set_role(login, role)
        return password

    def set_role(self, login: str, role: str) -> None:
        login = self._check_login(login)
        if role not in ROLES:
            raise ValueError("Unknown role.")
        teams = self._teams()
        wanted = {"admin": "owners", "user": self.config.team, "none": None}[role]
        user = urllib.parse.quote(login, safe="")
        for team in ("owners", self.config.team):
            if team not in teams:
                continue
            method = "PUT" if team == wanted else "DELETE"
            status, _ = self.api(method, f"/teams/{teams[team]}/members/{user}")
            if status not in (200, 204, 404):
                raise RuntimeError(f"Team “{team}”: change refused by Forgejo ({status}).")

    def reset_password(self, login: str) -> str:
        login = self._check_login(login)
        password = secrets.token_urlsafe(12)
        body = {"password": password, "must_change_password": True, "login_name": login, "source_id": 0}
        status, _ = self.api("PATCH", f"/admin/users/{urllib.parse.quote(login, safe='')}", body)
        if status != 200:
            raise RuntimeError(f"Reset refused by Forgejo ({status}).")
        return password

    def set_active(self, login: str, active: bool) -> None:
        login = self._check_login(login)
        body = {"prohibit_login": not active, "login_name": login, "source_id": 0}
        status, _ = self.api("PATCH", f"/admin/users/{urllib.parse.quote(login, safe='')}", body)
        if status != 200:
            raise RuntimeError(f"Account change refused by Forgejo ({status}).")

    def ensure_org(self) -> None:
        status, _ = self.api("GET", f"/orgs/{self.config.org}")
        if status == 404:
            status, data = self.api("POST", "/orgs", {"username": self.config.org, "visibility": "private"})
            if status not in (201, 422):
                raise RuntimeError(f"Creation of the organisation {self.config.org} refused ({status}): {data}")
        elif status != 200:
            raise RuntimeError(f"Organisation {self.config.org} inaccessible ({status}).")

    def rename_org(self, old: str, new: str) -> None:
        """Renames the Forgejo organisation: its repositories, teams and packages follow (Forgejo keeps redirects)."""
        if old == new:
            return
        status, _ = self.api("GET", f"/orgs/{urllib.parse.quote(new, safe='')}")
        if status == 200:
            raise RuntimeError(f"The Forgejo organisation {new} already exists: choose another name.")
        quoted = urllib.parse.quote(old, safe="")
        status, data = self.api("POST", f"/orgs/{quoted}/rename", {"new_name": new})
        if status in (404, 405):  # older Forgejo: the administrator rename handles organisations too
            status, data = self.api("POST", f"/admin/users/{quoted}/rename", {"new_username": new})
        if status not in (200, 204):
            raise RuntimeError(f"Renaming of the organisation {old} refused by Forgejo ({status}): {data}")

    def create_repo(self, slug: str, description: str) -> str:
        self.ensure_org()
        body = {"name": slug, "description": description[:255], "private": True, "default_branch": "main", "auto_init": False}
        status, data = self.api("POST", f"/orgs/{self.config.org}/repos", body)
        if status == 409:
            raise RuntimeError(f"The repository {self.config.org}/{slug} already exists in Forgejo.")
        if status != 201:
            detail = data.get("message", data) if isinstance(data, dict) else data
            raise RuntimeError(f"Repository creation refused ({status}): {detail}")
        return self.config.repo_url(slug)

    def push(self, dest: Path, slug: str, message: str, log: Log, author: tuple[str, str] | None = None) -> bool:
        """First commit of the application (signed by the signed-in person) and push to Forgejo (main branch)."""
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        if not commit(dest, message, log, author, f"{self.config.user}@utilsparc.local"):
            return False
        return run(["git", "push", "-q", url, "HEAD:main"], log, cwd=dest, env=self._git_env(), timeout=300) == 0

    def push_update(
        self, dest: Path, slug: str, paths: list[Path], message: str, author: tuple[str, str] | None = None
    ) -> bool:
        """Commit of a few files (e.g. the application description) and push to main. Nothing to commit: success."""
        if not (dest / ".git").exists():
            return False
        name, email = author if author and author[0] else ("UtilsParc Studio", "")
        identity = ["-c", f"user.name={name}", "-c", f"user.email={email or f'{self.config.user}@utilsparc.local'}"]
        files = [p.as_posix() for p in paths]
        if run(["git", "add", "--", *files], _quiet, cwd=dest, timeout=60) != 0:
            return False
        if run(["git", "diff", "--cached", "--quiet"], _quiet, cwd=dest, timeout=30) == 0:
            return True
        if run(["git", *identity, "commit", "-q", "-m", message, "--", *files], _quiet, cwd=dest, timeout=60) != 0:
            return False
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        return run(["git", "push", "-q", url, "HEAD:main"], _quiet, cwd=dest, env=self._git_env(), timeout=300) == 0

    def push_all(self, dest: Path, slug: str, message: str, log: Log, author: tuple[str, str] | None = None) -> bool:
        """Commit of every change of the working tree (e.g. an evolution by the Developer agent) and push to main."""
        if not commit_all(dest, message, log, author, f"{self.config.user}@utilsparc.local"):
            return False
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        return run(["git", "push", "-q", url, "HEAD:main"], log, cwd=dest, env=self._git_env(), timeout=300) == 0

    def push_tag(self, dest: Path, slug: str, name: str, delete: bool = False) -> bool:
        """Publishes (or removes) a Git tag in the application's repository."""
        url = f"{self.config.forgejo_url}/{self.config.org}/{slug}.git"
        ref = f":refs/tags/{name}" if delete else f"refs/tags/{name}"
        return run(["git", "push", "-q", url, ref], _quiet, cwd=dest, env=self._git_env(), timeout=120) == 0

    # -- inventory: every Git repository and every image of the registry, with their versions
    def _pages(self, path: str, limit: int = 50, pages: int = 20) -> list[dict[str, Any]]:
        """Every item of a paginated Forgejo list (stops at `pages` pages)."""
        out: list[dict[str, Any]] = []
        sep = "&" if "?" in path else "?"
        for page in range(1, pages + 1):
            status, data = self.api("GET", f"{path}{sep}limit={limit}&page={page}")
            if isinstance(data, dict) and isinstance(data.get("data"), list):  # /repos/search
                data = data["data"]
            if status != 200 or not isinstance(data, list):
                if page == 1:
                    raise RuntimeError(f"Forgejo refused the list {path.split('?')[0]} ({status}).")
                break
            out += [d for d in data if isinstance(d, dict)]
            if len(data) < limit:
                break
        return out

    def _repo_detail(self, repo: dict[str, Any]) -> dict[str, Any]:
        full = str(repo.get("full_name", ""))
        quoted = "/".join(urllib.parse.quote(part, safe="") for part in full.split("/", 1))
        empty = bool(repo.get("empty"))
        branches = [] if empty else self._pages(f"/repos/{quoted}/branches", pages=4)
        tags = [] if empty else self._pages(f"/repos/{quoted}/tags", pages=4)
        status, commits = (0, []) if empty else self.api("GET", f"/repos/{quoted}/commits?limit={RECENT_COMMITS}&stat=false&verification=false&files=false")

        def commit_of(c: dict[str, Any]) -> dict[str, Any]:
            inner: dict[str, Any] = c["commit"] if isinstance(c.get("commit"), dict) else {}
            author: dict[str, Any] = inner["author"] if isinstance(inner.get("author"), dict) else {}
            return {
                "sha": str(c.get("sha", "")),
                "message": str(inner.get("message", "")).strip().split("\n", 1)[0][:200],
                "author": str(author.get("name", "")),
                "date": str(author.get("date", "")),
                "url": str(c.get("html_url", "")),
            }

        html = str(repo.get("html_url", ""))
        return {
            "owner": str((repo.get("owner") or {}).get("login", "")) if isinstance(repo.get("owner"), dict) else "",
            "name": str(repo.get("name", "")),
            "full_name": full,
            "description": str(repo.get("description", "")),
            "url": html,
            "clone": str(repo.get("clone_url", "")),
            "default_branch": str(repo.get("default_branch", "")),
            "private": bool(repo.get("private")),
            "archived": bool(repo.get("archived")),
            "empty": empty,
            "size_kb": int(repo.get("size") or 0),
            "created": str(repo.get("created_at", "")),
            "updated": str(repo.get("updated_at", "")),
            "branches": [
                {
                    "name": str(b.get("name", "")),
                    "sha": str((b.get("commit") or {}).get("id", "")),
                    "message": str((b.get("commit") or {}).get("message", "")).strip().split("\n", 1)[0][:200],
                    "date": str((b.get("commit") or {}).get("timestamp", "")),
                    "url": f"{html}/src/branch/{urllib.parse.quote(str(b.get('name', '')))}",
                }
                for b in branches
            ],
            "tags": [
                {
                    "name": str(t.get("name", "")),
                    "sha": str((t.get("commit") or {}).get("sha", "")),
                    "date": str((t.get("commit") or {}).get("created", "")),
                    "url": f"{html}/src/tag/{urllib.parse.quote(str(t.get('name', '')))}",
                }
                for t in tags
            ],
            "commits": [commit_of(c) for c in commits if isinstance(c, dict)] if status == 200 and isinstance(commits, list) else [],
        }

    def _images(self, owners: list[str]) -> list[dict[str, Any]]:
        """Container images of the registry, one entry per image with its tags (newest first). The sha256:…
        entries are the per-platform manifests of a tag: counted, not listed."""
        images: dict[tuple[str, str], dict[str, Any]] = {}
        for owner in owners:
            for p in self._pages(f"/packages/{urllib.parse.quote(owner, safe='')}?type=container", pages=40):
                name, version = str(p.get("name", "")), str(p.get("version", ""))
                if not name or not version:
                    continue
                image = images.setdefault(
                    (owner, name),
                    {
                        "owner": owner,
                        "name": name,
                        "ref": f"{self.config.registry}/{owner}/{name}",
                        "url": f"{self.config.forgejo_public_url}/{owner}/-/packages/container/{urllib.parse.quote(name, safe='')}",
                        "versions": [],
                        "manifests": 0,
                    },
                )
                if version.startswith("sha256:"):
                    image["manifests"] += 1
                    continue
                image["versions"].append(
                    {
                        "version": version,
                        "created": str(p.get("created_at", "")),
                        "url": str(p.get("html_url", "")),
                        "pull": f"{self.config.registry}/{owner}/{name}:{version}",
                    }
                )
        for image in images.values():
            image["versions"].sort(key=lambda v: (v["created"], version_key(v["version"])), reverse=True)
        return sorted(images.values(), key=lambda i: (i["owner"].lower(), i["name"].lower()))

    def inventory(self) -> dict[str, Any]:
        """Every Git repository of Forgejo (the service account is an administrator: private ones included) and every
        image of the registry, with their versions: branches, tags, recent commits; image tags."""
        repos = [self._repo_detail(r) for r in self._pages("/repos/search?sort=updated&order=desc", pages=MAX_REPO_PAGES)]
        owners = sorted({self.config.org, *(r["owner"] for r in repos if r["owner"])}, key=str.lower)
        return {"forgejo": self.config.forgejo_public_url, "org": self.config.org, "registry": self.config.registry, "repos": repos, "images": self._images(owners)}

    def delete_image_version(self, owner: str, name: str, version: str) -> None:
        """Deletes one tag of an image from the registry."""
        for value in (owner, name, version):
            if not isinstance(value, str) or not PACKAGE_PART.match(value) or value.startswith("sha256:"):
                raise ValueError("Invalid image or version.")
        quoted = "/".join(urllib.parse.quote(v, safe="") for v in (owner, "container", name, version))
        status, data = self.api("DELETE", f"/packages/{quoted}")
        if status not in (204, 404):
            detail = data.get("message", data) if isinstance(data, dict) else data
            raise RuntimeError(f"Deletion refused by Forgejo ({status}): {detail}")

    # -- images and containers
    def local_images(self) -> dict[str, dict[str, Any]]:
        """Images present on the server's Docker engine ("repository:tag" → size) and the containers using them."""
        out: dict[str, dict[str, Any]] = {}
        lines = _docker_lines(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}\t{{.Size}}"])
        for line in lines:
            ref, _, size = line.partition("\t")
            out.setdefault(ref, {"size": size, "containers": []})
        for line in _docker_lines(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}"]):
            parts = line.split("\t")
            if len(parts) == 3:
                ref = parts[1] if ":" in parts[1].rsplit("/", 1)[-1] else f"{parts[1]}:latest"
                out.setdefault(ref, {"size": "", "containers": []})["containers"].append({"name": parts[0], "state": parts[2]})
        return out

    def login(self, log: Log) -> bool:
        cmd = ["docker", "login", self.config.registry, "--username", self.config.user, "--password-stdin"]
        return run(cmd, log, stdin=self.token(), timeout=60) == 0

    def build_and_push(self, dest: Path, name: str, version: str, log: Log) -> str | None:
        """Builds the image once, publishes it with its version and "latest". Returns the versioned reference."""
        refs = [self.config.image(name, version), self.config.image(name, "latest")]
        build = ["docker", "build", "-q", *(arg for ref in refs for arg in ("-t", ref)), "."]
        if run(build, log, cwd=dest, timeout=1800) != 0 or not self.login(log):
            return None
        if all(run(["docker", "push", "-q", ref], log, timeout=900) == 0 for ref in refs):
            return refs[0]
        return None

    def start_app(self, name: str, image: str, log: Log, alias: str | None = None) -> bool:
        """(Re)creates the application's container on Caddy's network. Caddy sends <host>.<domain> to the container
        named <host>: the alias (short application name, without Docker prefix) gives the address <alias>.<domain>;
        the container name (<prefix>-<name>) stays reachable."""
        for value in (name, alias or name):
            if not NAME.match(value):
                raise RuntimeError(f"Invalid container name: {value}")
        run(["docker", "rm", "-f", name], _quiet, timeout=60)
        network = [self.config.network] if not alias or alias == name else [self.config.network, "--network-alias", alias]
        direct = self.direct(alias or name)
        publish = ["-p", f"{direct[0]}:{direct[1]}:8000"] if direct else []
        cmd = [
            "docker", "run", "-d", "--name", name, "--network", *network, *publish,
            "--restart", "unless-stopped", "--label", "utilsparc.studio=app", image,
        ]  # fmt: skip
        return run(cmd, log, timeout=300) == 0

    def container_state(self, name: str) -> str | None:
        """running, exited… or None if the container does not exist."""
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
        """Deletes the application's repository in the Studio's Forgejo. True if it no longer exists."""
        status, data = self.api("DELETE", f"/repos/{self.config.org}/{slug}")
        if status in (204, 404):
            return True
        detail = data.get("message", data) if isinstance(data, dict) else data
        raise RuntimeError(f"Repository deletion refused ({status}): {detail}")

    def remove_app(self, name: str, image: str | None, log: Log = _quiet) -> bool:
        """The application's containers, volumes, private network and local image, then its Compose override."""
        if not NAME.match(name):
            raise RuntimeError(f"Invalid container name: {name}")
        ok = run(["docker", "compose", "-p", name, "down", "-v", "--remove-orphans"], log, timeout=300) == 0
        run(["docker", "rm", "-f", "-v", name], _quiet, timeout=60)  # old single container (before Compose)
        if image:
            run(["docker", "image", "rm", image], _quiet, timeout=120)
        folder = Path(os.environ.get("APP_HARNESS_HOME") or tempfile.gettempdir()) / "compose"
        (folder / f"{name}.yml").unlink(missing_ok=True)
        return ok

    def stop_app(self, name: str) -> None:
        """Stops all the application's containers (Compose project), and the old single container if it exists."""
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
        """Server Compose override: published image, no port on the host, `api` service (alone) on Caddy's network
        under the names <name> and <prefix>-<name>. The other services (database…) stay on the project's private
        network.
        With direct access by port, the `api` service is also published on the server's chosen address and port."""
        direct = self.direct(alias)
        ports = f"!override [{json.dumps(f'{direct[0]}:{direct[1]}:8000')}]" if direct else "!reset []"
        return (
            "services:\n"
            "  api:\n"
            f"    image: {json.dumps(image)}\n"
            f"    container_name: {json.dumps(name)}\n"
            "    restart: unless-stopped\n"
            f"    ports: {ports}\n"
            "    networks:\n"
            "      default: {}\n"
            "      utilsparc_apps:\n"
            f"        aliases: [{json.dumps(alias)}]\n"
            "networks:\n"
            "  utilsparc_apps:\n"
            f"    name: {json.dumps(self.config.network)}\n"
            "    external: true\n"
        )

    def deploy_app(self, dest: Path, name: str, alias: str, image: str, log: Log) -> bool:
        """Starts the application with its own containers (the repository's docker-compose.yml + the server override)."""
        for value in (name, alias):
            if not NAME.match(value):
                raise RuntimeError(f"Invalid container name: {value}")
        folder = Path(os.environ.get("APP_HARNESS_HOME") or tempfile.gettempdir()) / "compose"
        folder.mkdir(parents=True, exist_ok=True)
        override = folder / f"{name}.yml"
        override.write_text(self.compose_override(name, alias, image), encoding="utf-8")
        run(["docker", "rm", "-f", name], _quiet, timeout=60)  # old single container (before Compose)
        cmd = [
            "docker", "compose", "-p", name, "--project-directory", str(dest),
            "-f", str(dest / COMPOSE_FILE), "-f", str(override),
            "up", "-d", "--no-build", "--remove-orphans", "--wait", "--wait-timeout", "240",
        ]  # fmt: skip
        return run(cmd, log, cwd=dest, timeout=600) == 0
