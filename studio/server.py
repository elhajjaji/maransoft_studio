#!/usr/bin/env python3
"""UtilsParc Studio: graphical interface to create applications.

Usage :
    python server.py [--port 8765] [--parent FOLDER] [--open]

The server only listens on 127.0.0.1. Every /api/* call requires the session
token injected into the page (X-Studio-Token header) and a local Host header.
The administrator settings (Git, JFrog, default values) are described in settings.py; the
/api/admin/* routes also require an administrator session (X-Admin-Token header).
Server mode (UTILSPARC_MODE=server, see forge.py and auth.py): sign-in with Forgejo accounts; the page
token is the session's, administration is reserved for the "admin" role.
Standard library only: no dependency to install.
"""

from __future__ import annotations

import argparse
import atexit
import functools
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

STUDIO_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = STUDIO_DIR.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

import deploy as deployer  # noqa: E402
import livecheck  # noqa: E402
import versions  # noqa: E402  (studio/versions.py: versions, data copies, purge)
import developer  # noqa: E402  (studio/developer.py: Developer agent, Claude Code)
import auth  # noqa: E402  (studio/auth.py: sign-in in server mode)
import azdo  # noqa: E402  (studio/azdo.py: Azure DevOps connection, server mode)
import kube  # noqa: E402  (studio/kube.py: Kubernetes connection, server mode)
import forge  # noqa: E402  (studio/forge.py: server mode)
import publish  # noqa: E402  (studio/publish.py: public addresses, HTTPS, direct ports)
import ai_usage  # noqa: E402  (studio/ai_usage.py: share of the Claude limits used)
import codeview  # noqa: E402  (studio/codeview.py: read-only view of the generated code)
import claude_account  # noqa: E402  (studio/claude_account.py: Claude Code sign-in on the workstation)
import settings as conf  # noqa: E402  (studio/settings.py)
import export as exporter  # noqa: E402  (studio/export.py: image and deployment scripts)
import extract_doc  # noqa: E402
import scaffold  # noqa: E402
from harness_lib import (  # noqa: E402
    DOCKER_PREFIX_ENV,
    HARNESS_DIR,
    docker_name,
    format_report,
    normalize_docker_prefix,
    run_gates,
    utf8_stdio,
)

STATIC_DIR = STUDIO_DIR / "static"
SHARED_DIR = PLUGIN_ROOT / "templates" / "python-api" / "src" / "__package__" / "web" / "static"
# Design system components shared with the generated applications (closed list).
SHARED_FILES = {
    "tokens.css": SHARED_DIR / "css" / "tokens.css",
    "app.css": SHARED_DIR / "css" / "app.css",
    "theme.js": SHARED_DIR / "js" / "theme.js",
    "logo.svg": SHARED_DIR / "img" / "logo.svg",
}
STATIC_NAME = re.compile(r"^(?:[a-z0-9-]+\.(?:css|js|svg|png)|help/[a-z0-9-]+(?:\.[a-z]{2})?\.(?:mp4|jpg|m4a|vtt)|guide/[a-z0-9-]+(?:\.[a-z]{2})?\.(?:md|svg)|i18n/[a-z]{2}\.json)$")
ORG_LOGO = re.compile(r"^/org/(logo-[0-9a-f]{8}\.(?:png|jpg|webp))$")
MEDIA_CHUNK = 256 * 1024
RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
JOB_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})$")
JOB_CANCEL_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})/cancel$")
JOB_DIAG_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})/diagnostic$")
APP_ACTION_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/(run|stop|open|forget|delete|brief|export|integrate|change|rollback|purge-versions|tag-version)$")
APP_EXPORT_FILE = re.compile(r"^/api/apps/([0-9a-f]{12})/exports/([A-Za-z0-9._-]{1,120}\.zip)$")
APP_CODE_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/code/(tree|file|history|commit)$")
APP_BRIEF_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/brief$")
APP_VERSIONS_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/versions$")
UPLOAD_REMOVE_PATH = re.compile(r"^/api/uploads/([0-9a-f]{16})/remove$")
USER_ACTION_PATH = re.compile(r"^/api/admin/users/([A-Za-z0-9][A-Za-z0-9._-]{0,38})/(role|password|active)$")
CLAUDE_ON_SERVER = "Reserved for the Studio's administrators: they sign the Studio's Claude Code in."
CLAUDE_ACTIONS = {"/api/claude/login", "/api/claude/code", "/api/claude/cancel", "/api/claude/logout", "/api/claude/install"}
ADMIN_PATHS = {"/api/admin/setup", "/api/admin/login", "/api/admin/logout", "/api/admin/settings", "/api/admin/password"}
STUDIO_NAME = "UtilsParc Studio"
AUTH_PAGE = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} · UtilsParc Studio</title>
  <link rel="stylesheet" href="/shared/tokens.css">
  <link rel="stylesheet" href="/shared/app.css">
  <link rel="stylesheet" href="/static/studio.css">
  <link rel="icon" href="/static/utilsparc-mark.png" type="image/png">
</head>
<body class="auth-page">
  <main class="auth-card">
    <img src="/static/utilsparc-studio-logo.png" alt="UtilsParc Studio" width="190" height="52">
    <h1>{title}</h1>
    <p>{message}</p>
    <a class="btn main" href="{href}">{label}</a>
  </main>
</body>
</html>
"""
MAX_UPLOAD = 30 * 1024 * 1024
MAX_UPLOADS = 20
# Paths passed to VS Code (through code.cmd on Windows): safe characters only.
SAFE_PATH = re.compile(r"^[A-Za-z0-9 _\-.:\\/()]+$")
MAX_BODY = 64 * 1024
MAX_LOG_LINES = 2000
# Application description (Markdown, several lines): versioned in the registry and in the repository.
MAX_BRIEF = 12_000
MAX_BRIEF_VERSIONS = 50
BRIEF_FILE = Path(HARNESS_DIR) / "specs" / "besoin.md"
BRIEF_HISTORY_FILE = Path(HARNESS_DIR) / "specs" / "besoin-historique.md"
JOB_KEEP = 3600  # seconds during which a finished task stays listed

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("image/jpeg", ".jpg")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("text/vtt", ".vtt")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("text/markdown", ".md")

TEMPLATE_INFO: dict[str, dict[str, Any]] = {
    "python-api": {
        "title": "Python web application",
        "summary": "FastAPI + interactive interface, ready for Docker.",
        "features": [
            "Register, search, records and log",
            "Auto / Light / Dark theme",
            "pytest tests ≥ 80 %, ruff, mypy strict",
            "Non-root Dockerfile, compose, GitHub CI",
        ],
        "recommended": True,
    }
}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "font-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OPTION_DEFAULTS = (
    ("git", True), ("install", True), ("develop", False), ("gates", True), ("deploy", False), ("publish", False),
    ("azure", False), ("kube", False), ("diagnostic", False),
)  # fmt: skip
# Applications created by the Studio carry this prefix in Docker (Compose project, containers, image).
STUDIO_DOCKER_PREFIX = "app"
TITLE_PREFIX = re.compile(r"^(cahier des charges|cdc|sp[ée]cifications?( fonctionnelles)?|expression de besoins?|(functional )?specifications?|requirements?( document| specification)?|srs)\s*[:–—-]?\s*", re.I)


def harness_home() -> Path:
    return Path(os.environ.get("APP_HARNESS_HOME") or Path.home() / ".app-harness")


def clean_env() -> dict[str, str]:
    """Environment of subprocesses: without the Studio's venv, without progress bars."""
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}}
    env["UV_NO_PROGRESS"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# --------------------------------------------------------------------------- registry


class Registry:
    """Applications created by the Studio, stored in ~/.app-harness/apps.json."""

    def __init__(self, home: Path) -> None:
        self.file = home / "apps.json"
        self.lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [a for a in data if isinstance(a, dict) and "id" in a] if isinstance(data, list) else []

    def _save(self, apps: list[dict[str, Any]]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(apps, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.file)

    def all(self) -> list[dict[str, Any]]:
        with self.lock:
            return self._load()

    def get(self, app_id: str) -> dict[str, Any] | None:
        return next((a for a in self.all() if a["id"] == app_id), None)

    def add(self, app: dict[str, Any]) -> None:
        with self.lock:
            apps = [a for a in self._load() if a["id"] != app["id"]]
            apps.insert(0, app)
            self._save(apps)

    def forget(self, app_id: str) -> None:
        with self.lock:
            self._save([a for a in self._load() if a["id"] != app_id])

    def touch(self, app_id: str, kind: str) -> None:
        """Counts a use (launch, code opening) and remembers the date of the last one."""
        with self.lock:
            apps = self._load()
            for app in apps:
                if app["id"] == app_id:
                    uses = dict(app.get("uses") or {})
                    uses[kind] = int(uses.get(kind, 0)) + 1
                    uses["last"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    app["uses"] = uses
            self._save(apps)


def app_id_for(path: Path) -> str:
    return uuid.uuid5(uuid.NAMESPACE_URL, path.resolve().as_uri()).hex[:12]


# --------------------------------------------------------------------------- workstation tools


def tool_version(cmd: list[str], timeout: float = 6) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
            [exe, *cmd[1:]],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=clean_env(),
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    lines = (out.stdout or out.stderr).strip().splitlines()
    return lines[0] if lines else ""


def default_docker_prefix(values: dict[str, Any] | None = None) -> str:
    """Proposed Docker prefix: administrator setting, otherwise APP_HARNESS_DOCKER_PREFIX (even empty), otherwise "app"."""
    configured = ((values or {}).get("general") or {}).get("docker_prefix")
    try:
        if isinstance(configured, str):
            return normalize_docker_prefix(configured)
        return normalize_docker_prefix(os.environ.get(DOCKER_PREFIX_ENV, STUDIO_DOCKER_PREFIX))
    except ValueError:
        return STUDIO_DOCKER_PREFIX


@functools.lru_cache(maxsize=1)
def _git_user_name() -> str:
    try:
        out = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


DEFAULT_TEAM = "My team"


def branding(values: dict[str, Any] | None) -> dict[str, str]:
    """Displayed signature (Studio and generated applications): Settings > General, otherwise neutral values."""
    general = (values or {}).get("general") or {}
    return {
        "organization": str(general.get("organization") or "").strip() or scaffold.DEFAULT_ORGANIZATION,
        "team": str(general.get("team") or "").strip() or DEFAULT_TEAM,
    }


def organization_info(values: dict[str, Any] | None) -> dict[str, str]:
    """Settings > Organisation shown in the Studio (sidebar, footer) and copied into the generated applications."""
    org = (values or {}).get("organization") or {}
    logo = str(org.get("logo") or "")
    return {
        "color": str(org.get("color") or ""),
        "contact": str(org.get("contact") or ""),
        "legal": str(org.get("legal") or ""),
        "language": str(org.get("language") or ""),
        "logo_url": f"/org/{logo}" if logo else "",
    }


def user_trigram(values: dict[str, Any] | None = None, user: Any = None) -> str:
    """Trigram of the person generating: their account (server mode), otherwise Settings > General,
    otherwise derived from the Git author's name (First Last → FLA). Empty if unknown."""
    if user is not None:
        return scaffold.normalize_trigram(scaffold.trigram_from(getattr(user, "name", "") or ""))
    values = values or {}
    configured = scaffold.normalize_trigram(((values.get("general") or {}).get("trigram")) or "")
    if configured:
        return configured
    # the commit author in Settings may be a team: only the personal Git name counts
    return scaffold.normalize_trigram(scaffold.trigram_from(_git_user_name()))


def integrations(values: dict[str, Any], docker_running: bool, home: Path | None = None) -> dict[str, Any]:
    """Non-sensitive summary of the integrations, for the wizard (no token, no username)."""
    git, jfrog, azure, cluster = values["git"], values["jfrog"], values["azure"], values["kube"]
    return {
        "kube": {
            "enabled": bool(cluster["enabled"]),
            "namespace": cluster["namespace"] if cluster["enabled"] else "",
            "example_url": kube_target(cluster).url("<name>") if cluster["enabled"] and cluster["domain"] else "",
            "ready": bool(cluster["enabled"] and home and kube.read_token(home)),
        },
        "azure": {
            "enabled": bool(azure["enabled"]),
            "target": f"{azure['url']}/{azure['project']}" if azure["enabled"] else "",
            "pipeline": bool(azure["pipeline"]),
            "ready": bool(azure["enabled"] and home and azdo.has_pat(home)),
        },
        "git": {
            "enabled": bool(git["enabled"]),
            "remote": git["remote_template"] if git["enabled"] else "",
            "branch": git["default_branch"],
            "push": bool(git["enabled"] and git["push"] and git["remote_template"]),
        },
        "jfrog": {
            "enabled": bool(jfrog["enabled"]),
            "target": f"{jfrog['registry']}/{jfrog['repository']}" if jfrog["enabled"] else "",
            "ready": bool(jfrog["enabled"] and docker_running and conf.docker_logged_in(jfrog["registry"])),
        },
    }


def environment(
    default_parent: Path, settings: conf.Settings | None = None, server: forge.ServerConfig | None = None
) -> dict[str, Any]:
    uv = tool_version(["uv", "--version"])
    git = tool_version(["git", "--version"])
    docker = tool_version(["docker", "--version"])
    docker_running = docker is not None and tool_version(["docker", "info", "--format", "{{.ServerVersion}}"], 8) is not None
    values = settings.load() if settings else {k: dict(v) for k, v in conf.DEFAULTS.items()}
    return {
        "tools": {
            "python": {"ok": True, "version": f"Python {sys.version.split()[0]}"},
            "uv": {"ok": uv is not None, "version": uv},
            "git": {"ok": git is not None, "version": git},
            "docker": {"ok": docker is not None, "version": docker, "running": docker_running},
            "vscode": {"ok": shutil.which("code") is not None, "version": None},
            "claude": {"ok": claude_account.exe() is not None, "version": None},
        },
        "agent": developer.status(server is not None),
        "default_parent": str(default_parent),
        "accents": list(scaffold.ACCENTS),
        "default_description": scaffold.DEFAULT_DESCRIPTION,
        "docker_prefix": default_docker_prefix(values),
        "trigram": user_trigram(values),
        **branding(values),
        "org": organization_info(values),
        "export": {"include_image": bool((values.get("export") or {}).get("include_image", True))},
        "admin_configured": bool(settings and settings.admin_configured()),
        "mode": "server" if server else "local",
        "server": {
            "forgejo": server.forgejo_public_url,
            "org": server.org,
            "apps_domain": server.apps_domain,
            "registry": server.registry,
            "example_url": server.app_url("<name>"),
            "studio_url": server.public_url(server.studio_hosts[0]) if server.studio_hosts else "",
            "direct_ports": bool((values.get("publication") or {}).get("direct_ports")),
        }
        if server
        else None,
        **integrations(values, docker_running, settings.file.parent if settings else None),
    }


def templates() -> list[dict[str, Any]]:
    return [
        {"id": name, "title": name, "summary": "", "features": [], "recommended": False, **TEMPLATE_INFO.get(name, {})}
        for name in scaffold.available_templates()
    ]


def inside_studio(path: Path) -> bool:
    """The Studio folder is a Claude Code plugin: Claude Code refuses any write by the agent there."""
    return path.resolve().is_relative_to(PLUGIN_ROOT.resolve())


def safe_parent(path: Path) -> Path:
    """Default parent folder, never inside the Studio folder (started from studio/ for example)."""
    return PLUGIN_ROOT.parent if inside_studio(path) else path


def req_dest(req: dict[str, Any]) -> Path:
    """Application folder of a validated request (fallback: parent + technical name derived from the name)."""
    if req.get("dest"):
        return Path(req["dest"])
    return Path(req["parent"]) / scaffold.technical_name(req["name"])


def req_tech(req: dict[str, Any]) -> str:
    return req.get("tech") or req_dest(req).name


def app_slug(dest: Path) -> str:
    """Docker / URL / repository identifier of an application: folder name, "_" replaced by "-"."""
    return dest.name.lower().replace("_", "-")


def check_target(
    name: str,
    parent: str = "",
    folder: str = "",
    trigram: str = "",
    reserved: frozenset[str] | set[str] = frozenset(),
    tech_name: str = "",
) -> dict[str, Any]:
    """Checks the application folder.

    `folder`: full path chosen by the person (its last segment is the technical name);
    otherwise `parent` + technical name: `tech_name` when the person typed one, else derived from the name
    (stop words removed, prefixed with the trigram).
    """
    name = name.strip()
    if not name:
        return {"ok": False, "field": "name", "message": "Give the application a name."}
    if len(name) > 80:
        return {"ok": False, "field": "name", "message": "80 characters at most."}
    chosen = tech_name.strip().lower().replace("-", "_").replace(" ", "_")
    try:
        computed = scaffold.technical_name(name, trigram)
    except ValueError:
        if not chosen:
            return {"ok": False, "field": "tech", "message": "No technical name can be derived from this name: enter one."}
        computed = ""
    tech = chosen or computed
    # A name without Latin letters only gives an anonymous identifier (app_3f2a1c): better to choose one.
    generated = not chosen and bool(re.search(r"(^|_)app_[0-9a-f]{6}$", computed))
    if chosen and not folder.strip() and not scaffold.TECH_NAME.match(chosen):
        return {
            "ok": False, "field": "tech", "tech": chosen,
            "message": "Technical name: lowercase letters, digits and “_”, starting with a letter, 2 to 60 characters (e.g. ael_expenses).",
        }  # fmt: skip
    if folder.strip():
        dest = Path(folder.strip().rstrip("\\/")).expanduser()
        tech = dest.name
    else:
        base = Path(parent.strip()).expanduser() if parent.strip() else None
        if base is None or not base.is_absolute():
            return {"ok": False, "field": "parent", "message": "Enter a full folder path (e.g. D:\\dev\\expenses).", "tech": tech}
        dest = base / tech
    result = {"tech": tech, "slug": tech.replace("_", "-"), "package": tech, "dest": str(dest), "computed": computed, "generated": generated}
    if not dest.is_absolute() or dest.parent == dest:
        return {"ok": False, "field": "parent", "message": "Enter a full folder path (e.g. D:\\dev\\expenses).", **result}
    if not scaffold.TECH_NAME.match(tech):
        return {
            "ok": False,
            "field": "parent",
            "message": f"Folder name “{tech}”: lowercase letters, digits and “_”, starting with a letter (e.g. {computed or 'ael_expenses'}).",
            **result,
        }
    if result["slug"] in reserved:
        return {"ok": False, "field": "tech" if chosen else "name", "message": f"The address “{result['slug']}” is reserved on this server: choose another name.", **result}
    if inside_studio(dest):
        return {"ok": False, "field": "parent", "message": f"This folder is part of {STUDIO_NAME}: the Developer agent cannot write there. Choose another one (e.g. {PLUGIN_ROOT.parent}).", **result}
    existing = next((p for p in dest.parents if p.exists()), None)
    if existing is None or not existing.is_dir():
        return {"ok": False, "field": "parent", "message": f"The drive or folder “{dest.anchor or dest.parent}” does not exist.", **result}
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        return {"ok": False, "field": "parent", "message": f"The folder “{dest.name}” already exists and is not empty.", **result}
    created = "" if dest.parent.is_dir() else f" (the folder {dest.parent} will be created)"
    return {"ok": True, "message": "Name available." + created, **result}


# --------------------------------------------------------------------------- creations


@dataclass
class Step:
    key: str
    label: str
    status: str = "pending"  # pending | running | ok | warn | fail | skip
    detail: str = ""


@dataclass
class Job:
    id: str
    steps: list[Step]
    status: str = "running"  # running | ok | warn | fail | cancelled
    log: list[str] = field(default_factory=list)
    app: dict[str, Any] | None = None
    error: str = ""
    deployed: str | None = None
    name: str = ""
    owner: str = ""  # login of the person who started the task (server mode)
    target: str = ""  # application folder: two simultaneous generations never write there together
    started: float = field(default_factory=time.time)
    ended: float | None = None
    current: str = ""  # current step: each log line is attached to it (log per agent)
    entries: list[tuple[str, str, str]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)  # stop requested
    procs: set[subprocess.Popen[str]] = field(default_factory=set, repr=False)  # processes to kill if stopped
    diag: developer.Diagnostic | None = field(default=None, repr=False)  # "Claude diagnostic" option
    diag_file: str = ""  # saved report (the Studio's diagnostics folder)
    kind: str = "create"  # create | evolve (change requests integrated into an existing application)

    def check(self) -> None:
        """Raises Cancelled if a stop was requested (before a long command)."""
        if self.cancel.is_set():
            raise Cancelled("Generation stopped")

    def track(self, proc: subprocess.Popen[str]) -> None:
        """Attaches a process to the task: stopping kills it at once."""
        with self.lock:
            self.procs.add(proc)
        if self.cancel.is_set():
            kill_tree(proc)

    def untrack(self, proc: subprocess.Popen[str]) -> None:
        with self.lock:
            self.procs.discard(proc)

    def write(self, line: str) -> None:
        with self.lock:
            text = line.rstrip()
            self.log.append(text)
            self.entries.append((time.strftime("%H:%M:%S"), self.current, text))
            del self.log[:-MAX_LOG_LINES]
            del self.entries[:-MAX_LOG_LINES]

    def summary(self) -> dict[str, Any]:
        """Light view, for the hourglass: without the log."""
        with self.lock:
            steps = [asdict(s) for s in self.steps]
            done = sum(s["status"] not in {"pending", "running"} for s in steps)
            running = any(s["status"] == "running" for s in steps)
            return {
                "id": self.id,
                "name": self.name,
                "status": self.status,
                "current": self.current,
                "percent": round((done + (0.5 if running else 0)) / max(len(steps), 1) * 100),
                "steps": steps,
                "app": {"id": self.app["id"], "name": self.app["name"]} if self.app else None,
                "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.started)),
                "has_diagnostic": self.diag is not None,
                "kind": self.kind,
            }

    def snapshot(self) -> dict[str, Any]:
        summary = self.summary()
        with self.lock:
            return {
                **summary,
                "log": list(self.log),
                "entries": [{"t": t, "step": s, "text": x} for t, s, x in self.entries],
                "app": self.app,
                "error": self.error,
                "deployed": self.deployed,
                "diagnostic": (
                    {"counts": self.diag.counts(), "blocking": self.diag.blocking(), "file": Path(self.diag_file).name if self.diag_file else ""}
                    if self.diag
                    else None
                ),
            }


class Cancelled(RuntimeError):
    """The person stopped the generation."""


def kill_tree(proc: subprocess.Popen[Any]) -> None:
    """Kills a process and its children (on Windows, Claude Code itself starts uv, pytest…)."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False, creationflags=NO_WINDOW)  # noqa: S603, S607
    if proc.poll() is None:
        proc.kill()


def stream(job: Job, cmd: list[str], cwd: Path, timeout: int = 900, collect: list[str] | None = None) -> int:
    """Runs a command and copies its output, line by line, to the creation log (and to collect)."""
    job.check()
    exe = shutil.which(cmd[0]) or cmd[0]
    job.write(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(  # noqa: S603 - resolved executable, fixed arguments
        [exe, *cmd[1:]],
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=clean_env(),
        creationflags=NO_WINDOW,
    )
    job.track(proc)
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            job.write(line)
            if collect is not None:
                collect.append(line)
        code = proc.wait()
        job.check()
        return code
    finally:
        timer.cancel()
        job.untrack(proc)


class Creator:
    def __init__(
        self, registry: Registry, settings: conf.Settings | None = None, platform: forge.Forge | None = None
    ) -> None:
        self.registry = registry
        self.settings = settings
        self.platform = platform
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        # full deletion of an application (provided by Studio: purge_app); called after a stop
        self.purge: Callable[[dict[str, Any]], list[dict[str, str]]] | None = None

    def start(self, req: dict[str, Any]) -> Job:
        if self.platform:
            return self._launch(req, self._server_steps(req))
        opts = req["options"]
        steps = [Step("scaffold", "Generating the files")]
        if req["documents"]:
            steps.append(Step("sources", "Importing the requirements"))
        if opts["git"]:
            steps.append(Step("git", "Git repository"))
        if opts["install"]:
            steps.append(Step("install", "Installing the dependencies (uv)"))
        if opts.get("develop"):
            steps.append(Step("develop", "Building the application (Developer agent)"))
            if opts.get("diagnostic"):
                steps.append(Step("diagnostic", "Claude diagnostic: errors and blocks"))
        if opts["gates"]:
            steps.append(Step("gates", "Quality checks: lint, types, tests"))
        if opts["deploy"]:
            steps.append(Step("deploy", "Docker deployment and smoke test"))
        values = self.settings.load() if self.settings else {k: dict(v) for k, v in conf.DEFAULTS.items()}
        git = values["git"]
        if opts["git"] and git["enabled"] and git["push"] and git["remote_template"]:
            steps.append(Step("push", "Git publication: initial commit and push"))
        if opts["publish"]:
            steps.append(Step("publish", "Publishing the image to JFrog"))
        return self._launch(req, steps)

    @staticmethod
    def _server_steps(req: dict[str, Any]) -> list[Step]:
        """Server mode: Forgejo repository, image published to its registry, application started in a container."""
        opts = req["options"]
        steps = [Step("scaffold", "Generating the files")]
        if req["documents"]:
            steps.append(Step("sources", "Importing the requirements"))
        if opts["install"]:
            steps.append(Step("install", "Installing the dependencies (uv)"))
        if opts.get("develop"):
            steps.append(Step("develop", "Building the application (Developer agent)"))
            if opts.get("diagnostic"):
                steps.append(Step("diagnostic", "Claude diagnostic: errors and blocks"))
        if opts["gates"]:
            steps.append(Step("gates", "Quality checks: lint, types, tests"))
        if opts["git"]:
            steps.append(Step("forge", "Forgejo repository and first commit"))
        if opts["azure"]:
            steps.append(Step("azure", "Azure DevOps repository"))
        if opts["deploy"]:
            steps.append(Step("deploy", "Image published and application started"))
        if opts["publish"]:
            steps.append(Step("publish", "Publishing the image to JFrog"))
        if opts["kube"]:
            steps.append(Step("kube", "Deploying to Kubernetes"))
        return steps

    def _launch(self, req: dict[str, Any], steps: list[Step]) -> Job:
        values = self.settings.load() if self.settings else {k: dict(v) for k, v in conf.DEFAULTS.items()}
        req = {**req, "settings": values}
        target = str(req_dest(req).resolve()).lower()
        job = Job(uuid.uuid4().hex, steps, name=req["name"], owner=(req.get("owner") or {}).get("login", ""), target=target)
        if req.get("evolve") or req.get("rollback"):
            job.kind, job.app = ("evolve" if req.get("evolve") else "rollback"), dict(req["app"])
        if any(s.key == "diagnostic" for s in steps):
            job.diag = developer.Diagnostic()
        with self.lock:
            if any(j.status == "running" and j.target == target for j in self.jobs.values()):
                if req.get("evolve") or req.get("rollback"):
                    raise RuntimeError(f"A task is already running on “{req['name']}”: wait until it ends.")
                raise RuntimeError(f"“{req['name']}” is already being generated: choose another name.")
            now = time.time()
            for old in [k for k, j in self.jobs.items() if j.ended and now - j.ended > JOB_KEEP]:
                del self.jobs[old]
            self.jobs[job.id] = job
        if job.kind in {"evolve", "rollback"} and job.app:  # the application's page and its agent log follow this task
            job.app = {**(self.registry.get(job.app["id"]) or job.app), "job": job.id}
            self.registry.add(job.app)
        threading.Thread(target=self._run, args=(job, req), daemon=True).start()
        return job

    def evolve(self, app: dict[str, Any], user: auth.User | None, documents: list[tuple[str, str]] | None = None) -> Job:
        """Integrates the change requests not yet built into an existing application: Developer agent on its code,
        checks, then (only if everything is green) commit and push, new image and redeployment. Otherwise, and when
        stopped, the code goes back to its last commit: the application in service does not change."""
        if not app.get("agent"):
            raise RuntimeError("This application was not built by the Developer agent: there is nothing to evolve.")
        requests = pending_requests(app)
        if not requests:
            raise RuntimeError("No request to integrate: add one in the Description tab first.")
        dest = Path(app["path"])
        if not (dest / HARNESS_DIR).is_dir():
            raise RuntimeError("Application folder not found (moved or deleted).")
        if not (dest / ".git").is_dir():
            raise RuntimeError("This application has no Git repository: its changes could not be undone, integration refused.")
        state = developer.status(self.platform is not None)
        if not state["ready"]:
            raise RuntimeError(state["why"])
        if not run_quiet(["git", "rev-parse", "-q", "--verify", "HEAD"], dest).strip():  # workstation: repository never committed
            if not forge.commit_all(dest, f"{app['name']} as built ({STUDIO_NAME})", lambda _line: None, None, "studio@utilsparc.local"):
                raise RuntimeError("Cannot record the current state of the code in Git: integration refused.")
        history = list(app.get("brief_history") or [])
        steps = [Step("develop", "Integrating the requests (Developer agent)")]
        steps.append(Step("commit", "Forgejo commit and push" if self.platform and app.get("repo") else "Git commit"))
        if self.platform and app.get("container") or not self.platform and deployed_url(app):
            steps.append(Step("deploy", "New image and redeployment" if self.platform else "Docker redeployment and smoke test"))
        owner = {"login": user.login, "name": user.name, "email": user.email} if user else None
        req = {
            "evolve": True,
            "app": app,
            "name": app["name"],
            "dest": str(dest),
            "documents": [path for path, _ in documents or []],
            "brief": app.get("brief", ""),
            "brief_history": history,
            "container": app.get("container") or "",
            "owner": owner,
            "prompt": developer.evolve_prompt(
                app["name"],
                [(e["version"], BRIEF_KINDS[brief_kind(e)], e["text"]) for e in requests],
                history[-1]["version"],
                [name for _, name in documents or []],
            ),
        }
        return self._launch(req, steps)

    def rollback(self, app: dict[str, Any], version: str, restore_data: bool, user: auth.User | None, home: Path) -> Job:
        """Puts an earlier version back in service: its code (new commit), its image and, if asked, its data."""
        if not self.platform:
            raise RuntimeError("Going back to an earlier version is available in server mode.")
        dest = Path(app["path"])
        if not (dest / ".git").is_dir() or not app.get("container") or not app.get("image"):
            raise RuntimeError("This application has no version to go back to.")
        listed = versions.version_list(app, home, True)
        found = next((v for v in listed if v["version"] == version), None)
        if found is None or not found["can_restore"]:
            raise RuntimeError("This version cannot be put back (unknown, in service or purged).")
        if restore_data and not versions.folder_size(versions.backup_folder(home, str(app["slug"]), version)):
            raise RuntimeError("No data copy exists for this version: go back without its data.")
        release = next(r for r in versions.git_releases(dest) if r["version"] == version)
        top = max((v["version"] for v in listed), key=versions.version_key)
        owner = {"login": user.login, "name": user.name, "email": user.email} if user else None
        req = {
            "rollback": {
                "version": version, "commit": release["commit"], "built": release["built"], "top": top,
                "restore_data": restore_data, "image_name": app["image"].rsplit("/", 1)[-1].partition(":")[0],
            },
            "app": app, "name": app["name"], "dest": str(dest), "documents": [], "brief": app.get("brief", ""),
            "brief_history": list(app.get("brief_history") or []), "container": app["container"], "owner": owner,
        }  # fmt: skip
        steps = [Step("rollback", f"Restoring the code of version {version}"), Step("deploy", f"Version {version} back in service")]
        return self._launch(req, steps)

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        """Stops a generation: the running process is killed, then everything built is deleted."""
        job = self.get(job_id)
        if job is None or job.status != "running" or job.cancel.is_set():
            return job
        job.cancel.set()
        job.write("Stop requested: stopping the current step, then deleting what was built")
        with job.lock:
            procs = list(job.procs)
        for proc in procs:
            kill_tree(proc)
        return job

    def running_for(self, app_id: str) -> Job | None:
        """The running task on this application, if there is one."""
        with self.lock:
            return next((j for j in self.jobs.values() if j.status == "running" and (j.app or {}).get("id") == app_id), None)

    def visible(self, user: auth.User | None, server: bool) -> list[Job]:
        """Running or recent tasks: all of them on the workstation; one's own (all for an administrator) on the server."""
        with self.lock:
            jobs = sorted(self.jobs.values(), key=lambda j: j.started, reverse=True)
        if not server:
            return jobs
        if user is None:
            return []
        return [j for j in jobs if user.is_admin or j.owner == user.login]

    def _run(self, job: Job, req: dict[str, Any]) -> None:
        try:
            self._run_steps(job, req)
        finally:
            with job.lock:
                job.current, job.ended = "", time.time()

    def _run_steps(self, job: Job, req: dict[str, Any]) -> None:
        dest = req_dest(req)
        ctx = {"installed": False, "git": False, "image": False}
        for index, step in enumerate(job.steps):
            if job.cancel.is_set():
                break
            with job.lock:
                job.current = step.key
            step.status = "running"
            try:
                self._step(job, step, req, dest, ctx)
            except Exception as exc:  # noqa: BLE001 - any error is shown to the user
                if job.cancel.is_set():
                    break
                step.status, step.detail = "fail", str(exc)
                job.write(f"Error: {exc}")
            if job.cancel.is_set():
                break
            if index == 0 and step.status == "fail":
                for rest in job.steps[1:]:
                    rest.status, rest.detail = "skip", "Generation impossible"
                job.error = step.detail
                break
        if req.get("evolve") and not ctx.get("committed"):
            self._restore(job, dest, ctx)
        if job.cancel.is_set():
            if req.get("evolve"):
                for step in job.steps:
                    if step.status in {"pending", "running"}:
                        step.status, step.detail = "skip", "Interrompu"
                with job.lock:
                    job.status, job.error = "cancelled", "Integration stopped: the code is back to its previous version, the application has not changed"
                job.write(job.error)
                return
            self._abort(job, dest)
            return
        statuses = {s.status for s in job.steps}
        with job.lock:
            if job.steps[0].status == "fail":
                job.status = "fail"
            else:
                job.status = "warn" if statuses & {"fail", "warn"} else "ok"

    def _save_diagnostic(self, job: Job, dest: Path | None) -> Path | None:
        """Claude diagnostic report: in the Studio folder (kept even if the application is deleted)
        and, if it still exists, in the application's .harness/reports."""
        if not job.diag:
            return None
        folder = self.registry.file.parent / "diagnostics"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{scaffold.slugify(job.name) or 'application'}"
        report = folder / f"{stem}.md"
        report.write_text(job.diag.markdown(job.name), encoding="utf-8")
        (folder / f"{stem}.json").write_text(json.dumps(job.diag.as_dict(job.name), ensure_ascii=False, indent=2), encoding="utf-8")
        if dest is not None and (dest / ".harness").is_dir():
            (dest / ".harness" / "reports").mkdir(parents=True, exist_ok=True)
            (dest / ".harness" / "reports" / "diagnostic-claude.md").write_text(job.diag.markdown(job.name), encoding="utf-8")
        with job.lock:
            job.diag_file = str(report)
        return report

    def _diagnostic(self, job: Job, step: Step, dest: Path) -> None:
        assert job.diag is not None
        report = self._save_diagnostic(job, dest)
        for line in job.diag.markdown(job.name).splitlines():
            if line.startswith(("| ", "- ", "**")) and not line.startswith("|---"):
                job.write(line)
        job.write(f"Report: {report}")
        blocking = job.diag.blocking()
        step.status = "warn" if blocking else "ok"
        step.detail = job.diag.summary().capitalize() + (": probable block at the institution level" if blocking else "")

    def _abort(self, job: Job, dest: Path) -> None:
        """After a stop: deletes what the generation built (code, git, containers, image, repository)."""
        for step in job.steps:
            if step.status in {"pending", "running"}:
                step.status, step.detail = "skip", "Interrompu"
        with job.lock:
            job.current = "cleanup"
        job.write("— Deleting what was built")
        if job.diag and not job.diag_file:  # the report outlives the application's deletion
            job.write(f"Claude diagnostic saved: {self._save_diagnostic(job, None)}")
        with job.lock:
            app = dict(job.app) if job.app else None
        items: list[dict[str, str]] = []
        if app and self.purge:
            items = self.purge(app)
        elif (dest / ".harness").is_dir() and not inside_studio(dest):  # generated but not yet in the list
            _rmtree(dest)
            items = [{"key": "folder", "label": f"Folder {dest}", "status": "ok" if not dest.exists() else "fail", "detail": ""}]
        for item in items:
            job.write(f"[{item['status']}] {item['label']}" + (f": {item['detail']}" if item.get("detail") else ""))
        left = [i["label"] for i in items if i["status"] in {"fail", "manual"}]
        with job.lock:
            job.status, job.app, job.deployed = "cancelled", None, None
            job.error = "Generation stopped" + (
                f"; to delete by hand: {', '.join(left)}" if left else ": everything that had been built is deleted"
            )
        job.write(job.error)

    def _brand(self, values: dict[str, Any] | None) -> dict[str, Any]:
        """Settings > Organisation for the new application: contact, legal notice and the logo file."""
        org = (values or {}).get("organization") or {}
        logo = self.settings.logo_path() if self.settings else None
        return {"contact": org.get("contact", ""), "legal": org.get("legal", ""), "logo": str(logo) if logo else ""}

    def _step(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        job.check()
        if step.key == "scaffold":
            files = scaffold.scaffold(
                req["name"],
                req["template"],
                dest,
                description=req["description"],
                accent=req["accent"],
                docker_prefix=req["docker_prefix"],
                tech=req_tech(req),
                organization=branding(req.get("settings"))["organization"],
                brand=self._brand(req.get("settings")),
            )
            job.write(f"Technical name: {req_tech(req)}")
            job.write(f"Docker name: {docker_name(app_slug(dest), req['docker_prefix'])}")
            job.write(f"Application generated: {dest} ({len(files)} files)")
            if req.get("brief"):
                history = [brief_entry(req["brief"], (req.get("owner") or {}).get("name", ""), 1)]
                req["brief_history"] = history  # copied as is into the registry (_register)
                files = [*files, *write_brief(dest, history)]
                job.write(f"Application description saved: {BRIEF_FILE.as_posix()}")
            azure = req["settings"]["azure"]
            if self.platform and req["options"]["azure"] and azure["enabled"] and azure["pipeline"]:
                (dest / azdo.PIPELINE_FILE).write_text(azdo.PIPELINE_YAML, encoding="utf-8", newline="\n")
                files = [*files, dest / azdo.PIPELINE_FILE]
                job.write(f"Azure DevOps pipeline added: {azdo.PIPELINE_FILE}")
            step.status, step.detail = "ok", f"{len(files)} files created"
            self._register(job, req, dest)
        elif step.key == "sources":
            results = extract_doc.import_sources(dest, [Path(p) for p in req["documents"]])
            for r in results:
                job.write(f"[{r.status}] {r.source} ({r.kind}, {r.words} words): {r.title}" + (f" ({r.note})" if r.note else ""))
            words = sum(r.words for r in results)
            to_read = sum(r.status != "ok" for r in results)
            step.status = "ok"
            step.detail = f"{len(results)} document(s), {words:,} mots extraits".replace(f"{words:,}", f"{words:,}".replace(",", "'"))
            if to_read:
                step.detail += f"; {to_read} to be read by the agent (image or scanned PDF)"
        elif step.key == "develop":
            self._develop(job, step, req, dest, ctx)
        elif step.key == "diagnostic":
            self._diagnostic(job, step, dest)
        elif step.key == "forge":
            self._forge(job, step, req, dest)
        elif step.key == "azure":
            self._azure(job, step, req, dest)
        elif step.key == "kube":
            self._kube(job, step, req, dest)
        elif step.key == "commit":
            self._commit_evolution(job, step, req, dest, ctx)
        elif step.key == "rollback":
            self._rollback_code(job, step, req, dest, ctx)
        elif step.key == "deploy" and req.get("rollback"):
            self._rollback_deploy(job, step, req, dest)
        elif step.key == "deploy" and req.get("evolve") and not ctx.get("committed"):
            step.status, step.detail = "skip", "Nothing new to deploy: the application in service has not changed"
        elif step.key == "deploy" and ctx.get("unbuilt"):
            step.status, step.detail = "skip", "The Developer agent built nothing: the empty template is not deployed"
        elif step.key == "deploy" and self.platform:
            self._server_deploy(job, step, req, dest, ctx)
        elif step.key == "deploy":
            if not ctx["installed"]:
                step.status, step.detail = "skip", "Requires installing the dependencies (uv.lock)"
                return
            report = deployer.deploy(dest, 8000, log=job.write)
            for line in deployer.format_deploy(report).splitlines():
                job.write(line)
            passed = sum(c.ok for c in report.checks)
            if report.ok:
                step.status, step.detail = "ok", f"Online at {report.url}: {passed}/{len(report.checks)} checks passed"
            else:
                step.status, step.detail = "warn", report.error or "Incomplete deployment"
            ctx["image"] = report.ok
            with job.lock:
                job.deployed = report.url if report.ok else None
        elif step.key == "git":
            self._git(job, step, req, dest, ctx)
        elif step.key == "push":
            self._push(job, step, req, dest, ctx)
        elif step.key == "publish" and self.platform:
            self._server_publish(job, step, req, dest, ctx)
        elif step.key == "publish":
            self._publish(job, step, req, dest, ctx)
        elif step.key == "install":
            if not shutil.which("uv"):
                step.status, step.detail = "skip", "uv is not installed"
            elif stream(job, ["uv", "sync"], dest, 900) == 0:
                ctx["installed"] = True
                step.status, step.detail = "ok", ".venv environment ready"
            else:
                step.status, step.detail = "fail", "uv sync failed: see the log"
        elif step.key == "gates" and not ctx["installed"]:
            step.status, step.detail = "skip", "Requires installing the dependencies"
        else:
            job.write("$ run_gates --level standard")
            report = run_gates(dest, "standard")
            for line in format_report(report).splitlines():
                job.write(line)
            ran = [r for r in report.results if not r.skipped]
            if not ran:
                reason = next((r.output.strip() for r in report.results if r.skipped and r.output.strip()), "")
                step.status = "skip"
                step.detail = (reason.splitlines()[0][:160] if reason else "") or "No check run"
            else:
                step.status = "ok" if report.ok else "warn"
                step.detail = f"{sum(r.ok for r in ran)}/{len(ran)} checks passed"

    def _forge(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        assert self.platform is not None
        repo = self.platform.create_repo(app_slug(dest), req["description"] or req["name"])
        job.write(f"Repository created: {repo}")
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        if self.platform.push(dest, app_slug(dest), f"Initial commit of {req['name']} ({STUDIO_NAME})", job.write, author):
            step.status, step.detail = "ok", f"Code pushed to {repo}"
            self._update_app(job, repo=repo, clone=f"{repo}.git")
        else:
            step.status, step.detail = "warn", "Push to Forgejo refused: see the log"

    def _azure(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        """Server mode: Azure DevOps repository (same commit as Forgejo) and, if requested, its YAML pipeline."""
        azure = req["settings"]["azure"]
        pat = azdo.read_pat(self.settings.file.parent) if self.settings else ""
        if not (self.platform and azure["enabled"] and pat):
            step.status, step.detail = "skip", "Azure DevOps connection disabled (Administration > Connections)"
            return
        client = azdo.AzureDevOps(azure["url"], azure["project"], pat)
        repo = client.create_repo(app_slug(dest))
        job.write(f"Azure DevOps repository created: {repo['web']}")
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        message = f"Initial commit of {req['name']} ({STUDIO_NAME})"
        if not forge.commit(dest, message, job.write, author, f"{self.platform.config.user}@utilsparc.local"):
            step.status, step.detail = "warn", "Initial commit impossible: see the log"
            return
        push = ["git", "push", "-q", repo["remote"], "HEAD:main"]
        if forge.run(push, job.write, cwd=dest, env=client.git_env(), timeout=300) != 0:
            step.status, step.detail = "warn", f"Repository created ({repo['web']}) but push refused: see the log"
            self._update_app(job, azure_repo=repo["web"])
            return
        fields = {"azure_repo": repo["web"]}
        step.status, step.detail = "ok", f"Code pushed to {repo['web']}"
        if azure["pipeline"] and (dest / azdo.PIPELINE_FILE).is_file():
            try:
                fields["azure_pipeline"] = client.create_pipeline(repo["id"], app_slug(dest))
                step.detail += "; pipeline created"
            except azdo.AzureError as exc:
                job.write(str(exc))
                step.status, step.detail = "warn", f"Code pushed to {repo['web']}, but pipeline not created: see the log"
        self._update_app(job, **fields)

    def _kube(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        """Server mode: the image published in JFrog is deployed to the cluster's namespace."""
        cluster = req["settings"]["kube"]
        home = self.settings.file.parent if self.settings else None
        token = kube.read_token(home) if home else ""
        if not (self.platform and cluster["enabled"] and token):
            step.status, step.detail = "skip", "Kubernetes connection disabled (Administration > Connections)"
            return
        with job.lock:
            image = str((job.app or {}).get("published") or "")
        if not image:
            step.status, step.detail = "skip", "Requires the image published in JFrog (“Publish the image” option)"
            return
        assert home is not None
        client = kube.Kubernetes(cluster["url"], cluster["namespace"], token, kube.read_ca(home))
        name = docker_name(app_slug(dest), req["docker_prefix"])
        url = client.deploy(name, image, kube_target(cluster), job.write)
        self._update_app(job, kube_url=url, kube_namespace=cluster["namespace"])
        job.write(f"Waiting for {cluster['namespace']}/{name} to start…")
        if client.wait_ready(name):
            step.status, step.detail = "ok", f"Online in Kubernetes: {url} ({cluster['namespace']}/{name})"
        else:
            step.status, step.detail = "warn", f"Objects applied ({cluster['namespace']}/{name}) but pod not ready after 3 min"

    def _server_deploy(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        assert self.platform is not None
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Requires installing the dependencies (uv.lock)"
            return
        name = req.get("container") or docker_name(app_slug(dest), req["docker_prefix"])
        image = self.platform.build_and_push(dest, name, conf.app_version(dest), job.write)
        if not image:
            step.status, step.detail = "warn", "Image build or publication refused: see the log"
            return
        before = str((job.app or {}).get("image") or "")
        if req.get("evolve") and before and before != image:
            self._backup_before_update(job, name, before, app_slug(dest))
        self._update_app(job, container=name, image=image)
        if not self.platform.deploy_app(dest, name, app_slug(dest), image, job.write):
            step.status, step.detail = "warn", f"Image published ({image}) but application not started: see the log"
            return
        # Test through Caddy, like a user: the Studio is not on the applications' network.
        proxy, host = self.platform.config.proxy_url, f"{app_slug(dest)}.{self.platform.config.apps_domain}"
        if not deployer.wait_healthy(proxy, 120, host):
            step.status, step.detail = "warn", f"Image published ({image}) but the application does not answer on /health"
            return
        checks = deployer.smoke(proxy, host)
        for c in checks:
            job.write(f"  {'OK  ' if c.ok else 'FAIL'} {c.name:<36} {c.status or '-':>4} {c.ms:>5} ms {c.detail}")
        url = self.platform.config.app_url(app_slug(dest))  # short address: <name>.<domain>, without the Docker prefix
        passed = sum(c.ok for c in checks)
        step.status = "ok" if passed == len(checks) else "warn"
        step.detail = f"Online at {url}: {passed}/{len(checks)} checks passed; image {image}"
        with job.lock:
            job.deployed = url

    def _backup_before_update(self, job: Job, name: str, image: str, slug: str) -> None:
        """The application is stopped for a moment and its data copied: the previous version can come back with them."""
        assert self.platform is not None
        old = versions.image_version(image)
        if not versions.SAFE_VERSION.match(old):
            return
        job.write(f"Copying the data of version {old} before the update")
        self.platform.stop_app(name)
        folder = versions.backup_folder(self.registry.file.parent, slug, old)
        if not versions.backup_data(name, image, folder, job.write):
            job.write("Data not copied: the update goes on, but this version cannot come back with its data")

    def _rollback_code(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, Any]) -> None:
        """Code and description back to the chosen version, recorded as a new commit (the history is never rewritten)."""
        target = req["rollback"]
        if stream(job, ["git", "read-tree", "-u", "--reset", target["commit"]], dest, 120) != 0:
            forge.restore(dest, job.write)
            step.status, step.detail = "fail", "Cannot restore the code of this version: see the log"
            return
        if target["top"] != target["version"]:
            versions.set_pyproject_version(dest, target["top"])  # the next update starts above every release
        app = self.registry.get(req["app"]["id"]) or req["app"]
        history = [{**e, "dropped": True} if e["version"] > target["built"] and not e.get("dropped") else e for e in app.get("brief_history") or []]
        if history:
            write_brief(dest, history)
            self._update_app(job, brief_history=history, brief=consolidate_brief(history), brief_built=min(target["built"], history[-1]["version"]))
        message = f"Back to version {target['version']} ({STUDIO_NAME})"
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        if self.platform and app.get("repo"):
            done = self.platform.push_all(dest, app_slug(dest), message, job.write, author)
        else:
            done = forge.commit_all(dest, message, job.write, author, "studio@utilsparc.local")
        if not done:
            step.status, step.detail = "warn", "Code restored but commit or push refused: see the log"
        else:
            step.status, step.detail = "ok", f"Code of version {target['version']} restored (new commit)"
        ctx["committed"] = True

    def _rollback_deploy(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        assert self.platform is not None
        target, name = req["rollback"], req["container"]
        slug, home = app_slug(dest), self.registry.file.parent
        image = self.platform.config.image(target["image_name"], target["version"])
        if target["restore_data"]:
            current = versions.image_version(str((self.registry.get(req["app"]["id"]) or {}).get("image") or ""))
            self.platform.stop_app(name)
            if versions.SAFE_VERSION.match(current) and current != target["version"]:  # what is lived since stays restorable
                versions.backup_data(name, str((self.registry.get(req["app"]["id"]) or {}).get("image")), versions.backup_folder(home, slug, current), job.write)
            if not versions.restore_data(name, image, versions.backup_folder(home, slug, target["version"]), job.write):
                step.status, step.detail = "fail", "Data not restored: the application keeps the version in service"
                self.platform.resume_app(name, str((self.registry.get(req["app"]["id"]) or {}).get("image")), slug, dest)
                return
        self._update_app(job, container=name, image=image)
        if not self.platform.deploy_app(dest, name, slug, image, job.write):
            step.status, step.detail = "warn", f"Version {target['version']} not started: see the log"
            return
        proxy, host = self.platform.config.proxy_url, f"{slug}.{self.platform.config.apps_domain}"
        if not deployer.wait_healthy(proxy, 120, host):
            step.status, step.detail = "warn", f"Version {target['version']} started but does not answer on /health"
            return
        with job.lock:
            job.deployed = self.platform.config.app_url(slug)
        step.status, step.detail = "ok", f"Version {target['version']} in service" + (" with its data" if target["restore_data"] else "")

    def _server_publish(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        """Server mode: the image (already built for Forgejo, otherwise built here) is also published to JFrog."""
        jfrog = req["settings"]["jfrog"]
        if not jfrog["enabled"]:
            step.status, step.detail = "skip", "JFrog connection disabled (Administration > Connections)"
            return
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Requires installing the dependencies (uv.lock)"
            return
        name = docker_name(app_slug(dest), req["docker_prefix"])
        with job.lock:
            source = str((job.app or {}).get("image") or "")
        if not source:
            source = f"{name}:dev"
            if stream(job, ["docker", "build", "-q", "-t", source, "."], dest, 1800) != 0:
                step.status, step.detail = "warn", "Cannot build the image: see the log"
                return
        pushed = []
        for tag in dict.fromkeys((conf.app_version(dest), "latest")):
            ref = conf.image_ref(jfrog, name, tag)
            if stream(job, ["docker", "tag", source, ref], dest, 60) != 0 or stream(job, ["docker", "push", ref], dest, 900) != 0:
                step.status, step.detail = "warn", f"Publication of {ref} refused (JFrog connection?): see the log"
                return
            pushed.append(ref)
        self._update_app(job, published=pushed[0])
        step.status, step.detail = "ok", "Image published to JFrog: " + ", ".join(pushed)

    def _develop(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        """Claude Code builds the described application; the Studio checks (uv sync, quality checks) and sends
        the errors back to the same session, up to the planned number of rounds and budget."""
        if not (req.get("brief") or req["documents"]):
            step.status, step.detail = "skip", "Nothing to build: describe the application (step 1) or attach a document"
            return
        state = developer.status(self.platform is not None)
        if not state["ready"]:
            step.status, step.detail = "skip", state["why"]
            if job.diag:
                job.diag.add(developer.classify(state["why"]) or "autre", "Studio", f"agent unavailable: {state['why']}")
            return
        settings = developer.Settings.from_env()
        if req.get("evolve"):
            bump_version(dest, job.write)  # new image tag: the previous version stays in the registry
            if req.get("documents"):
                for r in extract_doc.import_sources(dest, [Path(p) for p in req["documents"]]):
                    job.write(f"[{r.status}] {r.source} ({r.kind}, {r.words} words): {r.title}")
        spent, session, prompt, rounds = 0.0, None, req.get("prompt") or developer.build_prompt(req["name"]), 0
        verdict, error = "not checked", ""
        seen: set[str] = set()
        while rounds < settings.rounds:
            remaining = settings.budget - spent
            if remaining < 0.5:
                error = "agent limit reached"
                break
            rounds += 1
            job.write(f"— Round {rounds} of {settings.rounds} of the Developer agent")
            job.check()
            extra = {"diag": job.diag} if job.diag else {}
            result = developer.run(dest, prompt, job.write, settings, remaining, resume=session, track=job.track, **extra)
            job.check()
            spent += result.cost
            session = result.session_id or session
            for line in result.summary.splitlines()[:12]:
                if line.strip():
                    job.write(f"  {line.strip()}")
            if session is None:
                step.status, step.detail = "fail", f"Developer agent unavailable: {result.error}"
                return
            if not result.changed and rounds == 1:  # nothing written: do not present the template as the application
                ctx["unbuilt"] = True
                self._update_app(job, agent={"rounds": rounds, "cost": round(spent, 2), "ok": False})
                step.status, step.detail = "fail", f"Application not built: {result.error}"
                return
            failures = self._verify_build(job, dest, ctx)
            if failures is None:
                verdict, error = "checks green", "" if result.ok else result.error
                break
            verdict, error = "checks failing", result.error
            if result.error == "agent limit reached":
                break
            signature = developer.failure_signature(failures)
            if signature in seen:  # the same errors twice: the agent is going round in circles, stop spending
                error = "same errors after a fix"
                break
            seen.add(signature)
            prompt = developer.fix_prompt(failures)
        ctx["green"] = verdict == "checks green"
        built = {"brief_built": req["brief_history"][-1]["version"]} if verdict == "checks green" and req.get("brief_history") else {}
        self._update_app(job, agent={"rounds": rounds, "cost": round(spent, 2), "ok": verdict == "checks green"}, **built)
        step.status = "ok" if verdict == "checks green" and not error else "warn"
        step.detail = f"Application built in {rounds} round{'s' if rounds > 1 else ''}: {verdict}"
        if error:
            step.detail += f" ({error})"

    def _verify_build(self, job: Job, dest: Path, ctx: dict[str, bool]) -> str | None:
        """After the agent: dependencies up to date, then checks. None if everything is green (or uncheckable without uv)."""
        if not shutil.which("uv"):
            job.write("uv missing: checks not run")
            return None
        output: list[str] = []
        if stream(job, ["uv", "sync"], dest, 900, collect=output) != 0:
            ctx["installed"] = False
            return "uv sync fails (pyproject.toml dependencies):\n" + "".join(output[-80:])
        ctx["installed"] = True
        job.write("$ run_gates --level standard")
        report = run_gates(dest, "standard")
        for line in format_report(report).splitlines():
            job.write(line)
        if not report.ok:
            return "\n\n".join(f"## {r.name}: {r.cmd}\n{r.output.strip()[-3000:]}" for r in report.results if not r.ok and not r.skipped)
        job.write("$ livecheck: the application started for real")
        live = livecheck.live_check(dest, job.write)
        if live.ok:
            return None
        for problem in live.problems:
            job.write("  ✗ " + problem.splitlines()[0][:200])
        return livecheck.failure_text(live)

    def _commit_evolution(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, Any]) -> None:
        """Only green code is kept: committed (and pushed on the server), signed by the person who asked."""
        if not ctx.get("green"):
            step.status, step.detail = "skip", "Checks not green: changes set aside, the application in service has not changed"
            return
        version = req["brief_history"][-1]["version"] if req.get("brief_history") else 0
        message = f"Change requests integrated, description version {version} ({STUDIO_NAME})"
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        if self.platform and (req["app"].get("repo")):
            if not self.platform.push_all(dest, app_slug(dest), message, job.write, author):
                step.status, step.detail = "warn", "Commit or push to Forgejo refused: see the log"
                return
            step.status, step.detail = "ok", f"Code pushed to {req['app']['repo']}"
        elif forge.commit_all(dest, message, job.write, author, "studio@utilsparc.local"):
            step.status, step.detail = "ok", "Changes committed"
        else:
            step.status, step.detail = "warn", "Commit impossible: see the log"
            return
        ctx["committed"] = True

    def _restore(self, job: Job, dest: Path, ctx: dict[str, Any]) -> None:
        """Unfinished evolution: its changes are saved as a patch (Studio folder), then the code is put back."""
        if run_quiet(["git", "status", "--porcelain"], dest).strip() == "":
            return
        folder = self.registry.file.parent / "evolutions"
        folder.mkdir(parents=True, exist_ok=True)
        patch = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{app_slug(dest)}.patch"
        run_quiet(["git", "add", "-A"], dest)
        patch.write_text(run_quiet(["git", "diff", "--cached", "--binary"], dest), encoding="utf-8")
        if forge.restore(dest, job.write):
            job.write(f"Changes not kept: code back to its last commit; the agent's work is saved in {patch}")
        else:
            job.write(f"Cannot put the code back to its last commit: see the log (agent's work saved in {patch})")
        ctx["installed"] = False

    def _update_app(self, job: Job, **fields: Any) -> None:
        with job.lock:
            if job.app is None:
                return
            job.app = {**(self.registry.get(job.app["id"]) or job.app), **fields}
            app = job.app
        self.registry.add(app)

    def _git(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        git = req["settings"]["git"] if req["settings"]["git"]["enabled"] else {**conf.DEFAULTS["git"]}
        branch = git["default_branch"] or "main"
        if not shutil.which("git"):
            step.status, step.detail = "skip", "Git is not installed"
            return
        if stream(job, ["git", "init", "-q", "-b", branch], dest, 60) != 0:
            step.status, step.detail = "warn", "git init failed: see the log"
            return
        ctx["git"] = True
        done = [f"branche {branch}"]
        for key, value in (("user.name", git["user_name"]), ("user.email", git["user_email"])):
            if value and stream(job, ["git", "config", key, value], dest, 30) == 0:
                done.append(f"{key} configured")
        if git["remote_template"]:
            url = conf.remote_url(git["remote_template"], app_slug(dest))
            if stream(job, ["git", "remote", "add", "origin", url], dest, 30) == 0:
                done.append(f"origin: {url}")
        step.status, step.detail = "ok", "Repository initialised (" + ", ".join(done) + ")"

    def _push(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        if not ctx["git"]:
            step.status, step.detail = "skip", "Requires the Git repository"
            return
        branch = req["settings"]["git"]["default_branch"] or "main"
        message = f"Initial commit of {req['name']} ({STUDIO_NAME})"
        if stream(job, ["git", "add", "-A"], dest, 120) != 0 or stream(job, ["git", "commit", "-q", "-m", message], dest, 120) != 0:
            step.status, step.detail = "warn", "Commit impossible (Git identity?): see the log"
        elif stream(job, ["git", "push", "-u", "origin", branch], dest, 300) != 0:
            step.status, step.detail = "warn", "Push refused (remote repository missing or credentials): see the log"
        else:
            step.status, step.detail = "ok", f"Branch {branch} pushed to origin"

    def _publish(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        jfrog = req["settings"]["jfrog"]
        if not jfrog["enabled"]:
            step.status, step.detail = "skip", "JFrog is not configured (Administration)"
            return
        if not shutil.which("docker"):
            step.status, step.detail = "skip", "Docker is not installed"
            return
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Requires installing the dependencies (uv.lock)"
            return
        name = docker_name(app_slug(dest), req["docker_prefix"])
        if not ctx["image"] and deployer.compose(dest, ["build"], job.write) != 0:
            step.status, step.detail = "warn", "Cannot build the image: see the log"
            return
        version = conf.app_version(dest)
        pushed = []
        for tag in dict.fromkeys((version, "latest")):
            ref = conf.image_ref(jfrog, name, tag)
            if stream(job, ["docker", "tag", f"{name}:dev", ref], dest, 60) != 0 or stream(job, ["docker", "push", ref], dest, 900) != 0:
                step.status = "warn"
                step.detail = f"Publication of {ref} refused (JFrog connection?): see the log"
                return
            pushed.append(ref)
        step.status, step.detail = "ok", "Image published: " + ", ".join(pushed)

    def _register(self, job: Job, req: dict[str, Any], dest: Path) -> None:
        values = scaffold.variables(req["name"], req["description"], req["accent"], tech=req_tech(req))
        app = {
            "id": app_id_for(dest),
            "name": req["name"],
            "slug": values["project_slug"],
            "package": values["package_name"],
            "description": values["description"],
            "accent": req["accent"],
            "template": req["template"],
            "path": str(dest),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "job": job.id,
        }
        if req.get("brief_history"):
            app["brief"] = req["brief"]
            app["brief_history"] = req["brief_history"]
        if req.get("owner"):
            app["owner"], app["owner_name"] = req["owner"]["login"], req["owner"]["name"]
        self.registry.add(app)
        with job.lock:
            job.app = app


# --------------------------------------------------------------------------- running the apps


class Runner:
    """Starts the generated applications (uv run uvicorn) on a free port."""

    def __init__(self) -> None:
        self.procs: dict[str, tuple[subprocess.Popen[bytes], int]] = {}
        self.lock = threading.Lock()
        atexit.register(self.stop_all)

    def url(self, app_id: str) -> str | None:
        with self.lock:
            entry = self.procs.get(app_id)
            if entry and entry[0].poll() is None:
                return f"http://127.0.0.1:{entry[1]}/"
            self.procs.pop(app_id, None)
            return None

    def run(self, app: dict[str, Any]) -> str:
        if existing := self.url(app["id"]):
            return existing
        uv = shutil.which("uv")
        if not uv:
            raise RuntimeError("uv is not installed: cannot start the application.")
        root = Path(app["path"])
        if not (root / "pyproject.toml").exists():
            raise RuntimeError("The application folder cannot be found.")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (root / ".harness").mkdir(exist_ok=True)
        with (root / ".harness" / "studio-run.log").open("wb") as log:
            proc = subprocess.Popen(  # noqa: S603 - resolved executable, package validated at creation
                [uv, "run", "uvicorn", f"{app['package']}.main:app", "--port", str(port)],
                cwd=root,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=clean_env(),
                creationflags=NO_WINDOW,
            )
        with self.lock:
            self.procs[app["id"]] = (proc, port)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("The application stopped during start-up: see .harness/studio-run.log.")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:  # noqa: S310
                    if resp.status == 200:
                        return f"http://127.0.0.1:{port}/"
            except OSError:
                time.sleep(0.5)
        self.stop(app["id"])
        raise RuntimeError("The application did not answer in time: see .harness/studio-run.log.")

    def stop(self, app_id: str) -> None:
        with self.lock:
            entry = self.procs.pop(app_id, None)
        if entry and entry[0].poll() is None:
            if sys.platform == "win32":
                # terminate() only stops uv: uvicorn and its Python processes would stay alive (port and files held)
                kill_tree(entry[0])
                return
            entry[0].terminate()
            try:
                entry[0].wait(10)
            except subprocess.TimeoutExpired:
                entry[0].kill()

    def stop_all(self) -> None:
        for app_id in list(self.procs):
            self.stop(app_id)


# --------------------------------------------------------------------------- deleting an application


def _rmtree(path: Path) -> None:
    """Deletes a folder, including the read-only .git files (Windows)."""

    def retry(func: Callable[..., Any], target: str, _exc: BaseException) -> None:
        os.chmod(target, 0o700)
        func(target)

    shutil.rmtree(path, onexc=retry)


def app_folder(app: dict[str, Any]) -> Path | None:
    """The application folder if it exists and was indeed created by the Studio (.harness present)."""
    path = Path(str(app.get("path") or "")).expanduser()
    if not path.is_absolute() or not path.is_dir():
        return None
    path = path.resolve()
    studio = PLUGIN_ROOT.resolve()
    if path in (studio, *studio.parents) or len(path.parts) < 3 or not (path / HARNESS_DIR).is_dir():
        raise RuntimeError(f"Folder not deleted, for safety: {path} (not a Studio application folder).")
    return path


def docker_project(app: dict[str, Any], platform: forge.Forge | None) -> str | None:
    """The application's Docker project: its container on the server, its folder's Compose project on the workstation."""
    if platform:
        return str(app["container"]) if app.get("container") else None
    path = Path(str(app.get("path") or ""))
    return deployer.project_name(path) if path.is_absolute() and (path / HARNESS_DIR).is_dir() else None


def purge_plan(app: dict[str, Any], platform: forge.Forge | None, others: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    """What the deletion removes (status "todo"), what it leaves ("skip") and what remains to be removed by
    hand ("manual"). Containers shared with another application of the list (same name) are not touched."""
    items: list[dict[str, str]] = []
    folder = app_folder(app)
    project = docker_project(app, platform)
    if project:
        label = f"Docker containers, volumes, network and image ({project})"
        owner = next((o for o in others or [] if o["id"] != app["id"] and docker_project(o, platform) == project), None)
        if owner:
            items.append({"key": "docker", "status": "skip", "label": label, "detail": f"kept: also used by “{owner['name']}” ({owner.get('path', '')})"})
        else:
            items.append({"key": "docker", "status": "todo", "label": label})
    if folder is not None:
        items.append({"key": "folder", "status": "todo", "label": f"Code folder and its local git repository ({folder})"})
    if platform and app.get("repo"):
        items.append({"key": "repo", "status": "todo", "label": f"Studio git repository ({app['repo']})"})
    for key, label in (("azure_repo", "Azure DevOps repository"), ("published", "Image in JFrog"), ("kube_url", "Kubernetes deployment")):
        if app.get(key):
            items.append({"key": key, "status": "manual", "label": f"{label}: to delete in the tool ({app[key]})"})
    items.append({"key": "registry", "status": "todo", "label": "The application in the Studio's list"})
    return items


def purge_app(app: dict[str, Any], studio: Studio) -> list[dict[str, str]]:
    """Deletes the application and its traces, in order: processes, Docker, folder, Studio repository, list.
    A failing step does not stop the next ones, except the folder: without it, the application stays in the list."""
    platform, items = studio.platform, purge_plan(app, studio.platform, studio.registry.all())
    studio.runner.stop(app["id"])
    folder = app_folder(app)
    for item in items:
        if item["status"] != "todo":
            continue
        try:
            if item["key"] == "docker" and platform:
                ok = platform.remove_app(str(app["container"]), app.get("image"))
                shutil.rmtree(studio.registry.file.parent / "backups" / str(app.get("slug") or "-"), ignore_errors=True)
                if ok:  # its direct-access port can go to another application
                    studio.ports.release(str(app.get("slug") or app.get("container") or ""))
            elif item["key"] == "docker":
                assert folder is not None
                project = deployer.project_name(folder)
                ok = deployer.compose(folder, ["down", "-v", "--remove-orphans", "--rmi", "local"], lambda _l: None, timeout=300) == 0
                subprocess.run(["docker", "image", "rm", f"{project}:dev"], capture_output=True, timeout=120, check=False)  # noqa: S603, S607
            elif item["key"] == "folder":
                assert folder is not None
                _rmtree(folder)
                ok = not folder.exists()
            elif item["key"] == "repo":
                assert platform is not None
                ok = platform.delete_repo(str(app["slug"]))
            else:  # registry: only if the code is really gone
                if any(i["key"] == "folder" and i["status"] != "ok" for i in items):
                    item["status"], item["detail"] = "skip", "kept while the folder exists"
                    continue
                studio.registry.forget(app["id"])
                ok = True
            item["status"] = "ok" if ok else "fail"
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            item["status"], item["detail"] = "fail", str(exc)[:300]
    return items


# --------------------------------------------------------------------------- disk space and usage

SIZE_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4}
SIZE_TEXT = re.compile(r"^\s*([\d.]+)\s*([kKMGT]?B)\s*$")


def parse_size(text: str) -> int:
    """Size displayed by Docker ("237MB", "59.52kB", "0B") in bytes."""
    match = SIZE_TEXT.match(str(text or ""))
    if not match:
        return 0
    return int(float(match.group(1)) * SIZE_UNITS[match.group(2).upper()])


def folder_sizes(root: Path) -> dict[str, int]:
    """Size of an application folder: code, git history, Python environment (.venv), other dependencies."""
    sizes = {"code": 0, "git": 0, "venv": 0, "deps": 0}
    zone_of = {".git": "git", ".venv": "venv", "node_modules": "deps"}
    for current, dirs, files in os.walk(root):
        rel = Path(current).relative_to(root).parts
        zone = zone_of.get(rel[0], "deps" if rel and rel[0] in developer.UNTRACKED_DIRS else "code") if rel else "code"
        for name in files:
            try:
                sizes[zone] += (Path(current) / name).lstat().st_size
            except OSError:
                continue
        dirs[:] = [d for d in dirs if not (Path(current) / d).is_symlink()]
    return sizes


def docker_usage() -> dict[str, Any] | None:
    """Docker images, containers and volumes with their size (docker system df -v); None if Docker does not respond."""
    if not shutil.which("docker"):
        return None
    try:
        out = subprocess.run(  # noqa: S603, S607 - commande fixe
            ["docker", "system", "df", "-v", "--format", "{{json .}}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False, creationflags=NO_WINDOW,
        )  # fmt: skip
        data = json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _labels(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in str(text or "").split(",") if "=" in part)


def app_docker(app: dict[str, Any], project: str | None, usage: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """What belongs to the application in Docker: images, containers and volumes of its Compose project."""
    found: dict[str, list[dict[str, Any]]] = {"images": [], "containers": [], "volumes": []}
    if not project:
        return found
    for box in usage.get("Containers") or []:
        labels = _labels(box.get("Labels", ""))
        names = str(box.get("Names") or "")
        if labels.get("com.docker.compose.project") == project or names == project:
            found["containers"].append({"name": names, "state": str(box.get("State") or ""), "size": parse_size(str(box.get("Size", "")).split(" ")[0])})
    # its images: its project's (image: <project>:dev), the published one (server) and those of its containers
    wanted = {project, str(app.get("image") or "").rsplit(":", 1)[0]} - {""}
    used = {str(b.get("Image") or "") for b in usage.get("Containers") or [] if any(c["name"] == b.get("Names") for c in found["containers"])}
    for image in usage.get("Images") or []:
        repo, tag = str(image.get("Repository") or ""), str(image.get("Tag") or "")
        if repo in wanted or f"{repo}:{tag}" in used:
            found["images"].append(
                {"name": f"{repo}:{image.get('Tag', '')}", "size": parse_size(image.get("Size", "")), "own": parse_size(image.get("UniqueSize", ""))}
            )
    for volume in usage.get("Volumes") or []:
        labels = _labels(volume.get("Labels", ""))
        name = str(volume.get("Name") or "")
        if labels.get("com.docker.compose.project") == project or name.startswith(f"{project}_"):
            found["volumes"].append({"name": name, "size": parse_size(volume.get("Size", ""))})
    return found


def storage_report(studio: Studio, user: auth.User | None = None) -> dict[str, Any]:
    """For each application: access to the code, size of each item (code, git, .venv, images, volumes),
    number of uses. "freeable": the space that deleting the application frees."""
    usage = docker_usage()
    apps: list[dict[str, Any]] = []
    for app in studio.registry.all():
        if studio.auth and not can_manage(app, user):  # server: one's own applications (all for an administrator)
            continue
        path = Path(str(app.get("path") or ""))
        exists = path.is_absolute() and path.is_dir()
        sizes = folder_sizes(path) if exists else {"code": 0, "git": 0, "venv": 0, "deps": 0}
        try:
            project = docker_project(app, studio.platform)
        except ValueError:
            project = None
        docker = app_docker(app, project, usage) if usage else {"images": [], "containers": [], "volumes": []}
        own_images = sum(i["own"] or i["size"] for i in docker["images"])
        volumes = sum(v["size"] for v in docker["volumes"])
        folder_total = sum(sizes.values())
        uses = app.get("uses") or {}
        apps.append(
            {
                "id": app["id"],
                "name": app["name"],
                "path": str(path) if exists else "",
                "repo": str(app.get("repo") or ""),
                "folder": sizes,
                "docker": docker,
                "project": project or "",
                "runs": int(uses.get("run", 0)),
                "opens": int(uses.get("open", 0)),
                "last_used": uses.get("last") or "",
                "created": app.get("created", ""),
                "running": bool(studio.runner.url(app["id"])) or any(c["state"] == "running" for c in docker["containers"]),
                "total": folder_total + own_images + volumes,
                "freeable": folder_total + own_images + volumes,
            }
        )
    apps.sort(key=lambda a: -a["total"])
    return {
        "docker": usage is not None,
        "apps": apps,
        "total": sum(a["total"] for a in apps),
        "measured": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def forge_inventory(studio: Studio) -> dict[str, Any]:
    """Every Git repository and every registry image (server mode), linked to the Studio's applications: the
    application of each repository and image, the version it runs, the versions present on the server."""
    assert studio.platform is not None
    data = studio.platform.inventory()
    local = studio.platform.local_images()
    apps = studio.registry.all()
    by_repo = {str(a.get("repo") or "").rstrip("/").lower(): a for a in apps if a.get("repo")}
    for repo in data["repos"]:
        app = by_repo.get(repo["url"].rstrip("/").lower())
        repo["app"] = {"id": app["id"], "name": app["name"]} if app else None
    for image in data["images"]:
        app = next((a for a in apps if str(a.get("image") or "").startswith(image["ref"] + ":")), None)
        image["app"] = {"id": app["id"], "name": app["name"]} if app else None
        for version in image["versions"]:
            present = local.get(version["pull"])
            version["local_size"] = present["size"] if present else ""
            version["containers"] = present["containers"] if present else []
            version["current"] = bool(app and app.get("image") == version["pull"])
    data["measured"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return data


def open_path(path: Path, target: str) -> None:
    if not path.is_dir():
        raise RuntimeError("The application folder cannot be found.")
    if target == "code":
        code = shutil.which("code")
        if not code:
            raise RuntimeError("VS Code (“code” command) is not installed.")
        if not SAFE_PATH.match(str(path)):
            raise RuntimeError("Path not supported for VS Code: open the folder manually.")
        subprocess.Popen([code, str(path)], creationflags=NO_WINDOW)  # noqa: S603
    elif sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])  # noqa: S603


# --------------------------------------------------------------------------- validation


class BadRequest(Exception):
    def __init__(self, message: str, status: HTTPStatus = HTTPStatus.UNPROCESSABLE_ENTITY) -> None:
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- description (Markdown)

MD_PREFIX = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|>\s*|\d+[.)]\s+)")
MD_INLINE = re.compile(r"[*_`]+")


def clean_brief(text: Any) -> str:
    """Application description: free Markdown text, normalised line endings."""
    if not isinstance(text, str):
        raise BadRequest("Invalid description.")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_BRIEF:
        raise BadRequest(f"The description is {MAX_BRIEF:,} characters at most.")
    return text


def tagline_from(brief: str) -> str:
    """Tagline derived from the description: its first useful line, without Markdown, 240 characters at most."""
    for line in brief.splitlines():
        text = " ".join(MD_INLINE.sub("", MD_PREFIX.sub("", line)).split())
        if text:
            return text if len(text) <= 240 else text[:239].rsplit(" ", 1)[0] + "…"
    return ""


# A description = a base text (the original version, or a full revision) + the requests made since,
# in order. Old versions, without a kind, were full texts: they are revisions.
BRIEF_KINDS = {
    "origine": "Original version",
    "ajout": "Addition",
    "suppression": "Removal",
    "correction": "Correction",
    "amelioration": "Improvement",
    "revision": "Full revision",
}
BRIEF_BASES = {"origine", "revision"}
BRIEF_TEMPLATES_DIR = STATIC_DIR.parent / "brief_templates"


def brief_kind(entry: dict[str, Any]) -> str:
    kind = entry.get("kind")
    return kind if kind in BRIEF_KINDS else ("origine" if entry.get("version") == 1 else "revision")


def pending_requests(app: dict[str, Any]) -> list[dict[str, Any]]:
    """Description entries not yet built by the Developer agent (all of them for an application never built)."""
    built = app.get("brief_built") or 0
    return [e for e in app.get("brief_history") or [] if e.get("version", 0) > built and not e.get("dropped")]


VERSION_LINE = re.compile(r'^(version\s*=\s*")(\d+)\.(\d+)\.(\d+)(")', re.MULTILINE)


def bump_version(dest: Path, log: Callable[[str], None]) -> str | None:
    """Patch version + 1 in pyproject.toml ([project] section): each evolution gets its own image tag."""
    path = dest / "pyproject.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    project = text.find("[project]")
    match = VERSION_LINE.search(text, project) if project >= 0 else None
    if not match:
        return None
    major, minor, patch = (int(match.group(i)) for i in (2, 3, 4))
    version = f"{major}.{minor}.{patch + 1}"
    path.write_text(text[: match.start()] + f"{match.group(1)}{version}{match.group(5)}" + text[match.end() :], encoding="utf-8", newline="\n")
    log(f"Version {major}.{minor}.{patch} → {version} (pyproject.toml)")
    return version


def run_quiet(cmd: list[str], cwd: Path) -> str:
    """Short git command, output returned (empty on error)."""
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        result = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
            [exe, *cmd[1:]], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, check=False, env=clean_env(), creationflags=NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def brief_entry(text: str, author: str, version: int, kind: str = "origine") -> dict[str, Any]:
    return {"version": version, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "author": author, "kind": kind, "text": text}


def brief_parts(history: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Current base text and the requests made since (in order)."""
    base_at = max((i for i, e in enumerate(history) if brief_kind(e) in BRIEF_BASES), default=None)
    if base_at is None:
        return None, list(history)
    return history[base_at], history[base_at + 1 :]


def consolidate_brief(history: list[dict[str, Any]]) -> str:
    """Adapted description: the base, then each change request, numbered and typed."""
    base, changes = brief_parts(history)
    changes = [e for e in changes if not e.get("dropped")]  # requests undone by a return to an earlier version
    parts = [base["text"]] if base else []
    if changes:
        parts.append("## Change requests\n\nIn order; in case of contradiction, the most recent one prevails.")
        for entry in changes:
            who = f", {entry['author']}" if entry.get("author") else ""
            label = BRIEF_KINDS[brief_kind(entry)]
            parts.append(f"### Request {entry['version']} · {label} ({entry['at'][:10]}{who})\n\n{entry['text']}")
    return "\n\n".join(parts)


def app_sources(dest: Path) -> list[Path]:
    """Markdown extractions of the documents imported into the application (.harness/specs/sources/*.md, without the index)."""
    folder = dest / extract_doc.SOURCES_DIR
    return sorted(p for p in folder.glob("*.md") if p.name != "INDEX.md") if folder.is_dir() else []


def brief_templates() -> list[dict[str, str]]:
    """Description templates offered at creation (studio/brief_templates/*.md, title on the first line)."""
    out = []
    for path in sorted(BRIEF_TEMPLATES_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
        title, _, body = text.partition("\n")
        out.append({"id": path.stem, "title": title.lstrip("# ").strip(), "text": body.strip()})
    return sorted(out, key=lambda t: t["id"] == "blank")


def write_brief(dest: Path, history: list[dict[str, Any]]) -> list[Path]:
    """Writes the adapted description and its history to the application's repository (read by the agents)."""
    current = history[-1]
    base, changes = brief_parts(history)
    files = [dest / BRIEF_FILE, dest / BRIEF_HISTORY_FILE]
    files[0].parent.mkdir(parents=True, exist_ok=True)
    origin = f"version {base['version']} of {base['at'][:10]}" if base else "none"
    head = (
        f"<!-- Application description ({STUDIO_NAME}), up to date with version {current['version']} of "
        f"{current['at'][:10]}. Base text: {origin}; {len(changes)} change request(s) since. "
        f"Details and previous versions: {BRIEF_HISTORY_FILE.name}. -->\n\n"
    )
    files[0].write_text(head + consolidate_brief(history) + "\n", encoding="utf-8", newline="\n")
    parts = [
        "# Description history\n",
        "From the most recent to the oldest. The original version and the full revisions are complete texts;"
        " the other entries are requests (addition, removal, correction, improvement) added to them.\n",
    ]
    for entry in reversed(history):
        who = f" by {entry['author']}" if entry.get("author") else ""
        label = BRIEF_KINDS[brief_kind(entry)]
        undone = " · undone (back to an earlier version)" if entry.get("dropped") else ""
        parts.append(f"\n## Version {entry['version']} · {label}{undone} · {entry['at'].replace('T', ' at ')}{who}\n\n{entry['text']}\n")
    files[1].write_text("".join(parts), encoding="utf-8", newline="\n")
    return files


def validate_create(
    body: Any,
    uploads: dict[str, dict[str, Any]] | None = None,
    default_prefix: str | None = None,
    trigram: str = "",
    reserved: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise BadRequest("Invalid request.")
    documents = body.get("documents") or []
    if not isinstance(documents, list) or any(not isinstance(d, str) or d not in (uploads or {}) for d in documents):
        raise BadRequest("Unknown document: upload it again.")
    name, parent, folder = body.get("name"), body.get("parent") or "", body.get("folder") or ""
    tech_name = body.get("tech") or ""
    if not isinstance(tech_name, str) or len(tech_name) > 60:
        raise BadRequest("Invalid technical name.")
    template = body.get("template", "python-api")
    description = body.get("description") or ""
    accent = body.get("accent", "petrole")
    options = body.get("options") or {}
    prefix = body.get("docker_prefix", default_docker_prefix() if default_prefix is None else default_prefix)
    if not isinstance(name, str) or not isinstance(parent, str) or not isinstance(folder, str) or not (parent or folder):
        raise BadRequest("The application name and folder are required.")
    if template not in scaffold.available_templates():
        raise BadRequest("Unknown template.")
    if accent not in scaffold.ACCENTS:
        raise BadRequest("Unknown banner colour.")
    if not isinstance(description, str) or len(description) > 240:
        raise BadRequest("The tagline is 240 characters at most.")
    brief = clean_brief(body.get("brief") or "")
    if not description.strip() and brief:
        description = tagline_from(brief)
    if not isinstance(options, dict) or not all(isinstance(v, bool) for v in options.values()):
        raise BadRequest("Invalid options.")
    try:
        prefix = normalize_docker_prefix(prefix if isinstance(prefix, str) else "\0")
    except ValueError as exc:
        raise BadRequest("Invalid Docker prefix: lowercase letters, digits and hyphens, 20 characters at most.") from exc
    check = check_target(name, parent, folder, trigram, reserved, tech_name)
    if not check["ok"]:
        raise BadRequest(check["message"], HTTPStatus.CONFLICT)
    dest = Path(check["dest"])
    return {
        "name": name.strip(),
        "parent": str(dest.parent),
        "dest": str(dest),
        "tech": check["tech"],
        "template": template,
        "description": description.strip(),
        "brief": brief,
        "accent": accent,
        "docker_prefix": prefix,
        "options": {key: bool(options.get(key, default)) for key, default in OPTION_DEFAULTS},
        "documents": [str((uploads or {})[d]["path"]) for d in dict.fromkeys(documents)],
    }


def suggest_from_document(result: extract_doc.Extraction) -> dict[str, str]:
    """Suggests an application name and a tagline from a requirements document."""
    name = TITLE_PREFIX.sub("", result.title).strip(" .:–—-")
    name = name[:1].upper() + name[1:] if name else ""
    paragraphs = [" ".join(b.split()) for b in re.split(r"\n\s*\n", result.text)]
    candidates = [p for p in paragraphs if len(p) >= 60 and not p.startswith(("#", "|", "-", "*", "<!--"))]
    purpose = re.compile(r"\b(doit permettre|permet(tre)?|vise|objectif|a pour but|aims? to|allows?|enables?|purpose|goal|objective)\b", re.I)
    chosen = next((p for p in candidates if purpose.search(p)), candidates[0] if candidates else "")
    summary = ""
    for sentence in re.split(r"(?<=[.!?])\s+", chosen):
        if len(summary) + len(sentence) + 1 > 240:
            break
        summary = f"{summary} {sentence}".strip()
    if chosen and not summary:
        summary = chosen[:237].rsplit(" ", 1)[0] + "…"
    return {"name": name[:80] if len(name) >= 3 else "", "description": summary}


# --------------------------------------------------------------------------- HTTP


class Studio:
    def __init__(self, default_parent: Path, home: Path | None = None, *, parent_fixed: bool = True) -> None:
        self.token = secrets.token_urlsafe(32)
        self._default_parent = default_parent
        self.parent_fixed = parent_fixed  # explicit --parent: takes priority over the administrator setting
        self.settings = conf.Settings(home or harness_home())
        self.registry = Registry(home or harness_home())
        self.base_config = forge.ServerConfig.from_env()  # the deployment's environment
        self.server_config = self.base_config  # with the addresses of Settings > Publication (apply_publication)
        self.platform = forge.Forge(self.base_config) if self.base_config else None
        self.ports = publish.PortBook(home or harness_home())
        ai_usage.configure(home or harness_home())
        self._caddy_sites: str | None = None
        self.auth = auth.Auth(self.platform, self.platform.config.oauth_file) if self.platform else None
        self.creator = Creator(self.registry, self.settings, self.platform)
        self.creator.purge = lambda app: purge_app(app, self)
        self.runner = Runner()
        self.upload_dir = (home or harness_home()) / "uploads" / secrets.token_hex(8)
        self.export_dir = (home or harness_home()) / "exports"  # exports/<application id>/<name>-<date>[.zip]
        self.uploads: dict[str, dict[str, Any]] = {}
        self.upload_lock = threading.Lock()
        self.brief_lock = threading.Lock()  # one description version at a time (consistent history)
        self.assist_slots = threading.BoundedSemaphore(2)  # Writer agent: at most two proposals in parallel
        self.claude_login = claude_account.Login()  # workstation: the person's Claude Code sign-in
        self.claude_installer = claude_account.Installer()
        if self.platform:
            self.apply_publication()

    # -- server mode: addresses, HTTPS, direct access by port (Settings > Publication)
    def apply_publication(self) -> list[dict[str, Any]]:
        """Applies the saved addresses to the platform, then rewrites Caddy's sites and reloads it if they changed."""
        if not (self.platform and self.base_config):
            return []
        values = self.settings.load()
        pub, org = values["publication"], values["organization"]
        config = publish.effective(self.base_config, pub)
        if org["forgejo_org"]:
            config = replace(config, org=org["forgejo_org"])
        self.server_config = self.platform.config = config
        if pub["direct_ports"]:
            low, high = conf.port_range(pub["port_range"])
            bind = pub["bind"]
            self.platform.direct = lambda alias: (bind, self.ports.assign(alias, low, high))
        else:
            self.platform.direct = lambda _alias: None
        text = publish.caddy_sites(config, pub)
        if text == self._caddy_sites:
            return []
        self._caddy_sites = text
        if publish.write_sites(text) is None:
            return []
        ok, message = publish.reload_caddy()
        return [{"ok": ok, "message": message}]

    def reserved(self) -> set[str]:
        return publish.reserved_labels(self.server_config) if self.server_config else set()

    def direct_url(self, app: dict[str, Any]) -> str | None:
        """Direct address (server's port) of an application, when this access is enabled."""
        pub = self.settings.load()["publication"]
        alias = str(app.get("slug") or app.get("container") or "")
        port = self.ports.get(alias) if pub["direct_ports"] and alias else None
        if not (port and self.server_config):
            return None
        host = pub["bind"] if pub["bind"] != "0.0.0.0" else self.server_config.studio_hosts[0]
        return f"http://{host}:{port}/"

    @property
    def default_parent(self) -> Path:
        configured = self.settings.load()["general"]["default_parent"]
        if not self.parent_fixed and configured and Path(configured).expanduser().is_dir():
            return safe_parent(Path(configured).expanduser())
        return safe_parent(self._default_parent)

    def apps(self, user: auth.User | None = None) -> list[dict[str, Any]]:
        if self.platform:
            listed = self.registry.all()
            with ThreadPoolExecutor(max_workers=max(1, min(16, len(listed)))) as pool:  # one `docker inspect` each
                apps = [{**summary, "can_manage": can_manage(app, user)} for app, summary in zip(listed, pool.map(self._server_app, listed), strict=True)]
        else:
            listed = self.registry.all()
            # each deployment is probed at the same time: one closed port can cost a second on Windows
            with ThreadPoolExecutor(max_workers=max(1, min(16, len(listed)))) as pool:
                deployed = list(pool.map(deployed_url, listed))
            apps = [
                {**app, "exists": Path(app["path"]).is_dir(), "url": self.runner.url(app["id"]), "deployed": url}
                for app, url in zip(listed, deployed, strict=True)
            ]
        for app in apps:  # the full history is read with GET /api/apps/<id>/brief
            app["brief_pending"] = len(pending_requests(app)) if app.get("agent") else 0  # built by the agent: requests to integrate
            app["brief_versions"] = len(app.pop("brief_history", None) or [])
        return apps

    def assist_brief(self, body: dict[str, Any], user: auth.User | None = None) -> dict[str, Any]:
        """Writer agent (description-besoin skill): proposes a text; nothing is saved without the author.
        Possible context: uploaded documents (specifications, requirements…) and the application's sources."""
        task, text, context = body.get("task"), body.get("text", ""), body.get("context", "")
        if task not in developer.ASSIST_TASKS:
            raise BadRequest("Unknown task for the Writer agent.")
        text = clean_brief(text)
        context = context[: 3 * MAX_BRIEF] if isinstance(context, str) else ""  # adapted description: up to 3 × 12,000
        documents, skipped = self.reference_documents(body, user)
        if not text and not documents:
            raise BadRequest("Write a few lines or attach a document: the Writer agent starts from there.")
        state = developer.status(self.platform is not None)
        if not state["ready"]:
            raise BadRequest(f"Writer agent unavailable: {state['why']}", HTTPStatus.SERVICE_UNAVAILABLE)
        if not self.assist_slots.acquire(blocking=False):
            raise BadRequest("The Writer agent is already busy: try again in a moment.", HTTPStatus.TOO_MANY_REQUESTS)
        try:
            result = developer.assist(task, text, context, documents)
        finally:
            self.assist_slots.release()
        if task == "demande" and result["kind"] not in BRIEF_KINDS.keys() - {"origine", "revision"}:
            result["kind"] = ""
        if task == "rediger":
            result["kind"] = "revision"
        result["text"] = result["text"][:MAX_BRIEF]
        return {**result, "documents": [name for name, _ in documents], "skipped": skipped}

    def reference_documents(self, body: dict[str, Any], user: auth.User | None) -> tuple[list[tuple[str, str]], list[str]]:
        """Texts of the reference documents: the session's uploads (ids) and, if requested, the application's sources."""
        ids, app_id = body.get("documents") or [], body.get("app")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise BadRequest("Invalid documents.")
        files: list[Path] = []
        for upload_id in dict.fromkeys(ids):
            info = self.uploads.get(upload_id)
            if info is None:
                raise BadRequest("Unknown document: upload it again.")
            files.append(Path(info["path"]))
        documents: list[tuple[str, str]] = []
        skipped: list[str] = []
        for path in files:
            text = extract_doc.extract(path).text
            if text.strip():
                documents.append((path.name, text))
            else:  # image, scanned PDF: nothing to read without the original
                skipped.append(path.name)
        if app_id:
            app = self.registry.get(str(app_id))
            if app is None:
                raise BadRequest("Unknown application.", HTTPStatus.NOT_FOUND)
            if self.platform and not can_manage(app, user):
                raise BadRequest("Only its author and the administrators use this application's documents.", HTTPStatus.FORBIDDEN)
            for path in app_sources(Path(app["path"])):
                documents.append((path.name.removesuffix(".md"), path.read_text(encoding="utf-8", errors="replace")))
        return documents, skipped

    # -- versions: ask for a change, go back, purge
    def versions_of(self, app: dict[str, Any]) -> dict[str, Any]:
        server = self.platform is not None
        return {
            "versions": versions.version_list(app, self.registry.file.parent, server),
            "server": server,
            "agent": bool(app.get("agent")),
            "pending": len(pending_requests(app)) if app.get("agent") else 0,
            "kinds": {k: v for k, v in BRIEF_KINDS.items() if k not in BRIEF_BASES},
        }

    def change(
        self,
        app: dict[str, Any],
        text: str,
        kind: str,
        user: auth.User | None,
        documents: list[str] | None = None,
        tag: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Validation of a new version: the request (and its documents) is recorded in the description, the version in
        service is tagged if asked, then the request is integrated at once (agent, checks, new version)."""
        if not text:
            raise BadRequest("Describe the change you want.")
        if kind not in BRIEF_KINDS or kind == "origine":
            raise BadRequest("Unknown request type.")
        if not app.get("agent"):
            raise RuntimeError("This application was not built by the Developer agent: there is nothing to evolve.")
        if self.creator.running_for(app["id"]):
            raise RuntimeError("A task is already running on this application: wait until it ends.")
        attached: list[tuple[str, str]] = []
        for upload_id in dict.fromkeys(documents or []):
            info = self.uploads.get(upload_id)
            if info is None:
                raise BadRequest("Unknown document: upload it again.")
            attached.append((str(info["path"]), str(info.get("source") or Path(str(info["path"])).name)))
        if tag:
            live = next((v for v in versions.version_list(app, self.registry.file.parent, self.platform is not None) if v["live"]), None)
            if live is None:
                raise RuntimeError("There is no version in service to tag.")
            if live["tag"] != tag:
                self.tag_version(app, live["version"], tag)
        self.update_brief(app, text, user, kind, confirmed)
        return self.creator.evolve(self.registry.get(app["id"]) or app, user, attached).snapshot()

    def tag_version(self, app: dict[str, Any], version: str, tag: str) -> dict[str, Any]:
        """Puts a name on a version (Git tag, published to the repository on the server). An empty name removes it.
        A tagged version is protected from the purge."""
        app = self.registry.get(app["id"]) or app
        home = self.registry.file.parent
        listed = {v["version"]: v for v in versions.version_list(app, home, self.platform is not None)}
        info = listed.get(version)
        if info is None or not info["commit"]:
            raise BadRequest("Unknown version, or never committed: it cannot be tagged.")
        dest, slug = Path(app["path"]), str(app.get("slug") or "")
        meta = dict((self.registry.get(app["id"]) or app).get("version_meta") or {})
        old = str(info["tag"])
        if tag:
            if not versions.valid_tag(tag):
                raise BadRequest("Invalid tag: letters, digits, “.”, “_” and “-” only (40 characters at most, not a version number).")
            other = next((v["version"] for v in listed.values() if v["tag"] == tag and v["version"] != version), None)
            if other:
                raise BadRequest(f"The tag “{tag}” is already used by version {other}.")
        if old and old != tag:
            versions.git_tag(dest, old, "", delete=True)
            if self.platform and app.get("repo"):
                self.platform.push_tag(dest, slug, old, delete=True)
        if tag and tag != old:
            release = next(r for r in versions.git_releases(dest) if r["version"] == version)
            if not versions.git_tag(dest, tag, release["commit"]):
                raise RuntimeError(f"The tag “{tag}” already exists in the repository.")
            if self.platform and app.get("repo") and not self.platform.push_tag(dest, slug, tag):
                raise RuntimeError("Tag created but the repository refused it: see the Studio log.")
        meta[version] = {**(meta.get(version) or {}), "tag": tag}
        self.registry.add({**(self.registry.get(app["id"]) or app), "version_meta": meta})
        return {"version": version, "tag": tag}

    def rollback(self, app: dict[str, Any], version: str, restore_data: bool, user: auth.User | None) -> dict[str, Any]:
        if self.creator.running_for(app["id"]):
            raise RuntimeError("A task is already running on this application: wait until it ends.")
        if not versions.SAFE_VERSION.match(version):
            raise BadRequest("Unknown version.")
        return self.creator.rollback(app, version, restore_data, user, self.registry.file.parent).snapshot()

    def purge_versions(self, app: dict[str, Any], wanted: list[str], data_only: bool = False, force: bool = False) -> dict[str, Any]:
        """Removes the image and the data copy of old versions (or only the data copy). The line stays in the history."""
        if not self.platform:
            raise RuntimeError("Purging versions is available in server mode.")
        app = self.registry.get(app["id"]) or app
        home = self.registry.file.parent
        listed = {v["version"]: v for v in versions.version_list(app, home, True)}
        slug = str(app.get("slug") or "")
        parts = str(app.get("image") or "").rsplit(":", 1)[0].split("/")
        owner, image_name = (parts[-2], parts[-1]) if len(parts) >= 2 else ("", "")
        meta = dict((self.registry.get(app["id"]) or app).get("version_meta") or {})
        done: list[str] = []
        skipped: list[dict[str, str]] = []
        for version in dict.fromkeys(wanted):
            info = listed.get(version)
            if info is None:
                skipped.append({"version": version, "why": "unknown"})
            elif info["live"]:
                skipped.append({"version": version, "why": "in service"})
            elif info["purged"] and not data_only:
                skipped.append({"version": version, "why": "already purged"})
            elif info["tag"] and not force:
                skipped.append({"version": version, "why": f"tagged “{info['tag']}”"})
            else:
                if not data_only:
                    try:
                        self.platform.delete_image_version(owner, image_name, version)
                    except (RuntimeError, ValueError) as exc:
                        skipped.append({"version": version, "why": str(exc)[:200]})
                        continue
                    subprocess.run(["docker", "image", "rm", self.platform.config.image(image_name, version)], capture_output=True, timeout=120, check=False)  # noqa: S603, S607
                    meta[version] = {**(meta.get(version) or {}), "purged": True, "purged_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
                versions.remove_backup(home, slug, version)
                done.append(version)
        current = self.registry.get(app["id"]) or app
        self.registry.add({**current, "version_meta": meta})
        return {"purged": done, "skipped": skipped}

    def update_brief(
        self, app: dict[str, Any], text: str, user: auth.User | None, kind: str = "revision", confirmed: bool = False
    ) -> dict[str, Any]:
        """New description entry (typed change request, or full revision): added to the
        history, the adapted description is rewritten in the application folder and, on the server,
        pushed to its Forgejo repository (the Git history also keeps each version).
        A full revision replaces the requests made since the base text: saved only once confirmed."""
        with self.brief_lock:
            return self._update_brief(self.registry.get(app["id"]) or app, text, user, kind, confirmed)

    def _update_brief(self, app: dict[str, Any], text: str, user: auth.User | None, kind: str, confirmed: bool = False) -> dict[str, Any]:
        if kind not in BRIEF_KINDS or kind == "origine":
            raise BadRequest("Unknown request type.")
        history = list(app.get("brief_history") or [])
        if not history:
            kind = "origine"  # first description of an application created without one
        last = history[-1] if history else None
        same = (text == app.get("brief", "")) if kind == "revision" else bool(last and last["text"] == text)
        if last and same:
            return {"changed": False, "version": last["version"], "pushed": False}
        if not text:
            raise BadRequest("The description is empty.")
        replaced = [e for e in brief_parts(history)[1] if brief_kind(e) not in BRIEF_BASES] if kind == "revision" else []
        if replaced and not confirmed:
            versions = ", ".join(str(e["version"]) for e in replaced)
            raise BadRequest(
                f"This full revision replaces the requests made since the base text (versions {versions}): confirm to save it.",
                HTTPStatus.CONFLICT,
            )
        author = user.name if user else ""
        entry = brief_entry(text, author, (last["version"] if last else 0) + 1, kind)
        history = [*history, entry]
        consolidated = consolidate_brief(history)
        if len(consolidated) > 3 * MAX_BRIEF:
            raise BadRequest("The adapted description is becoming too long: make a full revision that includes the requests.")
        base, _ = brief_parts(history)
        while len(history) > MAX_BRIEF_VERSIONS and history[0] is not base:  # the current base text stays
            history.pop(0)
        app = {**app, "brief": consolidated, "brief_history": history}
        if not app.get("description"):
            app["description"] = tagline_from(consolidated)
        self.registry.add(app)
        dest = Path(app["path"])
        pushed = False
        if dest.is_dir():
            write_brief(dest, history)
            if self.platform and app.get("repo"):
                message = f"Application description, version {entry['version']} ({STUDIO_NAME})"
                identity = (user.name, user.email) if user else None
                pushed = self.platform.push_update(dest, app["slug"], [BRIEF_FILE, BRIEF_HISTORY_FILE], message, identity)
        return {"changed": True, "version": entry["version"], "pushed": pushed}

    def _server_app(self, app: dict[str, Any]) -> dict[str, Any]:
        assert self.platform is not None
        name = app.get("container")
        running = bool(name) and self.platform.container_state(str(name)) == "running"
        url = self.platform.config.app_url(str(app.get("slug") or name)) if running else None
        direct = self.direct_url(app) if running else None
        return {**app, "exists": Path(app["path"]).is_dir(), "url": url, "deployed": url, "direct": direct}

    def add_upload(self, filename: str, data: bytes) -> dict[str, Any]:
        with self.upload_lock:
            if len(self.uploads) >= MAX_UPLOADS:
                raise BadRequest(f"{MAX_UPLOADS} documents at most per session.")
            upload_id = secrets.token_hex(8)
            folder = self.upload_dir / upload_id
            folder.mkdir(parents=True)
            path = folder / extract_doc.safe_name(filename)
            path.write_bytes(data)
        result = extract_doc.extract(path)
        info = {
            "id": upload_id,
            "path": str(path),
            **result.summary(),
            "size": len(data),
            "suggest": suggest_from_document(result),
        }
        with self.upload_lock:
            self.uploads[upload_id] = info
        return {k: v for k, v in info.items() if k != "path"}

    def remove_upload(self, upload_id: str) -> None:
        with self.upload_lock:
            info = self.uploads.pop(upload_id, None)
        if info:
            shutil.rmtree(Path(info["path"]).parent, ignore_errors=True)


def kube_target(cluster: dict[str, Any]) -> kube.Target:
    return kube.Target(
        namespace=cluster["namespace"],
        domain=cluster["domain"],
        ingress_class=cluster["ingress_class"],
        image_auth=cluster["image_auth"],
        tls_certificate=cluster["tls_certificate"],
    )


def export_folder(studio: Studio, app: dict[str, Any], folder: str) -> Path:
    """Export folder designated by the browser: only under this application's exports folder."""
    base = (studio.export_dir / app["id"]).resolve()
    path = Path(folder).resolve() if folder else base
    if not path.is_relative_to(base) or not path.is_dir():
        raise BadRequest("Unknown export folder.")
    return path


def can_manage(app: dict[str, Any], user: auth.User | None) -> bool:
    """Server mode: only the person who created the application and the administrators manage it.
    Applications without a known creator (created before step 2) stay open to the whole team."""
    if user is None:
        return False
    return user.is_admin or not app.get("owner") or app.get("owner") == user.login


def deployed_url(app: dict[str, Any]) -> str | None:
    """URL of the last successful Docker deployment, if the instance still answers."""
    try:
        report = json.loads((Path(app["path"]) / HARNESS_DIR / deployer.LAST_DEPLOY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not report.get("ok") or not report.get("url"):
        return None
    try:
        return str(report["url"]) if deployer.fetch(str(report["url"]).rstrip("/") + "/health", 0.6)[0] == 200 else None
    except OSError:
        return None


class Handler(BaseHTTPRequestHandler):
    server_version = "AppHarnessStudio/1.0"
    studio: Studio  # injected by make_server
    session: auth.Session | None = None  # server mode: the request's session (set by token_ok)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - imposed signature
        if os.environ.get("STUDIO_DEBUG"):
            super().log_message(format, *args)

    # -- responses
    def _headers(self, status: HTTPStatus, ctype: str, length: int, cookies: tuple[str, ...] = ()) -> None:
        self.send_response(status)
        for value in cookies:
            self.send_header("Set-Cookie", value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()

    def send_bytes(
        self, data: bytes, ctype: str, status: HTTPStatus = HTTPStatus.OK, cookies: tuple[str, ...] = ()
    ) -> None:
        self._headers(status, ctype, len(data), cookies)
        self.wfile.write(data)

    def send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK, cookies: tuple[str, ...] = ()) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_bytes(body, "application/json; charset=utf-8", status, cookies)

    def redirect(self, location: str, cookies: tuple[str, ...] = ()) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        for value in cookies:
            self.send_header("Set-Cookie", value)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_page(
        self,
        status: HTTPStatus,
        title: str,
        message: str,
        link: tuple[str, str] = ("Sign in", "/auth/login"),
        cookies: tuple[str, ...] = (),
    ) -> None:
        """Small HTML page (sign-in refused, signed out…), without script."""
        page = AUTH_PAGE.format(
            title=html.escape(title), message=html.escape(message), label=html.escape(link[0]), href=html.escape(link[1])
        )
        self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8", status, cookies)

    def send_problem(self, status: HTTPStatus, message: str) -> None:
        self.send_json({"detail": message}, status)

    def send_file(self, path: Path) -> None:
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("svg+xml"):
            ctype += "; charset=utf-8"
        if ctype.startswith(("video/", "audio/")):
            self.send_media(path, ctype)
            return
        self.send_bytes(path.read_bytes(), ctype)

    def send_media(self, path: Path, ctype: str) -> None:
        """Video served in chunks, with Range support (206) to be able to seek."""
        size = path.stat().st_size
        start, end, status = 0, size - 1, HTTPStatus.OK
        wanted = self.headers.get("Range", "").strip()
        if wanted:
            match = RANGE.match(wanted)
            if match and match.group(1):
                start = int(match.group(1))
                if match.group(2):
                    end = min(int(match.group(2)), size - 1)
            elif match and match.group(2):
                start = max(0, size - int(match.group(2)))
            if not match or start > end or start >= size:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                while length > 0:
                    chunk = fh.read(min(MEDIA_CHUNK, length))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    length -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # the browser often interrupts a video request to start another one

    # -- checks
    def host_ok(self) -> bool:
        host = self.headers.get("Host", "").lower()
        if self.studio.server_config:
            return host.split(":")[0] in self.studio.server_config.studio_hosts
        port = self.server.server_address[1]
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def cookies(self) -> dict[str, str]:
        try:
            jar: SimpleCookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return {}
        return {key: morsel.value for key, morsel in jar.items()}

    def current_session(self) -> auth.Session | None:
        return self.studio.auth.get(self.cookies().get(auth.SESSION_COOKIE)) if self.studio.auth else None

    def token_ok(self) -> bool:
        if self.studio.auth:  # server mode: open session and anti-CSRF token of that session
            self.session = self.current_session()
            sent = self.headers.get("X-Studio-Token", "")
            return self.session is not None and hmac.compare_digest(sent, self.session.csrf)
        return hmac.compare_digest(self.headers.get("X-Studio-Token", ""), self.studio.token)

    def deny_api(self) -> None:
        if self.studio.auth and self.current_session() is None:
            self.send_json({"detail": "Session expired: sign in again.", "login": "/auth/login"}, HTTPStatus.UNAUTHORIZED)
        else:
            self.send_problem(HTTPStatus.FORBIDDEN, "Session token missing or invalid.")

    def admin_ok(self) -> bool:
        if self.studio.auth:
            return self.session is not None and self.session.user.is_admin
        return self.studio.settings.check(self.headers.get("X-Admin-Token"))

    def read_json(self) -> Any:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            raise BadRequest("Request too large.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if length and "application/json" not in self.headers.get("Content-Type", ""):
            raise BadRequest("JSON expected.", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError as exc:
            raise BadRequest("Invalid JSON.", HTTPStatus.BAD_REQUEST) from exc

    # -- routes
    def do_GET(self) -> None:  # noqa: N802 - name imposed by http.server
        url = urlsplit(self.path)
        if url.path == "/internal/tls-ask" and self.studio.platform and self.studio.server_config:
            # Caddy (on-demand TLS), before a certificate: is this address one of the Studio's? Only answers yes or no.
            domain = parse_qs(url.query).get("domain", [""])[0]
            names = {str(a.get("slug") or a.get("container") or "") for a in self.studio.registry.all()}
            allowed = publish.tls_allowed(domain, self.studio.server_config, names)
            self.send_bytes(b"yes" if allowed else b"no", "text/plain; charset=utf-8", HTTPStatus.OK if allowed else HTTPStatus.FORBIDDEN)
            return
        if not self.host_ok():
            self.send_problem(HTTPStatus.BAD_REQUEST, "Host not allowed.")
            return
        url = urlsplit(self.path)
        path = url.path
        if self.studio.auth and path.startswith("/auth/"):
            self._auth_get(path, {k: v[0] for k, v in parse_qs(url.query).items()})
        elif path in {"/", "/index.html"}:
            token = self.studio.token
            if self.studio.auth:
                session = self.current_session()
                if session is None:
                    self.redirect("/auth/login")
                    return
                token = session.csrf
            org = self.studio.settings.load()["organization"]
            page = (
                (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("{{token}}", token)
                .replace("{{org_lang}}", org["language"]).replace("{{org_color}}", org["color"])
            )  # fmt: skip
            self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
        elif path.startswith("/shared/") and path.removeprefix("/shared/") in SHARED_FILES:
            self.send_file(SHARED_FILES[path.removeprefix("/shared/")])
        elif (m := ORG_LOGO.match(path)) and (logo := self.studio.settings.logo_path()) and logo.name == m.group(1):
            self.send_file(logo)
        elif path.startswith("/static/") and self._static(path.removeprefix("/static/")):
            self.send_file(STATIC_DIR / path.removeprefix("/static/"))
        elif path.startswith("/api/"):
            if not self.token_ok():
                self.deny_api()
                return
            self._api_get(path, {k: v[0] for k, v in parse_qs(url.query).items()})
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Not found.")

    def _auth_get(self, path: str, query: dict[str, str]) -> None:
        """Sign-in with Forgejo accounts (server mode)."""
        studio_auth = self.studio.auth
        assert studio_auth is not None
        secure = studio_auth.secure_cookies
        clear = auth.cookie(auth.LOGIN_COOKIE, "", max_age=0, secure=secure)
        config = studio_auth.config
        if path == "/auth/login":
            try:
                state, url = studio_auth.begin()
            except auth.AuthError as exc:
                self.send_page(HTTPStatus.SERVICE_UNAVAILABLE, "Sign-in impossible", str(exc), ("Try again", "/auth/login"))
                return
            self.redirect(url, (auth.cookie(auth.LOGIN_COOKIE, state, max_age=auth.LOGIN_TTL, secure=secure),))
        elif path == "/auth/callback":
            if query.get("error"):
                self.send_page(HTTPStatus.OK, "Sign-in cancelled", "Forgejo did not authorise the sign-in.", cookies=(clear,))
                return
            try:
                session = studio_auth.finish(query.get("code", ""), query.get("state", ""), self.cookies().get(auth.LOGIN_COOKIE, ""))
            except auth.Denied as exc:
                message = (
                    f"The account “{exc.login}” has no access to {STUDIO_NAME}. Ask an IT manager to "
                    f"add you to the team “{config.team}” of the organisation “{config.org}” in Forgejo."
                )
                self.send_page(HTTPStatus.FORBIDDEN, "Access not allowed", message, ("Open Forgejo", config.forgejo_public_url), (clear,))
            except auth.AuthError as exc:
                self.send_page(HTTPStatus.BAD_REQUEST, "Sign-in interrupted", str(exc), ("Start again", "/auth/login"), (clear,))
            except RuntimeError as exc:  # Forgejo unreachable while computing the role
                self.send_page(HTTPStatus.BAD_GATEWAY, "Sign-in impossible", str(exc), ("Start again", "/auth/login"), (clear,))
            else:
                opened = auth.cookie(auth.SESSION_COOKIE, session.id, max_age=auth.SESSION_TTL, secure=secure)
                self.redirect("/", (clear, opened))
        elif path == "/auth/logged-out":
            message = (
                f"Your {STUDIO_NAME} session is closed. Your Forgejo session stays open: on a shared computer, "
                "sign out of Forgejo too."
            )
            self.send_page(HTTPStatus.OK, "You are signed out", message, ("Sign in again", "/auth/login"))
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Not found.")

    def _trigram(self) -> str:
        if self.session:
            return user_trigram(user=self.session.user)
        return user_trigram(self.studio.settings.load())

    @staticmethod
    def _static(name: str) -> bool:
        return bool(STATIC_NAME.match(name)) and (STATIC_DIR / name).is_file()

    def _api_get(self, path: str, query: dict[str, str]) -> None:
        if path == "/api/env":
            env = environment(self.studio.default_parent, self.studio.settings, self.studio.server_config)
            env["user"] = self.session.user.public() if self.session else None
            if self.session:
                env["trigram"] = user_trigram(user=self.session.user)
            self.send_json(env)
        elif path == "/api/claude":
            if not self._claude_allowed():
                self.send_problem(HTTPStatus.FORBIDDEN, CLAUDE_ON_SERVER)
                return
            self.send_json(claude_account.overview(self.studio.claude_login, self.studio.claude_installer, query.get("fresh") == "1"))
        elif path == "/api/ai-usage":
            if self._ai_usage_allowed():
                ai_usage.start_probe()  # values older than 15 min: refreshed in the background
            self.send_json({**ai_usage.view(), "can_refresh": self._ai_usage_allowed()})
        elif path == "/api/templates":
            self.send_json(templates())
        elif path == "/api/check":
            parent, folder = query.get("parent", ""), query.get("folder", "")
            if self.studio.platform:  # server: imposed folder
                parent, folder = str(self.studio.default_parent), ""
            self.send_json(check_target(query.get("name", ""), parent, folder, self._trigram(), self.studio.reserved(), query.get("tech", "")))
        elif path == "/api/apps":
            self.send_json(self.studio.apps(self.session.user if self.session else None))
        elif path == "/api/storage":
            self.send_json(storage_report(self.studio, self.session.user if self.session else None))
        elif path == "/api/admin/users":
            if not (self.studio.platform and self.admin_ok()):
                self.send_problem(HTTPStatus.FORBIDDEN, "Reserved for the Studio's administrators (server mode).")
                return
            try:
                self.send_json(self.studio.platform.list_users())
            except RuntimeError as exc:
                self.send_problem(HTTPStatus.BAD_GATEWAY, str(exc))
        elif path == "/api/admin/settings":
            if not self.admin_ok():
                self.send_problem(HTTPStatus.UNAUTHORIZED, "Administrator session required.")
                return
            self.send_json(self._admin_view())
        elif path == "/api/admin/forge":
            if not (self.studio.platform and self.admin_ok()):
                self.send_problem(HTTPStatus.FORBIDDEN, "Reserved for the Studio's administrators (server mode).")
                return
            try:
                self.send_json(forge_inventory(self.studio))
            except RuntimeError as exc:
                self.send_problem(HTTPStatus.BAD_GATEWAY, str(exc))
        elif path == "/api/jobs":
            user = self.session.user if self.session else None
            self.send_json([j.summary() for j in self.studio.creator.visible(user, bool(self.studio.platform))])
        elif (m := JOB_PATH.match(path)) and (job := self.studio.creator.get(m.group(1))):
            user = self.session.user if self.session else None
            if self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
                self.send_problem(HTTPStatus.FORBIDDEN, "Log reserved for the person who started the generation and the administrators.")
            else:
                self.send_json(job.snapshot())
        elif (m := JOB_DIAG_PATH.match(path)) and (job := self.studio.creator.get(m.group(1))) and job.diag:
            user = self.session.user if self.session else None
            if self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
                self.send_problem(HTTPStatus.FORBIDDEN, "Report reserved for the person who started the generation and the administrators.")
            else:
                self.send_bytes(job.diag.markdown(job.name).encode("utf-8"), "text/markdown; charset=utf-8")
        elif (m := APP_EXPORT_FILE.match(path)) and (app := self.studio.registry.get(m.group(1))):
            self._send_export(app, m.group(2))
        elif (m := APP_CODE_PATH.match(path)) and (app := self.studio.registry.get(m.group(1))):
            self._send_code(app, m.group(2), query)
        elif (m := APP_BRIEF_PATH.match(path)) and (app := self.studio.registry.get(m.group(1))):
            history = app.get("brief_history") or []
            base, _ = brief_parts(history)
            built = app.get("brief_built") or 0
            entries = [{**e, "kind": brief_kind(e), "built": e["version"] <= built} for e in reversed(history)]
            self.send_json(
                {
                    "brief": app.get("brief", ""),
                    "origin": base["text"] if base else "",
                    "built": built,
                    "history": entries,
                    "kinds": BRIEF_KINDS,
                    "sources": [p.name.removesuffix(".md") for p in app_sources(Path(app["path"]))],
                }
            )
        elif (m := APP_VERSIONS_PATH.match(path)) and (app := self.studio.registry.get(m.group(1))):
            self.send_json(self.studio.versions_of(app))
        elif path == "/api/brief-templates":
            self.send_json(brief_templates())
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Not found.")

    def _discard_body(self) -> None:
        """Reads and discards the body of a refused request (otherwise the client sees a connection reset)."""
        try:
            remaining = min(int(self.headers.get("Content-Length") or 0), MAX_UPLOAD)
        except ValueError:
            return
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)

    def do_POST(self) -> None:  # noqa: N802 - name imposed by http.server
        if not self.host_ok():
            self._discard_body()
            self.send_problem(HTTPStatus.BAD_REQUEST, "Host not allowed.")
            return
        if not self.token_ok():
            self._discard_body()
            self.deny_api()
            return
        path = urlsplit(self.path).path
        if path == "/auth/logout" and self.studio.auth and self.session:
            self.studio.auth.logout(self.session.id)
            clear = auth.cookie(auth.SESSION_COOKIE, "", max_age=0, secure=self.studio.auth.secure_cookies)
            self.send_json({"ok": True, "next": "/auth/logged-out"}, cookies=(clear,))
            return
        try:
            if path == "/api/upload":
                self.send_json(self._upload(), HTTPStatus.CREATED)
                return
            if path in {"/api/admin/logo", "/api/admin/logo/remove", "/api/admin/publication/check"}:
                self._admin_extra(path)
                return
            body = self.read_json()
            if path == "/api/admin/users" or USER_ACTION_PATH.match(path):
                self._accounts(path, body if isinstance(body, dict) else {})
            elif path == "/api/admin/forge/delete-image":
                self._delete_image(body if isinstance(body, dict) else {})
            elif path in ADMIN_PATHS:
                self._admin(path, body if isinstance(body, dict) else {})
            elif path == "/api/create":
                if self.studio.platform and isinstance(body, dict):
                    body = {**body, "parent": str(self.studio.default_parent), "folder": ""}  # server: imposed folder
                req = validate_create(
                    body, self.studio.uploads, default_docker_prefix(self.studio.settings.load()), self._trigram(), self.studio.reserved()
                )
                if self.session:  # server mode: the application and its first commit carry its author's name
                    user = self.session.user
                    req = {**req, "owner": {"login": user.login, "name": user.name, "email": user.email}}
                self.send_json(self.studio.creator.start(req).snapshot(), HTTPStatus.ACCEPTED)
            elif path == "/api/ai-usage/refresh":
                if not self._ai_usage_allowed():
                    raise BadRequest("Reserved for the Studio's administrators.", HTTPStatus.FORBIDDEN)
                started = ai_usage.start_probe(force=True)
                self.send_json({**ai_usage.view(), "probing": True if started else ai_usage.view()["probing"], "can_refresh": True})
            elif path in CLAUDE_ACTIONS:
                self._claude_action(path, body if isinstance(body, dict) else {})
            elif path == "/api/brief-assist":
                self.send_json(self.studio.assist_brief(body if isinstance(body, dict) else {}, self.session.user if self.session else None))
            elif m := JOB_CANCEL_PATH.match(path):
                self._cancel_job(m.group(1))
            elif m := UPLOAD_REMOVE_PATH.match(path):
                self.studio.remove_upload(m.group(1))
                self.send_json({"ok": True})
            elif m := APP_ACTION_PATH.match(path):
                self._app_action(m.group(1), m.group(2), body if isinstance(body, dict) else {})
            else:
                self.send_problem(HTTPStatus.NOT_FOUND, "Not found.")
        except BadRequest as exc:
            self.send_problem(exc.status, str(exc))
        except conf.SettingsError as exc:
            self.send_problem(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
        except conf.AdminError as exc:
            self.send_problem(HTTPStatus.UNAUTHORIZED, str(exc))
        except RuntimeError as exc:
            self.send_problem(HTTPStatus.CONFLICT, str(exc))

    # -- Claude Code on the workstation (the agents' sign-in)
    def _claude_allowed(self) -> bool:
        """Workstation: the person's own Claude Code. Server: the Studio's Claude Code, for its administrators."""
        return not self.studio.platform or (self.session is not None and self.session.user.is_admin)

    def _claude_guard(self, path: str) -> None:
        if not self._claude_allowed():
            raise BadRequest(CLAUDE_ON_SERVER, HTTPStatus.FORBIDDEN)
        if self.studio.platform and path == "/api/claude/install":
            raise BadRequest("Claude Code is part of the Studio image.", HTTPStatus.CONFLICT)

    def _claude_action(self, path: str, body: dict[str, Any]) -> None:
        self._claude_guard(path)
        login, installer = self.studio.claude_login, self.studio.claude_installer
        try:
            if path == "/api/claude/login":
                login.start(str(body.get("method") or "claudeai"))
            elif path == "/api/claude/code":
                login.send_code(str(body.get("code") or ""))
            elif path == "/api/claude/cancel":
                login.cancel()
            elif path == "/api/claude/logout":
                login.cancel()
                claude_account.logout()
            elif path == "/api/claude/install":
                installer.start()
        except claude_account.AccountError as exc:
            raise BadRequest(str(exc), HTTPStatus.CONFLICT) from exc
        self.send_json(claude_account.overview(login, installer, fresh=True))

    # -- administration
    def _accounts(self, path: str, body: dict[str, Any]) -> None:
        """Forgejo accounts (server mode, administrators): creation, role, password, activation."""
        platform, studio_auth = self.studio.platform, self.studio.auth
        if not (platform and studio_auth and self.session and self.admin_ok()):
            raise BadRequest("Reserved for the Studio's administrators (server mode).", HTTPStatus.FORBIDDEN)
        try:
            if path == "/api/admin/users":
                login = str(body.get("login", "")).strip()
                password = platform.create_user(login, str(body.get("name", "")), str(body.get("email", "")), str(body.get("role", "user")))
                self.send_json({"login": login, "password": password}, HTTPStatus.CREATED)
                return
            match = USER_ACTION_PATH.match(path)
            assert match is not None
            login, action = match.group(1), match.group(2)
            if login.lower() == self.session.user.login.lower():
                raise BadRequest("Your own account is managed in Forgejo (so as not to lose access).", HTTPStatus.CONFLICT)
            if action == "role":
                platform.set_role(login, str(body.get("role", "")))
                result: dict[str, Any] = {"ok": True}
            elif action == "password":
                result = {"password": platform.reset_password(login)}
            else:
                active = body.get("active")
                if not isinstance(active, bool):
                    raise BadRequest("Value “active” expected (yes or no).")
                platform.set_active(login, active)
                result = {"ok": True}
            result["sessions_closed"] = studio_auth.revoke(login)  # the new role applies at once
            self.send_json(result)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

    def _delete_image(self, body: dict[str, Any]) -> None:
        """Deletes one tag of an image from the registry (administrators). Refused while a container uses it."""
        platform = self.studio.platform
        if not (platform and self.session and self.admin_ok()):
            raise BadRequest("Reserved for the Studio's administrators (server mode).", HTTPStatus.FORBIDDEN)
        owner, name, version = (str(body.get(k, "")) for k in ("owner", "name", "version"))
        ref = f"{platform.config.registry}/{owner}/{name}:{version}"
        used = [c["name"] for c in platform.local_images().get(ref, {}).get("containers", [])]
        used += [str(a.get("name")) for a in self.studio.registry.all() if a.get("image") == ref]
        if used:
            raise BadRequest(f"Version in use ({', '.join(sorted(set(used)))}): it cannot be deleted.", HTTPStatus.CONFLICT)
        try:
            platform.delete_image_version(owner, name, version)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except RuntimeError as exc:
            raise BadRequest(str(exc), HTTPStatus.BAD_GATEWAY) from exc
        self.send_json({"ok": True})

    def _admin_view(self) -> dict[str, Any]:
        values = self.studio.settings.load()
        return {
            **values,
            "effective_prefix": default_docker_prefix(values),
            "status": {
                "git_helper": conf.git_credential_helper() if shutil.which("git") else "",
                "jfrog_logged_in": conf.docker_logged_in(values["jfrog"]["registry"]),
            },
        }

    def _admin(self, path: str, body: dict[str, Any]) -> None:
        settings = self.studio.settings
        if self.studio.auth:  # server mode: no workstation password, the Forgejo role decides
            if path != "/api/admin/settings":
                raise BadRequest("Unavailable on the server: the accounts are Forgejo's.", HTTPStatus.NOT_FOUND)
            if not self.admin_ok():
                raise BadRequest("Reserved for the Studio's administrators.", HTTPStatus.FORBIDDEN)
            self._rename_org(body)
            _, notes = settings.update(body, normalize_docker_prefix)
            notes += self.studio.apply_publication()
            self.send_json({**self._admin_view(), "notes": notes})
            return
        if path == "/api/admin/setup":
            self.send_json({"admin_token": settings.setup(body.get("password"))}, HTTPStatus.CREATED)
            return
        if path == "/api/admin/login":
            self.send_json({"admin_token": settings.login(body.get("password"))})
            return
        token = self.headers.get("X-Admin-Token")
        if path == "/api/admin/logout":
            settings.logout(token)
            self.send_json({"ok": True})
            return
        if not settings.check(token):
            raise conf.AdminError("Administrator session expired: sign in again.")
        if path == "/api/admin/password":
            settings.change_password(body.get("current"), body.get("new"))
            self.send_json({"ok": True})
        else:
            _, notes = settings.update(body, normalize_docker_prefix)
            self.send_json({**self._admin_view(), "notes": notes})

    def _rename_org(self, body: dict[str, Any]) -> None:
        """Server mode: a new Forgejo organisation name renames the organisation (repositories, teams and images follow)."""
        platform = self.studio.platform
        org = body.get("organization") if isinstance(body.get("organization"), dict) else {}
        wanted = str(org.get("forgejo_org") or "").strip()
        if not (platform and wanted) or wanted == platform.config.org:
            return
        if not conf.FORGEJO_ORG.match(wanted):
            raise conf.SettingsError("Invalid Forgejo organisation: letters, digits, dots, hyphens.")
        platform.rename_org(platform.config.org, wanted)

    def _ai_usage_allowed(self) -> bool:
        """A probe uses the Studio's Claude account: on a server, its administrators decide; locally, the person."""
        return self.admin_ok() if self.studio.auth else True

    def _admin_allowed(self) -> bool:
        if self.studio.auth:
            return self.admin_ok()
        return self.studio.settings.check(self.headers.get("X-Admin-Token"))

    def _admin_extra(self, path: str) -> None:
        """Organisation logo (raw image in the body) and DNS check of the public addresses."""
        if not self._admin_allowed():
            self._discard_body()
            raise conf.AdminError("Administrator session required.")
        if path == "/api/admin/logo":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= conf.MAX_LOGO:
                self._discard_body()
                raise conf.SettingsError(f"Logo: an image of {conf.MAX_LOGO // 1024} KB at most.")
            self.studio.settings.save_logo(self.rfile.read(length))
            self.send_json(self._admin_view(), HTTPStatus.CREATED)
        elif path == "/api/admin/logo/remove":
            self._discard_body()
            self.studio.settings.remove_logo()
            self.send_json(self._admin_view())
        else:
            self._discard_body()
            pub = self.studio.settings.load()["publication"]
            config = self.studio.server_config
            if config:
                studio_host, domain = config.studio_hosts[0], config.apps_domain
            else:  # workstation: checks the addresses saved for the server, before deploying it
                studio_host, domain = pub["studio_host"], pub["apps_domain"] or pub["studio_host"]
                if not studio_host:
                    raise BadRequest("Enter and save the Studio address first.")
            self.send_json({"rows": publish.dns_check(studio_host, domain, pub)})

    def _upload(self) -> dict[str, Any]:
        """Upload of a raw document (body = file bytes, name in X-File-Name, URL-encoded)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0:
            raise BadRequest("Empty file.")
        if length > MAX_UPLOAD:
            raise BadRequest("File too large (30 MB at most).", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        filename = unquote(self.headers.get("X-File-Name", "")).strip()
        if not filename:
            raise BadRequest("File name missing.")
        return self.studio.add_upload(filename, self.rfile.read(length))

    def _cancel_job(self, job_id: str) -> None:
        job = self.studio.creator.get(job_id)
        user = self.session.user if self.session else None
        if job is None:
            self.send_problem(HTTPStatus.NOT_FOUND, "Unknown task.")
        elif self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
            self.send_problem(HTTPStatus.FORBIDDEN, "Only the person who started the generation and the administrators can stop it.")
        else:
            self.send_json(job.summary() if (job := self.studio.creator.cancel(job_id)) else {})

    def _send_code(self, app: dict[str, Any], what: str, query: dict[str, str]) -> None:
        """Read-only view of the generated code: files, a file, Git history, a commit (all signed-in people)."""
        path = Path(str(app.get("path") or "")).expanduser()
        if not path.is_absolute() or not path.is_dir() or not (path / HARNESS_DIR).is_dir():
            self.send_problem(HTTPStatus.NOT_FOUND, "Application folder not found (moved or deleted).")
            return
        try:
            if what == "tree":
                self.send_json(codeview.tree(path))
            elif what == "file":
                self.send_json(codeview.read(path, query.get("path", "")))
            elif what == "history":
                data = codeview.history(path)
                data["forgejo"] = str(app.get("repo") or "")
                self.send_json(data)
            else:
                self.send_json(codeview.show(path, query.get("hash", "")))
        except ValueError as exc:
            self.send_problem(HTTPStatus.BAD_REQUEST, str(exc))
        except (FileNotFoundError, OSError):
            self.send_problem(HTTPStatus.NOT_FOUND, "File not found.")

    def _app_action(self, app_id: str, action: str, body: dict[str, Any]) -> None:
        app = self.studio.registry.get(app_id)
        if not app:
            self.send_problem(HTTPStatus.NOT_FOUND, "Unknown application.")
        elif self.studio.auth and not can_manage(app, self.session.user if self.session else None):
            self.send_problem(
                HTTPStatus.FORBIDDEN, "Only the person who created the application and the administrators can manage it."
            )
        elif self.studio.platform and action in {"run", "stop", "open"}:
            self._server_action(app, action)
        elif action == "run":
            url = self.studio.runner.run(app)
            self.studio.registry.touch(app_id, "run")
            self.send_json({"url": url})
        elif action == "stop":
            self.studio.runner.stop(app_id)
            self.send_json({"url": None})
        elif action == "forget":
            self.studio.runner.stop(app_id)
            self.studio.registry.forget(app_id)
            self.send_json({"ok": True})
        elif action == "delete":
            if body.get("dry_run"):
                self.send_json({"items": purge_plan(app, self.studio.platform, self.studio.registry.all())})
                return
            if str(body.get("confirm", "")).strip() != app["name"]:
                raise BadRequest("Type the exact application name again to confirm the deletion.")
            if job := self.studio.creator.running_for(app_id):  # generation running: stop it, it deletes everything
                self.studio.creator.cancel(job.id)
                label = "Running generation stopped: the deletion finishes in the task hourglass"
                self.send_json({"items": [{"key": "job", "label": label, "status": "ok"}], "ok": True, "job": job.id})
                return
            items = purge_app(app, self.studio)
            self.send_json({"items": items, "ok": all(i["status"] in ("ok", "manual") or i["key"] == "docker" and i["status"] == "skip" for i in items)})
        elif action == "export":
            self._export(app, body)
        elif action == "integrate":
            if self.studio.creator.running_for(app_id):
                raise RuntimeError("A task is already running on this application: wait until it ends.")
            user = self.session.user if self.session else None
            self.send_json(self.studio.creator.evolve(app, user).snapshot(), HTTPStatus.ACCEPTED)
        elif action == "change":
            user = self.session.user if self.session else None
            kind = body.get("kind", "ajout")
            docs, tag = body.get("documents") or [], body.get("tag") or ""
            if not isinstance(docs, list) or not all(isinstance(d, str) for d in docs) or not isinstance(tag, str):
                raise BadRequest("Invalid request.")
            self.send_json(
                self.studio.change(app, clean_brief(body.get("text", "")), kind if isinstance(kind, str) else "ajout", user, docs, tag.strip(), body.get("confirm") is True),
                HTTPStatus.ACCEPTED,
            )
        elif action == "tag-version":
            version, tag = body.get("version"), body.get("tag", "")
            if not isinstance(version, str) or not isinstance(tag, str):
                raise BadRequest("Invalid request.")
            self.send_json(self.studio.tag_version(app, version, tag.strip()))
        elif action == "rollback":
            user = self.session.user if self.session else None
            self.send_json(self.studio.rollback(app, str(body.get("version", "")), body.get("restore_data") is True, user), HTTPStatus.ACCEPTED)
        elif action == "purge-versions":
            raw = body.get("versions")
            if not isinstance(raw, list) or not all(isinstance(v, str) for v in raw):
                raise BadRequest("Choose the versions to purge.")
            self.send_json(self.studio.purge_versions(app, raw, body.get("data_only") is True, body.get("force") is True))
        elif action == "brief":
            text = clean_brief(body.get("text", ""))
            kind = body.get("kind", "revision")
            user = self.session.user if self.session else None
            confirmed = body.get("confirm") is True
            self.send_json(self.studio.update_brief(app, text, user, kind if isinstance(kind, str) else "", confirmed))
        else:
            target = body.get("target", "folder")
            if target == "export":  # folder of an export of this application
                folder = export_folder(self.studio, app, str(body.get("folder", "")))
                open_path(folder, "folder")
                self.send_json({"ok": True})
                return
            if target not in {"folder", "code"}:
                raise BadRequest("Unknown target.")
            open_path(Path(app["path"]), target)
            self.studio.registry.touch(app_id, "open")
            self.send_json({"ok": True})


    def _export(self, app: dict[str, Any], body: dict[str, Any]) -> None:
        """Export of the image and the deployment scripts (Docker Compose, Kubernetes, push to a registry)."""
        root = Path(app["path"])
        out = self.studio.export_dir / app["id"]
        out.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        try:
            include = body.get("include_image")
            result = exporter.export_app(
                app,
                deployer.project_name(root),
                out,
                lines.append,
                include_image=include if isinstance(include, bool) else None,
                config=exporter.ExportConfig.from_settings(self.studio.settings.load()),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"Export impossible: {exc}") from exc
        data = result.public()
        if result.archive:
            data["download"] = f"/api/apps/{app['id']}/exports/{result.archive.name}"
        data["log"] = lines
        self.send_json(data)

    def _send_export(self, app: dict[str, Any], filename: str) -> None:
        if self.studio.auth and not can_manage(app, self.session.user if self.session else None):
            self.send_problem(HTTPStatus.FORBIDDEN, "Export reserved for the person who created the application and the administrators.")
            return
        path = self.studio.export_dir / app["id"] / filename
        if not path.is_file():
            self.send_problem(HTTPStatus.NOT_FOUND, "Export not found.")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with path.open("rb") as src:
            shutil.copyfileobj(src, self.wfile, 1 << 20)

    def _server_action(self, app: dict[str, Any], action: str) -> None:
        platform = self.studio.platform
        assert platform is not None
        name = app.get("container")
        if action == "open" or not name:
            raise BadRequest("Action unavailable on the server: the application has no container.")
        if action == "stop":
            platform.stop_app(str(name))
            self.send_json({"url": None})
        elif platform.resume_app(str(name), app.get("image"), app.get("slug"), Path(app["path"])):
            self.studio.registry.touch(app["id"], "run")
            self.send_json({"url": platform.config.app_url(str(app.get("slug") or name))})
        else:
            raise RuntimeError("Cannot start the container.")


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"


def make_server(studio: Studio, port: int, host: str = "127.0.0.1") -> StudioServer:
    handler = type("BoundHandler", (Handler,), {"studio": studio})
    last: OSError | None = None
    for candidate in range(port, port + 20) if port else [0]:
        try:
            return StudioServer((host, candidate), handler)
        except OSError as exc:
            last = exc
    raise OSError(f"no free port from {port}") from last


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765, help="listening port (tries the next 20 if busy)")
    parser.add_argument("--parent", help="parent folder offered for new applications (default: current folder)")
    parser.add_argument("--open", action="store_true", help="opens the browser")
    parser.add_argument("--host", default="127.0.0.1", help="listening address (0.0.0.0 in the server-mode container)")
    args = parser.parse_args(argv)

    studio = Studio(Path(args.parent or os.getcwd()).expanduser().resolve(), parent_fixed=bool(args.parent))
    server = make_server(studio, args.port, args.host)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"{STUDIO_NAME}: {url}  (Ctrl+C to stop)", flush=True)
    if args.open:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        studio.runner.stop_all()
        server.server_close()
        shutil.rmtree(studio.upload_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
