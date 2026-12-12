#!/usr/bin/env python3
"""MaranSoft Studio : interface graphique pour créer des applications.

Usage :
    python server.py [--port 8765] [--parent DOSSIER] [--open]

Le serveur n'écoute que sur 127.0.0.1. Chaque appel /api/* exige le jeton de
session injecté dans la page (en-tête X-Studio-Token) et un en-tête Host local.
Les réglages administrateur (Git, JFrog, valeurs par défaut) sont décrits dans settings.py ; les routes
/api/admin/* exigent en plus une session administrateur (en-tête X-Admin-Token).
Mode serveur (UNFABRIC_MODE=server, voir forge.py et auth.py) : connexion avec les comptes Forgejo ; le jeton
de la page est celui de la session, l'administration est réservée au rôle « admin ».
Bibliothèque standard uniquement : aucune dépendance à installer.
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
from dataclasses import asdict, dataclass, field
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
import developer  # noqa: E402  (studio/developer.py : agent Développeur, Claude Code)
import auth  # noqa: E402  (studio/auth.py : connexion en mode serveur)
import azdo  # noqa: E402  (studio/azdo.py : connexion Azure DevOps, mode serveur)
import kube  # noqa: E402  (studio/kube.py : connexion Kubernetes, mode serveur)
import forge  # noqa: E402  (studio/forge.py : mode serveur)
import settings as conf  # noqa: E402  (studio/settings.py)
import export as exporter  # noqa: E402  (studio/export.py : image et scripts de déploiement)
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
# Composants du design system partagés avec les applications générées (liste fermée).
SHARED_FILES = {
    "tokens.css": SHARED_DIR / "css" / "tokens.css",
    "app.css": SHARED_DIR / "css" / "app.css",
    "theme.js": SHARED_DIR / "js" / "theme.js",
    "logo.svg": SHARED_DIR / "img" / "logo.svg",
}
STATIC_NAME = re.compile(r"^(?:[a-z0-9-]+\.(?:css|js|svg|png)|aide/[a-z0-9-]+\.(?:mp4|jpg)|guide/[a-z0-9-]+\.(?:md|svg))$")
MEDIA_CHUNK = 256 * 1024
RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
JOB_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})$")
JOB_CANCEL_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})/cancel$")
JOB_DIAG_PATH = re.compile(r"^/api/jobs/([0-9a-f]{32})/diagnostic$")
APP_ACTION_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/(run|stop|open|forget|delete|brief|export)$")
APP_EXPORT_FILE = re.compile(r"^/api/apps/([0-9a-f]{12})/exports/([A-Za-z0-9._-]{1,120}\.zip)$")
APP_BRIEF_PATH = re.compile(r"^/api/apps/([0-9a-f]{12})/brief$")
UPLOAD_REMOVE_PATH = re.compile(r"^/api/uploads/([0-9a-f]{16})/remove$")
USER_ACTION_PATH = re.compile(r"^/api/admin/users/([A-Za-z0-9][A-Za-z0-9._-]{0,38})/(role|password|active)$")
ADMIN_PATHS = {"/api/admin/setup", "/api/admin/login", "/api/admin/logout", "/api/admin/settings", "/api/admin/password"}
STUDIO_NAME = "MaranSoft Studio"
AUTH_PAGE = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} · MaranSoft Studio</title>
  <link rel="stylesheet" href="/shared/tokens.css">
  <link rel="stylesheet" href="/shared/app.css">
  <link rel="stylesheet" href="/static/studio.css">
  <link rel="icon" href="/static/maransoft-mark.png" type="image/png">
</head>
<body class="auth-page">
  <main class="auth-card">
    <img src="/static/maransoft-studio-logo.png" alt="MaranSoft Studio" width="210" height="42">
    <h1>{title}</h1>
    <p>{message}</p>
    <a class="btn main" href="{href}">{label}</a>
  </main>
</body>
</html>
"""
MAX_UPLOAD = 30 * 1024 * 1024
MAX_UPLOADS = 20
# Chemins transmis à VS Code (via code.cmd sous Windows) : caractères sûrs uniquement.
SAFE_PATH = re.compile(r"^[A-Za-z0-9 _\-.:\\/()]+$")
MAX_BODY = 64 * 1024
MAX_LOG_LINES = 2000
# Description de l'application (Markdown, plusieurs lignes) : versionnée dans le registre et dans le dépôt.
MAX_BRIEF = 12_000
MAX_BRIEF_VERSIONS = 50
BRIEF_FILE = Path(HARNESS_DIR) / "specs" / "besoin.md"
BRIEF_HISTORY_FILE = Path(HARNESS_DIR) / "specs" / "besoin-historique.md"
JOB_KEEP = 3600  # secondes pendant lesquelles une tâche terminée reste listée

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("image/jpeg", ".jpg")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("text/markdown", ".md")

TEMPLATE_INFO: dict[str, dict[str, Any]] = {
    "python-api": {
        "title": "Application web Python",
        "summary": "FastAPI + interface interactive, prête pour Docker.",
        "features": [
            "Registre, recherche, fiches et journal",
            "Thème Auto / Clair / Sombre",
            "Tests pytest ≥ 80 %, ruff, mypy strict",
            "Dockerfile non root, compose, CI GitHub",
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
# Les applications créées par le Studio portent ce préfixe dans Docker (projet Compose, conteneurs, image).
STUDIO_DOCKER_PREFIX = "app"
TITLE_PREFIX = re.compile(r"^(cahier des charges|cdc|sp[ée]cifications?( fonctionnelles)?|expression de besoins?)\s*[:–—-]?\s*", re.I)


def harness_home() -> Path:
    return Path(os.environ.get("APP_HARNESS_HOME") or Path.home() / ".app-harness")


def clean_env() -> dict[str, str]:
    """Environnement des sous-processus : sans le venv du Studio, sans barre de progression."""
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}}
    env["UV_NO_PROGRESS"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# --------------------------------------------------------------------------- registre


class Registry:
    """Applications créées par le Studio, mémorisées dans ~/.app-harness/apps.json."""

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
        """Compte une utilisation (lancement, ouverture du code) et retient la date de la dernière."""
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


# --------------------------------------------------------------------------- outils du poste


def tool_version(cmd: list[str], timeout: float = 6) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - exécutable résolu, arguments fixes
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
    """Préfixe Docker proposé : réglage administrateur, sinon APP_HARNESS_DOCKER_PREFIX (même vide), sinon « app »."""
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


DEFAULT_TEAM = "Mon équipe"


def branding(values: dict[str, Any] | None) -> dict[str, str]:
    """Signature affichée (Studio et applications générées) : Réglages > Général, sinon valeurs neutres."""
    general = (values or {}).get("general") or {}
    return {
        "organization": str(general.get("organization") or "").strip() or scaffold.DEFAULT_ORGANIZATION,
        "team": str(general.get("team") or "").strip() or DEFAULT_TEAM,
    }


def user_trigram(values: dict[str, Any] | None = None, user: Any = None) -> str:
    """Trigramme de la personne qui génère : son compte (mode serveur), sinon Réglages > Général,
    sinon déduit du nom de l'auteur Git (Prénom Nom → PNO). Vide si inconnu."""
    if user is not None:
        return scaffold.normalize_trigram(scaffold.trigram_from(getattr(user, "name", "") or ""))
    values = values or {}
    configured = scaffold.normalize_trigram(((values.get("general") or {}).get("trigram")) or "")
    if configured:
        return configured
    # l'auteur des commits des Réglages peut être une équipe : seul le nom Git personnel compte
    return scaffold.normalize_trigram(scaffold.trigram_from(_git_user_name()))


def integrations(values: dict[str, Any], docker_running: bool, home: Path | None = None) -> dict[str, Any]:
    """Résumé non sensible des intégrations, pour l'assistant (aucun jeton, aucun identifiant)."""
    git, jfrog, azure, cluster = values["git"], values["jfrog"], values["azure"], values["kube"]
    return {
        "kube": {
            "enabled": bool(cluster["enabled"]),
            "namespace": cluster["namespace"] if cluster["enabled"] else "",
            "example_url": kube_target(cluster).url("<nom>") if cluster["enabled"] and cluster["domain"] else "",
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
            "claude": {"ok": shutil.which("claude") is not None, "version": None},
        },
        "agent": developer.status(server is not None),
        "default_parent": str(default_parent),
        "accents": list(scaffold.ACCENTS),
        "default_description": scaffold.DEFAULT_DESCRIPTION,
        "docker_prefix": default_docker_prefix(values),
        "trigram": user_trigram(values),
        **branding(values),
        "export": {"include_image": bool((values.get("export") or {}).get("include_image", True))},
        "admin_configured": bool(settings and settings.admin_configured()),
        "mode": "server" if server else "local",
        "server": {
            "forgejo": server.forgejo_public_url,
            "org": server.org,
            "apps_domain": server.apps_domain,
            "registry": server.registry,
            "example_url": server.app_url("<nom>"),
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
    """Le dossier du Studio est un plugin Claude Code : Claude Code y refuse toute écriture de l'agent."""
    return path.resolve().is_relative_to(PLUGIN_ROOT.resolve())


def safe_parent(path: Path) -> Path:
    """Dossier parent par défaut, jamais dans le dossier du Studio (lancé depuis studio/ par exemple)."""
    return PLUGIN_ROOT.parent if inside_studio(path) else path


def req_dest(req: dict[str, Any]) -> Path:
    """Dossier de l'application d'une demande validée (repli : parent + nom technique déduit du nom)."""
    if req.get("dest"):
        return Path(req["dest"])
    return Path(req["parent"]) / scaffold.technical_name(req["name"])


def req_tech(req: dict[str, Any]) -> str:
    return req.get("tech") or req_dest(req).name


def app_slug(dest: Path) -> str:
    """Identifiant Docker / URL / dépôt d'une application : nom du dossier, « _ » remplacés par « - »."""
    return dest.name.lower().replace("_", "-")


def check_target(name: str, parent: str = "", folder: str = "", trigram: str = "") -> dict[str, Any]:
    """Vérifie le dossier de l'application.

    `folder` : chemin complet choisi par la personne (son dernier segment est le nom technique) ;
    sinon `parent` + nom technique déduit du nom (mots vides retirés, préfixé par le trigramme).
    """
    name = name.strip()
    if not name:
        return {"ok": False, "field": "name", "message": "Donnez un nom à l'application."}
    if len(name) > 80:
        return {"ok": False, "field": "name", "message": "80 caractères au maximum."}
    try:
        tech = scaffold.technical_name(name, trigram)
    except ValueError:
        return {"ok": False, "field": "name", "message": "Le nom doit contenir au moins une lettre ou un chiffre."}
    if folder.strip():
        dest = Path(folder.strip().rstrip("\\/")).expanduser()
        tech = dest.name
    else:
        base = Path(parent.strip()).expanduser() if parent.strip() else None
        if base is None or not base.is_absolute():
            return {"ok": False, "field": "parent", "message": "Indiquez un dossier complet (ex. D:\\dev\\gestion_frais).", "tech": tech}
        dest = base / tech
    result = {"tech": tech, "slug": tech.replace("_", "-"), "package": tech, "dest": str(dest)}
    if not dest.is_absolute() or dest.parent == dest:
        return {"ok": False, "field": "parent", "message": "Indiquez un dossier complet (ex. D:\\dev\\gestion_frais).", **result}
    if not scaffold.TECH_NAME.match(tech):
        return {
            "ok": False,
            "field": "parent",
            "message": f"Nom de dossier « {tech} » : minuscules, chiffres et « _ », commençant par une lettre (ex. {scaffold.technical_name(name, trigram)}).",
            **result,
        }
    if inside_studio(dest):
        return {"ok": False, "field": "parent", "message": f"Ce dossier fait partie de {STUDIO_NAME} : l'agent Développeur ne peut pas y écrire. Choisissez-en un autre (ex. {PLUGIN_ROOT.parent}).", **result}
    existing = next((p for p in dest.parents if p.exists()), None)
    if existing is None or not existing.is_dir():
        return {"ok": False, "field": "parent", "message": f"Le disque ou le dossier « {dest.anchor or dest.parent} » n'existe pas.", **result}
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        return {"ok": False, "field": "parent", "message": f"Le dossier « {dest.name} » existe déjà et n'est pas vide.", **result}
    created = "" if dest.parent.is_dir() else f" (le dossier {dest.parent} sera créé)"
    return {"ok": True, "message": "Nom disponible." + created, **result}


# --------------------------------------------------------------------------- créations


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
    owner: str = ""  # login de la personne qui a lancé la tâche (mode serveur)
    target: str = ""  # dossier de l'application : deux générations simultanées n'y écrivent jamais ensemble
    started: float = field(default_factory=time.time)
    ended: float | None = None
    current: str = ""  # étape en cours : chaque ligne du journal lui est rattachée (journal par agent)
    entries: list[tuple[str, str, str]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)  # interruption demandée
    procs: set[subprocess.Popen[str]] = field(default_factory=set, repr=False)  # processus à tuer si interruption
    diag: developer.Diagnostic | None = field(default=None, repr=False)  # option « Diagnostic Claude »
    diag_file: str = ""  # rapport enregistré (dossier diagnostics du Studio)

    def check(self) -> None:
        """Lève Cancelled si l'interruption a été demandée (avant une commande longue)."""
        if self.cancel.is_set():
            raise Cancelled("Génération interrompue")

    def track(self, proc: subprocess.Popen[str]) -> None:
        """Rattache un processus à la tâche : l'interruption le tue aussitôt."""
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
        """Vue légère, pour le sablier : sans le journal."""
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
    """La personne a interrompu la génération."""


def kill_tree(proc: subprocess.Popen[Any]) -> None:
    """Tue un processus et ses enfants (sous Windows, Claude Code lance lui-même uv, pytest…)."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False, creationflags=NO_WINDOW)  # noqa: S603, S607
    if proc.poll() is None:
        proc.kill()


def stream(job: Job, cmd: list[str], cwd: Path, timeout: int = 900, collect: list[str] | None = None) -> int:
    """Exécute une commande et recopie sa sortie, ligne à ligne, dans le journal de la création (et dans collect)."""
    job.check()
    exe = shutil.which(cmd[0]) or cmd[0]
    job.write(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(  # noqa: S603 - exécutable résolu, arguments fixes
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
        # suppression complète d'une application (fournie par Studio : purge_app) ; appelée après une interruption
        self.purge: Callable[[dict[str, Any]], list[dict[str, str]]] | None = None

    def start(self, req: dict[str, Any]) -> Job:
        if self.platform:
            return self._launch(req, self._server_steps(req))
        opts = req["options"]
        steps = [Step("scaffold", "Génération des fichiers")]
        if req["documents"]:
            steps.append(Step("sources", "Import du cahier des charges"))
        if opts["git"]:
            steps.append(Step("git", "Dépôt Git"))
        if opts["install"]:
            steps.append(Step("install", "Installation des dépendances (uv)"))
        if opts.get("develop"):
            steps.append(Step("develop", "Construction de l'application (agent Développeur)"))
            if opts.get("diagnostic"):
                steps.append(Step("diagnostic", "Diagnostic Claude : erreurs et blocages"))
        if opts["gates"]:
            steps.append(Step("gates", "Contrôles qualité : lint, types, tests"))
        if opts["deploy"]:
            steps.append(Step("deploy", "Déploiement Docker et test de fumée"))
        values = self.settings.load() if self.settings else {k: dict(v) for k, v in conf.DEFAULTS.items()}
        git = values["git"]
        if opts["git"] and git["enabled"] and git["push"] and git["remote_template"]:
            steps.append(Step("push", "Publication Git : commit initial et push"))
        if opts["publish"]:
            steps.append(Step("publish", "Publication de l'image dans JFrog"))
        return self._launch(req, steps)

    @staticmethod
    def _server_steps(req: dict[str, Any]) -> list[Step]:
        """Mode serveur : dépôt Forgejo, image publiée dans son registre, application lancée en conteneur."""
        opts = req["options"]
        steps = [Step("scaffold", "Génération des fichiers")]
        if req["documents"]:
            steps.append(Step("sources", "Import du cahier des charges"))
        if opts["install"]:
            steps.append(Step("install", "Installation des dépendances (uv)"))
        if opts.get("develop"):
            steps.append(Step("develop", "Construction de l'application (agent Développeur)"))
            if opts.get("diagnostic"):
                steps.append(Step("diagnostic", "Diagnostic Claude : erreurs et blocages"))
        if opts["gates"]:
            steps.append(Step("gates", "Contrôles qualité : lint, types, tests"))
        if opts["git"]:
            steps.append(Step("forge", "Dépôt Forgejo et premier commit"))
        if opts["azure"]:
            steps.append(Step("azure", "Dépôt Azure DevOps"))
        if opts["deploy"]:
            steps.append(Step("deploy", "Image publiée et application lancée"))
        if opts["publish"]:
            steps.append(Step("publish", "Publication de l'image dans JFrog"))
        if opts["kube"]:
            steps.append(Step("kube", "Déploiement dans Kubernetes"))
        return steps

    def _launch(self, req: dict[str, Any], steps: list[Step]) -> Job:
        values = self.settings.load() if self.settings else {k: dict(v) for k, v in conf.DEFAULTS.items()}
        req = {**req, "settings": values}
        target = str(req_dest(req).resolve()).lower()
        job = Job(uuid.uuid4().hex, steps, name=req["name"], owner=(req.get("owner") or {}).get("login", ""), target=target)
        if any(s.key == "diagnostic" for s in steps):
            job.diag = developer.Diagnostic()
        with self.lock:
            if any(j.status == "running" and j.target == target for j in self.jobs.values()):
                raise RuntimeError(f"« {req['name']} » est déjà en cours de génération : choisissez un autre nom.")
            now = time.time()
            for old in [k for k, j in self.jobs.items() if j.ended and now - j.ended > JOB_KEEP]:
                del self.jobs[old]
            self.jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, req), daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        """Interrompt une génération : le processus en cours est tué, puis tout ce qui a été construit est supprimé."""
        job = self.get(job_id)
        if job is None or job.status != "running" or job.cancel.is_set():
            return job
        job.cancel.set()
        job.write("Interruption demandée : arrêt de l'étape en cours, puis suppression de ce qui a été construit")
        with job.lock:
            procs = list(job.procs)
        for proc in procs:
            kill_tree(proc)
        return job

    def running_for(self, app_id: str) -> Job | None:
        """La tâche en cours sur cette application, s'il y en a une."""
        with self.lock:
            return next((j for j in self.jobs.values() if j.status == "running" and (j.app or {}).get("id") == app_id), None)

    def visible(self, user: auth.User | None, server: bool) -> list[Job]:
        """Tâches en cours ou récentes : toutes sur le poste ; les siennes (toutes pour un administrateur) sur le serveur."""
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
            except Exception as exc:  # noqa: BLE001 - toute erreur est montrée à l'utilisateur
                if job.cancel.is_set():
                    break
                step.status, step.detail = "fail", str(exc)
                job.write(f"Erreur : {exc}")
            if job.cancel.is_set():
                break
            if index == 0 and step.status == "fail":
                for rest in job.steps[1:]:
                    rest.status, rest.detail = "skip", "Génération impossible"
                job.error = step.detail
                break
        if job.cancel.is_set():
            self._abort(job, dest)
            return
        statuses = {s.status for s in job.steps}
        with job.lock:
            if job.steps[0].status == "fail":
                job.status = "fail"
            else:
                job.status = "warn" if statuses & {"fail", "warn"} else "ok"

    def _save_diagnostic(self, job: Job, dest: Path | None) -> Path | None:
        """Rapport du diagnostic Claude : dans le dossier du Studio (conservé même si l'application est supprimée)
        et, si elle existe encore, dans .harness/reports de l'application."""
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
        job.write(f"Rapport : {report}")
        blocking = job.diag.blocking()
        step.status = "warn" if blocking else "ok"
        step.detail = job.diag.summary().capitalize() + (" : blocage probable au niveau de l'institution" if blocking else "")

    def _abort(self, job: Job, dest: Path) -> None:
        """Après une interruption : supprime ce que la génération a construit (code, git, conteneurs, image, dépôt)."""
        for step in job.steps:
            if step.status in {"pending", "running"}:
                step.status, step.detail = "skip", "Interrompu"
        with job.lock:
            job.current = "cleanup"
        job.write("— Suppression de ce qui a été construit")
        if job.diag and not job.diag_file:  # le rapport survit à la suppression de l'application
            job.write(f"Diagnostic Claude enregistré : {self._save_diagnostic(job, None)}")
        with job.lock:
            app = dict(job.app) if job.app else None
        items: list[dict[str, str]] = []
        if app and self.purge:
            items = self.purge(app)
        elif (dest / ".harness").is_dir() and not inside_studio(dest):  # généré mais pas encore dans la liste
            _rmtree(dest)
            items = [{"key": "folder", "label": f"Dossier {dest}", "status": "ok" if not dest.exists() else "fail", "detail": ""}]
        for item in items:
            job.write(f"[{item['status']}] {item['label']}" + (f" : {item['detail']}" if item.get("detail") else ""))
        left = [i["label"] for i in items if i["status"] in {"fail", "manual"}]
        with job.lock:
            job.status, job.app, job.deployed = "cancelled", None, None
            job.error = "Génération interrompue" + (
                f" ; à supprimer à la main : {', '.join(left)}" if left else " : tout ce qui avait été construit est supprimé"
            )
        job.write(job.error)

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
            )
            job.write(f"Nom technique : {req_tech(req)}")
            job.write(f"Nom Docker : {docker_name(app_slug(dest), req['docker_prefix'])}")
            job.write(f"Application générée : {dest} ({len(files)} fichiers)")
            if req.get("brief"):
                history = [brief_entry(req["brief"], (req.get("owner") or {}).get("name", ""), 1)]
                req["brief_history"] = history  # repris tel quel dans le registre (_register)
                files = [*files, *write_brief(dest, history)]
                job.write(f"Description de l'application enregistrée : {BRIEF_FILE.as_posix()}")
            azure = req["settings"]["azure"]
            if self.platform and req["options"]["azure"] and azure["enabled"] and azure["pipeline"]:
                (dest / azdo.PIPELINE_FILE).write_text(azdo.PIPELINE_YAML, encoding="utf-8", newline="\n")
                files = [*files, dest / azdo.PIPELINE_FILE]
                job.write(f"Pipeline Azure DevOps ajouté : {azdo.PIPELINE_FILE}")
            step.status, step.detail = "ok", f"{len(files)} fichiers créés"
            self._register(job, req, dest)
        elif step.key == "sources":
            results = extract_doc.import_sources(dest, [Path(p) for p in req["documents"]])
            for r in results:
                job.write(f"[{r.status}] {r.source} ({r.kind}, {r.words} mots) : {r.title}" + (f" ({r.note})" if r.note else ""))
            words = sum(r.words for r in results)
            to_read = sum(r.status != "ok" for r in results)
            step.status = "ok"
            step.detail = f"{len(results)} document(s), {words:,} mots extraits".replace(f"{words:,}", f"{words:,}".replace(",", "'"))
            if to_read:
                step.detail += f" ; {to_read} à lire par l'agent (image ou PDF scanné)"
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
        elif step.key == "deploy" and ctx.get("unbuilt"):
            step.status, step.detail = "skip", "L'agent Développeur n'a rien construit : le modèle vide n'est pas déployé"
        elif step.key == "deploy" and self.platform:
            self._server_deploy(job, step, req, dest, ctx)
        elif step.key == "deploy":
            if not ctx["installed"]:
                step.status, step.detail = "skip", "Nécessite l'installation des dépendances (uv.lock)"
                return
            report = deployer.deploy(dest, 8000, log=job.write)
            for line in deployer.format_deploy(report).splitlines():
                job.write(line)
            passed = sum(c.ok for c in report.checks)
            if report.ok:
                step.status, step.detail = "ok", f"En ligne sur {report.url} : {passed}/{len(report.checks)} contrôles réussis"
            else:
                step.status, step.detail = "warn", report.error or "Déploiement incomplet"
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
                step.status, step.detail = "skip", "uv n'est pas installé"
            elif stream(job, ["uv", "sync"], dest, 900) == 0:
                ctx["installed"] = True
                step.status, step.detail = "ok", "Environnement .venv prêt"
            else:
                step.status, step.detail = "fail", "uv sync a échoué : voir le journal"
        elif step.key == "gates" and not ctx["installed"]:
            step.status, step.detail = "skip", "Nécessite l'installation des dépendances"
        else:
            job.write("$ run_gates --level standard")
            report = run_gates(dest, "standard")
            for line in format_report(report).splitlines():
                job.write(line)
            ran = [r for r in report.results if not r.skipped]
            if not ran:
                reason = next((r.output.strip() for r in report.results if r.skipped and r.output.strip()), "")
                step.status = "skip"
                step.detail = (reason.splitlines()[0][:160] if reason else "") or "Aucun contrôle exécuté"
            else:
                step.status = "ok" if report.ok else "warn"
                step.detail = f"{sum(r.ok for r in ran)}/{len(ran)} contrôles réussis"

    def _forge(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        assert self.platform is not None
        repo = self.platform.create_repo(app_slug(dest), req["description"] or req["name"])
        job.write(f"Dépôt créé : {repo}")
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        if self.platform.push(dest, app_slug(dest), f"Initialisation de {req['name']} ({STUDIO_NAME})", job.write, author):
            step.status, step.detail = "ok", f"Code poussé dans {repo}"
            self._update_app(job, repo=repo, clone=f"{repo}.git")
        else:
            step.status, step.detail = "warn", "Push vers Forgejo refusé : voir le journal"

    def _azure(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        """Mode serveur : dépôt Azure DevOps (même commit que Forgejo) et, si demandé, son pipeline YAML."""
        azure = req["settings"]["azure"]
        pat = azdo.read_pat(self.settings.file.parent) if self.settings else ""
        if not (self.platform and azure["enabled"] and pat):
            step.status, step.detail = "skip", "Connexion Azure DevOps désactivée (Administration > Connexions)"
            return
        client = azdo.AzureDevOps(azure["url"], azure["project"], pat)
        repo = client.create_repo(app_slug(dest))
        job.write(f"Dépôt Azure DevOps créé : {repo['web']}")
        owner = req.get("owner") or {}
        author = (owner["name"], owner["email"]) if owner else None
        message = f"Initialisation de {req['name']} ({STUDIO_NAME})"
        if not forge.commit(dest, message, job.write, author, f"{self.platform.config.user}@unfabric.local"):
            step.status, step.detail = "warn", "Commit initial impossible : voir le journal"
            return
        push = ["git", "push", "-q", repo["remote"], "HEAD:main"]
        if forge.run(push, job.write, cwd=dest, env=client.git_env(), timeout=300) != 0:
            step.status, step.detail = "warn", f"Dépôt créé ({repo['web']}) mais push refusé : voir le journal"
            self._update_app(job, azure_repo=repo["web"])
            return
        fields = {"azure_repo": repo["web"]}
        step.status, step.detail = "ok", f"Code poussé dans {repo['web']}"
        if azure["pipeline"] and (dest / azdo.PIPELINE_FILE).is_file():
            try:
                fields["azure_pipeline"] = client.create_pipeline(repo["id"], app_slug(dest))
                step.detail += " ; pipeline créé"
            except azdo.AzureError as exc:
                job.write(str(exc))
                step.status, step.detail = "warn", f"Code poussé dans {repo['web']}, mais pipeline non créé : voir le journal"
        self._update_app(job, **fields)

    def _kube(self, job: Job, step: Step, req: dict[str, Any], dest: Path) -> None:
        """Mode serveur : l'image publiée dans JFrog est déployée dans l'espace de noms du cluster."""
        cluster = req["settings"]["kube"]
        home = self.settings.file.parent if self.settings else None
        token = kube.read_token(home) if home else ""
        if not (self.platform and cluster["enabled"] and token):
            step.status, step.detail = "skip", "Connexion Kubernetes désactivée (Administration > Connexions)"
            return
        with job.lock:
            image = str((job.app or {}).get("published") or "")
        if not image:
            step.status, step.detail = "skip", "Nécessite l'image publiée dans JFrog (option « Publier l'image »)"
            return
        assert home is not None
        client = kube.Kubernetes(cluster["url"], cluster["namespace"], token, kube.read_ca(home))
        name = docker_name(app_slug(dest), req["docker_prefix"])
        url = client.deploy(name, image, kube_target(cluster), job.write)
        self._update_app(job, kube_url=url, kube_namespace=cluster["namespace"])
        job.write(f"Attente du démarrage de {cluster['namespace']}/{name}…")
        if client.wait_ready(name):
            step.status, step.detail = "ok", f"En ligne dans Kubernetes : {url} ({cluster['namespace']}/{name})"
        else:
            step.status, step.detail = "warn", f"Objets appliqués ({cluster['namespace']}/{name}) mais pod non prêt après 3 min"

    def _server_deploy(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        assert self.platform is not None
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Nécessite l'installation des dépendances (uv.lock)"
            return
        name = docker_name(app_slug(dest), req["docker_prefix"])
        image = self.platform.build_and_push(dest, name, conf.app_version(dest), job.write)
        if not image:
            step.status, step.detail = "warn", "Construction ou publication de l'image refusée : voir le journal"
            return
        self._update_app(job, container=name, image=image)
        if not self.platform.deploy_app(dest, name, app_slug(dest), image, job.write):
            step.status, step.detail = "warn", f"Image publiée ({image}) mais application non démarrée : voir le journal"
            return
        # Test à travers Caddy, comme un utilisateur : le Studio n'est pas sur le réseau des applications.
        proxy, host = self.platform.config.proxy_url, f"{app_slug(dest)}.{self.platform.config.apps_domain}"
        if not deployer.wait_healthy(proxy, 120, host):
            step.status, step.detail = "warn", f"Image publiée ({image}) mais l'application ne répond pas sur /health"
            return
        checks = deployer.smoke(proxy, host)
        for c in checks:
            job.write(f"  {'OK  ' if c.ok else 'FAIL'} {c.name:<36} {c.status or '-':>4} {c.ms:>5} ms {c.detail}")
        url = self.platform.config.app_url(app_slug(dest))  # adresse courte : <nom>.<domaine>, sans le préfixe Docker
        passed = sum(c.ok for c in checks)
        step.status = "ok" if passed == len(checks) else "warn"
        step.detail = f"En ligne sur {url} : {passed}/{len(checks)} contrôles réussis ; image {image}"
        with job.lock:
            job.deployed = url

    def _server_publish(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        """Mode serveur : l'image (déjà construite pour Forgejo, sinon construite ici) est aussi publiée dans JFrog."""
        jfrog = req["settings"]["jfrog"]
        if not jfrog["enabled"]:
            step.status, step.detail = "skip", "Connexion JFrog désactivée (Administration > Connexions)"
            return
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Nécessite l'installation des dépendances (uv.lock)"
            return
        name = docker_name(app_slug(dest), req["docker_prefix"])
        with job.lock:
            source = str((job.app or {}).get("image") or "")
        if not source:
            source = f"{name}:dev"
            if stream(job, ["docker", "build", "-q", "-t", source, "."], dest, 1800) != 0:
                step.status, step.detail = "warn", "Construction de l'image impossible : voir le journal"
                return
        pushed = []
        for tag in dict.fromkeys((conf.app_version(dest), "latest")):
            ref = conf.image_ref(jfrog, name, tag)
            if stream(job, ["docker", "tag", source, ref], dest, 60) != 0 or stream(job, ["docker", "push", ref], dest, 900) != 0:
                step.status, step.detail = "warn", f"Publication de {ref} refusée (connexion JFrog ?) : voir le journal"
                return
            pushed.append(ref)
        self._update_app(job, published=pushed[0])
        step.status, step.detail = "ok", "Image publiée dans JFrog : " + ", ".join(pushed)

    def _develop(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        """Claude Code construit l'application décrite ; le Studio vérifie (uv sync, contrôles qualité) et renvoie
        les erreurs à la même session, jusqu'au nombre de tours et au budget prévus."""
        if not (req.get("brief") or req["documents"]):
            step.status, step.detail = "skip", "Rien à construire : décrivez l'application (étape 1) ou joignez un document"
            return
        state = developer.status(self.platform is not None)
        if not state["ready"]:
            step.status, step.detail = "skip", state["why"]
            if job.diag:
                job.diag.add(developer.classify(state["why"]) or "autre", "Studio", f"agent indisponible : {state['why']}")
            return
        settings = developer.Settings.from_env()
        spent, session, prompt, rounds = 0.0, None, developer.build_prompt(req["name"]), 0
        verdict, error = "non vérifié", ""
        while rounds < settings.rounds:
            remaining = settings.budget - spent
            if remaining < 0.5:
                error = "limite de l'agent atteinte"
                break
            rounds += 1
            job.write(f"— Tour {rounds} sur {settings.rounds} de l'agent Développeur")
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
                step.status, step.detail = "fail", f"Agent Développeur indisponible : {result.error}"
                return
            if not result.changed and rounds == 1:  # rien d'écrit : ne pas présenter le modèle comme l'application
                ctx["unbuilt"] = True
                self._update_app(job, agent={"rounds": rounds, "cost": round(spent, 2), "ok": False})
                step.status, step.detail = "fail", f"Application non construite : {result.error}"
                return
            failures = self._verify_build(job, dest, ctx)
            if failures is None:
                verdict, error = "contrôles verts", "" if result.ok else result.error
                break
            verdict, error = "contrôles en échec", result.error
            if not result.ok:
                break
            prompt = developer.fix_prompt(failures)
        built = {"brief_built": req["brief_history"][-1]["version"]} if verdict == "contrôles verts" and req.get("brief_history") else {}
        self._update_app(job, agent={"rounds": rounds, "cost": round(spent, 2), "ok": verdict == "contrôles verts"}, **built)
        step.status = "ok" if verdict == "contrôles verts" and not error else "warn"
        step.detail = f"Application construite en {rounds} tour{'s' if rounds > 1 else ''} : {verdict}"
        if error:
            step.detail += f" ({error})"

    def _verify_build(self, job: Job, dest: Path, ctx: dict[str, bool]) -> str | None:
        """Après l'agent : dépendances à jour puis contrôles. None si tout est vert (ou invérifiable sans uv)."""
        if not shutil.which("uv"):
            job.write("uv absent : contrôles non lancés")
            return None
        output: list[str] = []
        if stream(job, ["uv", "sync"], dest, 900, collect=output) != 0:
            ctx["installed"] = False
            return "uv sync échoue (dépendances de pyproject.toml) :\n" + "".join(output[-80:])
        ctx["installed"] = True
        job.write("$ run_gates --level standard")
        report = run_gates(dest, "standard")
        for line in format_report(report).splitlines():
            job.write(line)
        if report.ok:
            return None
        return "\n\n".join(f"## {r.name} : {r.cmd}\n{r.output.strip()[-3000:]}" for r in report.results if not r.ok and not r.skipped)

    def _update_app(self, job: Job, **fields: Any) -> None:
        with job.lock:
            if job.app is None:
                return
            job.app = {**job.app, **fields}
            app = job.app
        self.registry.add(app)

    def _git(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        git = req["settings"]["git"] if req["settings"]["git"]["enabled"] else {**conf.DEFAULTS["git"]}
        branch = git["default_branch"] or "main"
        if not shutil.which("git"):
            step.status, step.detail = "skip", "Git n'est pas installé"
            return
        if stream(job, ["git", "init", "-q", "-b", branch], dest, 60) != 0:
            step.status, step.detail = "warn", "git init a échoué : voir le journal"
            return
        ctx["git"] = True
        done = [f"branche {branch}"]
        for key, value in (("user.name", git["user_name"]), ("user.email", git["user_email"])):
            if value and stream(job, ["git", "config", key, value], dest, 30) == 0:
                done.append(f"{key} configuré")
        if git["remote_template"]:
            url = conf.remote_url(git["remote_template"], app_slug(dest))
            if stream(job, ["git", "remote", "add", "origin", url], dest, 30) == 0:
                done.append(f"origin : {url}")
        step.status, step.detail = "ok", "Dépôt initialisé (" + ", ".join(done) + ")"

    def _push(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        if not ctx["git"]:
            step.status, step.detail = "skip", "Nécessite le dépôt Git"
            return
        branch = req["settings"]["git"]["default_branch"] or "main"
        message = f"Initialisation de {req['name']} ({STUDIO_NAME})"
        if stream(job, ["git", "add", "-A"], dest, 120) != 0 or stream(job, ["git", "commit", "-q", "-m", message], dest, 120) != 0:
            step.status, step.detail = "warn", "Commit impossible (identité Git ?) : voir le journal"
        elif stream(job, ["git", "push", "-u", "origin", branch], dest, 300) != 0:
            step.status, step.detail = "warn", "Push refusé (dépôt distant absent ou identifiants) : voir le journal"
        else:
            step.status, step.detail = "ok", f"Branche {branch} poussée vers origin"

    def _publish(self, job: Job, step: Step, req: dict[str, Any], dest: Path, ctx: dict[str, bool]) -> None:
        jfrog = req["settings"]["jfrog"]
        if not jfrog["enabled"]:
            step.status, step.detail = "skip", "JFrog n'est pas configuré (Administration)"
            return
        if not shutil.which("docker"):
            step.status, step.detail = "skip", "Docker n'est pas installé"
            return
        if not ctx["installed"]:
            step.status, step.detail = "skip", "Nécessite l'installation des dépendances (uv.lock)"
            return
        name = docker_name(app_slug(dest), req["docker_prefix"])
        if not ctx["image"] and deployer.compose(dest, ["build"], job.write) != 0:
            step.status, step.detail = "warn", "Construction de l'image impossible : voir le journal"
            return
        version = conf.app_version(dest)
        pushed = []
        for tag in dict.fromkeys((version, "latest")):
            ref = conf.image_ref(jfrog, name, tag)
            if stream(job, ["docker", "tag", f"{name}:dev", ref], dest, 60) != 0 or stream(job, ["docker", "push", ref], dest, 900) != 0:
                step.status = "warn"
                step.detail = f"Publication de {ref} refusée (connexion JFrog ?) : voir le journal"
                return
            pushed.append(ref)
        step.status, step.detail = "ok", "Image publiée : " + ", ".join(pushed)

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


# --------------------------------------------------------------------------- lancement des apps


class Runner:
    """Lance les applications générées (uv run uvicorn) sur un port libre."""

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
            raise RuntimeError("uv n'est pas installé : impossible de lancer l'application.")
        root = Path(app["path"])
        if not (root / "pyproject.toml").exists():
            raise RuntimeError("Le dossier de l'application est introuvable.")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (root / ".harness").mkdir(exist_ok=True)
        with (root / ".harness" / "studio-run.log").open("wb") as log:
            proc = subprocess.Popen(  # noqa: S603 - exécutable résolu, package validé à la création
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
                raise RuntimeError("L'application s'est arrêtée au démarrage : voir .harness/studio-run.log.")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:  # noqa: S310
                    if resp.status == 200:
                        return f"http://127.0.0.1:{port}/"
            except OSError:
                time.sleep(0.5)
        self.stop(app["id"])
        raise RuntimeError("L'application n'a pas répondu à temps : voir .harness/studio-run.log.")

    def stop(self, app_id: str) -> None:
        with self.lock:
            entry = self.procs.pop(app_id, None)
        if entry and entry[0].poll() is None:
            if sys.platform == "win32":
                # terminate() n'arrête que uv : uvicorn et ses processus Python resteraient en vie (port et fichiers pris)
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


# --------------------------------------------------------------------------- suppression d'une application


def _rmtree(path: Path) -> None:
    """Supprime un dossier, y compris les fichiers en lecture seule de .git (Windows)."""

    def retry(func: Callable[..., Any], target: str, _exc: BaseException) -> None:
        os.chmod(target, 0o700)
        func(target)

    shutil.rmtree(path, onexc=retry)


def app_folder(app: dict[str, Any]) -> Path | None:
    """Dossier de l'application s'il existe et a bien été créé par le Studio (présence de .harness)."""
    path = Path(str(app.get("path") or "")).expanduser()
    if not path.is_absolute() or not path.is_dir():
        return None
    path = path.resolve()
    studio = PLUGIN_ROOT.resolve()
    if path in (studio, *studio.parents) or len(path.parts) < 3 or not (path / HARNESS_DIR).is_dir():
        raise RuntimeError(f"Dossier non supprimé par sécurité : {path} (pas un dossier d'application du Studio).")
    return path


def docker_project(app: dict[str, Any], platform: forge.Forge | None) -> str | None:
    """Projet Docker de l'application : son conteneur sur le serveur, le projet Compose de son dossier sur le poste."""
    if platform:
        return str(app["container"]) if app.get("container") else None
    path = Path(str(app.get("path") or ""))
    return deployer.project_name(path) if path.is_absolute() and (path / HARNESS_DIR).is_dir() else None


def purge_plan(app: dict[str, Any], platform: forge.Forge | None, others: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    """Ce que la suppression retire (status « todo »), ce qu'elle laisse (« skip ») et ce qui reste à retirer à la
    main (« manual »). Les conteneurs partagés avec une autre application de la liste (même nom) ne sont pas touchés."""
    items: list[dict[str, str]] = []
    folder = app_folder(app)
    project = docker_project(app, platform)
    if project:
        label = f"Conteneurs, volumes, réseau et image Docker ({project})"
        owner = next((o for o in others or [] if o["id"] != app["id"] and docker_project(o, platform) == project), None)
        if owner:
            items.append({"key": "docker", "status": "skip", "label": label, "detail": f"conservés : utilisés aussi par « {owner['name']} » ({owner.get('path', '')})"})
        else:
            items.append({"key": "docker", "status": "todo", "label": label})
    if folder is not None:
        items.append({"key": "folder", "status": "todo", "label": f"Dossier du code et son dépôt git local ({folder})"})
    if platform and app.get("repo"):
        items.append({"key": "repo", "status": "todo", "label": f"Dépôt git du Studio ({app['repo']})"})
    for key, label in (("azure_repo", "Dépôt Azure DevOps"), ("published", "Image dans JFrog"), ("kube_url", "Déploiement Kubernetes")):
        if app.get(key):
            items.append({"key": key, "status": "manual", "label": f"{label} : à supprimer dans l'outil ({app[key]})"})
    items.append({"key": "registry", "status": "todo", "label": "L'application dans la liste du Studio"})
    return items


def purge_app(app: dict[str, Any], studio: Studio) -> list[dict[str, str]]:
    """Supprime l'application et ses traces, dans l'ordre : processus, Docker, dossier, dépôt du Studio, liste.
    Une étape en échec n'arrête pas les suivantes, sauf le dossier : sans lui, l'application reste dans la liste."""
    platform, items = studio.platform, purge_plan(app, studio.platform, studio.registry.all())
    studio.runner.stop(app["id"])
    folder = app_folder(app)
    for item in items:
        if item["status"] != "todo":
            continue
        try:
            if item["key"] == "docker" and platform:
                ok = platform.remove_app(str(app["container"]), app.get("image"))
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
            else:  # registry : seulement si le code a bien disparu
                if any(i["key"] == "folder" and i["status"] != "ok" for i in items):
                    item["status"], item["detail"] = "skip", "conservée tant que le dossier existe"
                    continue
                studio.registry.forget(app["id"])
                ok = True
            item["status"] = "ok" if ok else "fail"
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            item["status"], item["detail"] = "fail", str(exc)[:300]
    return items


# --------------------------------------------------------------------------- espace disque et usage

SIZE_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4}
SIZE_TEXT = re.compile(r"^\s*([\d.]+)\s*([kKMGT]?B)\s*$")


def parse_size(text: str) -> int:
    """Taille affichée par Docker (« 237MB », « 59.52kB », « 0B ») en octets."""
    match = SIZE_TEXT.match(str(text or ""))
    if not match:
        return 0
    return int(float(match.group(1)) * SIZE_UNITS[match.group(2).upper()])


def folder_sizes(root: Path) -> dict[str, int]:
    """Taille du dossier d'une application : code, historique git, environnement Python (.venv), autres dépendances."""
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
    """Images, conteneurs et volumes Docker avec leur taille (docker system df -v) ; None si Docker ne répond pas."""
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
    """Ce qui, dans Docker, appartient à l'application : images, conteneurs et volumes de son projet Compose."""
    found: dict[str, list[dict[str, Any]]] = {"images": [], "containers": [], "volumes": []}
    if not project:
        return found
    for box in usage.get("Containers") or []:
        labels = _labels(box.get("Labels", ""))
        names = str(box.get("Names") or "")
        if labels.get("com.docker.compose.project") == project or names == project:
            found["containers"].append({"name": names, "state": str(box.get("State") or ""), "size": parse_size(str(box.get("Size", "")).split(" ")[0])})
    # ses images : celle de son projet (image: <projet>:dev), celle publiée (serveur) et celles de ses conteneurs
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
    """Pour chaque application : accès au code, taille de chaque élément (code, git, .venv, images, volumes),
    nombre d'utilisations. « freeable » : l'espace que la suppression de l'application libère."""
    usage = docker_usage()
    apps: list[dict[str, Any]] = []
    for app in studio.registry.all():
        if studio.auth and not can_manage(app, user):  # serveur : ses applications (toutes pour un administrateur)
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


def open_path(path: Path, target: str) -> None:
    if not path.is_dir():
        raise RuntimeError("Le dossier de l'application est introuvable.")
    if target == "code":
        code = shutil.which("code")
        if not code:
            raise RuntimeError("VS Code (commande « code ») n'est pas installé.")
        if not SAFE_PATH.match(str(path)):
            raise RuntimeError("Chemin non pris en charge pour VS Code : ouvrez le dossier manuellement.")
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
    """Description de l'application : texte Markdown libre, fins de ligne normalisées."""
    if not isinstance(text, str):
        raise BadRequest("Description invalide.")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_BRIEF:
        raise BadRequest(f"La description fait {MAX_BRIEF:,} caractères au maximum.".replace(",", "'"))
    return text


def tagline_from(brief: str) -> str:
    """Accroche déduite de la description : sa première ligne utile, sans Markdown, 240 caractères au plus."""
    for line in brief.splitlines():
        text = " ".join(MD_INLINE.sub("", MD_PREFIX.sub("", line)).split())
        if text:
            return text if len(text) <= 240 else text[:239].rsplit(" ", 1)[0] + "…"
    return ""


# Une description = un texte de base (la version d'origine, ou une révision complète) + les demandes faites depuis,
# dans l'ordre. Les anciennes versions, sans type, étaient des textes complets : ce sont des révisions.
BRIEF_KINDS = {
    "origine": "Version d'origine",
    "ajout": "Ajout",
    "suppression": "Suppression",
    "correction": "Correction",
    "amelioration": "Amélioration",
    "revision": "Révision complète",
}
BRIEF_BASES = {"origine", "revision"}
BRIEF_TEMPLATES_DIR = STATIC_DIR.parent / "brief_templates"


def brief_kind(entry: dict[str, Any]) -> str:
    kind = entry.get("kind")
    return kind if kind in BRIEF_KINDS else ("origine" if entry.get("version") == 1 else "revision")


def brief_entry(text: str, author: str, version: int, kind: str = "origine") -> dict[str, Any]:
    return {"version": version, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "author": author, "kind": kind, "text": text}


def brief_parts(history: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Texte de base en cours et demandes faites depuis (dans l'ordre)."""
    base_at = max((i for i, e in enumerate(history) if brief_kind(e) in BRIEF_BASES), default=None)
    if base_at is None:
        return None, list(history)
    return history[base_at], history[base_at + 1 :]


def consolidate_brief(history: list[dict[str, Any]]) -> str:
    """Description adaptée : la base, puis chaque demande d'évolution, numérotée et typée."""
    base, changes = brief_parts(history)
    parts = [base["text"]] if base else []
    if changes:
        parts.append("## Demandes d'évolution\n\nDans l'ordre ; en cas de contradiction, la plus récente l'emporte.")
        for entry in changes:
            who = f", {entry['author']}" if entry.get("author") else ""
            label = BRIEF_KINDS[brief_kind(entry)]
            parts.append(f"### Demande {entry['version']} · {label} ({entry['at'][:10]}{who})\n\n{entry['text']}")
    return "\n\n".join(parts)


def app_sources(dest: Path) -> list[Path]:
    """Extractions Markdown des documents importés dans l'application (.harness/specs/sources/*.md, sans l'index)."""
    folder = dest / extract_doc.SOURCES_DIR
    return sorted(p for p in folder.glob("*.md") if p.name != "INDEX.md") if folder.is_dir() else []


def brief_templates() -> list[dict[str, str]]:
    """Modèles de description proposés à la création (studio/brief_templates/*.md, titre en première ligne)."""
    out = []
    for path in sorted(BRIEF_TEMPLATES_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
        title, _, body = text.partition("\n")
        out.append({"id": path.stem, "title": title.lstrip("# ").strip(), "text": body.strip()})
    return sorted(out, key=lambda t: t["id"] == "vierge")


def write_brief(dest: Path, history: list[dict[str, Any]]) -> list[Path]:
    """Écrit la description adaptée et son historique dans le dépôt de l'application (lus par les agents)."""
    current = history[-1]
    base, changes = brief_parts(history)
    files = [dest / BRIEF_FILE, dest / BRIEF_HISTORY_FILE]
    files[0].parent.mkdir(parents=True, exist_ok=True)
    origin = f"version {base['version']} du {base['at'][:10]}" if base else "aucune"
    head = (
        f"<!-- Description de l'application ({STUDIO_NAME}), à jour de la version {current['version']} du "
        f"{current['at'][:10]}. Texte de base : {origin} ; {len(changes)} demande(s) d'évolution depuis. "
        f"Détail et versions précédentes : {BRIEF_HISTORY_FILE.name}. -->\n\n"
    )
    files[0].write_text(head + consolidate_brief(history) + "\n", encoding="utf-8", newline="\n")
    parts = [
        "# Historique de la description\n",
        "Du plus récent au plus ancien. La version d'origine et les révisions complètes sont des textes complets ;"
        " les autres entrées sont des demandes (ajout, suppression, correction, amélioration) qui s'y ajoutent.\n",
    ]
    for entry in reversed(history):
        who = f" par {entry['author']}" if entry.get("author") else ""
        label = BRIEF_KINDS[brief_kind(entry)]
        parts.append(f"\n## Version {entry['version']} · {label} · {entry['at'].replace('T', ' à ')}{who}\n\n{entry['text']}\n")
    files[1].write_text("".join(parts), encoding="utf-8", newline="\n")
    return files


def validate_create(
    body: Any,
    uploads: dict[str, dict[str, Any]] | None = None,
    default_prefix: str | None = None,
    trigram: str = "",
) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise BadRequest("Requête invalide.")
    documents = body.get("documents") or []
    if not isinstance(documents, list) or any(not isinstance(d, str) or d not in (uploads or {}) for d in documents):
        raise BadRequest("Document inconnu : déposez-le à nouveau.")
    name, parent, folder = body.get("name"), body.get("parent") or "", body.get("folder") or ""
    template = body.get("template", "python-api")
    description = body.get("description") or ""
    accent = body.get("accent", "petrole")
    options = body.get("options") or {}
    prefix = body.get("docker_prefix", default_docker_prefix() if default_prefix is None else default_prefix)
    if not isinstance(name, str) or not isinstance(parent, str) or not isinstance(folder, str) or not (parent or folder):
        raise BadRequest("Nom et dossier de l'application sont obligatoires.")
    if template not in scaffold.available_templates():
        raise BadRequest("Modèle inconnu.")
    if accent not in scaffold.ACCENTS:
        raise BadRequest("Couleur du bandeau inconnue.")
    if not isinstance(description, str) or len(description) > 240:
        raise BadRequest("L'accroche fait 240 caractères au maximum.")
    brief = clean_brief(body.get("brief") or "")
    if not description.strip() and brief:
        description = tagline_from(brief)
    if not isinstance(options, dict) or not all(isinstance(v, bool) for v in options.values()):
        raise BadRequest("Options invalides.")
    try:
        prefix = normalize_docker_prefix(prefix if isinstance(prefix, str) else "\0")
    except ValueError as exc:
        raise BadRequest("Préfixe Docker invalide : lettres minuscules, chiffres et tirets, 20 caractères au maximum.") from exc
    check = check_target(name, parent, folder, trigram)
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
    """Propose un nom d'application et une accroche à partir d'un cahier des charges."""
    name = TITLE_PREFIX.sub("", result.title).strip(" .:–—-")
    name = name[:1].upper() + name[1:] if name else ""
    paragraphs = [" ".join(b.split()) for b in re.split(r"\n\s*\n", result.text)]
    candidates = [p for p in paragraphs if len(p) >= 60 and not p.startswith(("#", "|", "-", "*", "<!--"))]
    purpose = re.compile(r"\b(doit permettre|permet(tre)?|vise|objectif|a pour but)\b", re.I)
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
        self.parent_fixed = parent_fixed  # --parent explicite : prioritaire sur le réglage administrateur
        self.settings = conf.Settings(home or harness_home())
        self.registry = Registry(home or harness_home())
        self.server_config = forge.ServerConfig.from_env()
        self.platform = forge.Forge(self.server_config) if self.server_config else None
        self.auth = auth.Auth(self.platform, self.platform.config.oauth_file) if self.platform else None
        self.creator = Creator(self.registry, self.settings, self.platform)
        self.creator.purge = lambda app: purge_app(app, self)
        self.runner = Runner()
        self.upload_dir = (home or harness_home()) / "uploads" / secrets.token_hex(8)
        self.export_dir = (home or harness_home()) / "exports"  # exports/<id de l'application>/<nom>-<date>[.zip]
        self.uploads: dict[str, dict[str, Any]] = {}
        self.upload_lock = threading.Lock()
        self.brief_lock = threading.Lock()  # une version de description à la fois (historique cohérent)
        self.assist_slots = threading.BoundedSemaphore(2)  # agent Rédacteur : deux propositions en parallèle au plus

    @property
    def default_parent(self) -> Path:
        configured = self.settings.load()["general"]["default_parent"]
        if not self.parent_fixed and configured and Path(configured).expanduser().is_dir():
            return safe_parent(Path(configured).expanduser())
        return safe_parent(self._default_parent)

    def apps(self, user: auth.User | None = None) -> list[dict[str, Any]]:
        if self.platform:
            apps = [{**self._server_app(app), "can_manage": can_manage(app, user)} for app in self.registry.all()]
        else:
            apps = [
                {**app, "exists": Path(app["path"]).is_dir(), "url": self.runner.url(app["id"]), "deployed": deployed_url(app)}
                for app in self.registry.all()
            ]
        for app in apps:  # l'historique complet se lit avec GET /api/apps/<id>/brief
            app["brief_versions"] = len(app.pop("brief_history", None) or [])
        return apps

    def assist_brief(self, body: dict[str, Any], user: auth.User | None = None) -> dict[str, Any]:
        """Agent Rédacteur (skill description-besoin) : propose un texte ; rien n'est enregistré sans l'auteur.
        Contexte possible : documents déposés (spécifications, cahier des charges…) et sources de l'application."""
        task, text, context = body.get("task"), body.get("text", ""), body.get("context", "")
        if task not in developer.ASSIST_TASKS:
            raise BadRequest("Tâche inconnue pour l'agent Rédacteur.")
        text = clean_brief(text)
        context = context[: 3 * MAX_BRIEF] if isinstance(context, str) else ""  # description adaptée : jusqu'à 3 × 12 000
        documents, skipped = self.reference_documents(body, user)
        if not text and not documents:
            raise BadRequest("Écrivez quelques lignes ou joignez un document : l'agent Rédacteur part de là.")
        state = developer.status(self.platform is not None)
        if not state["ready"]:
            raise BadRequest(f"Agent Rédacteur indisponible : {state['why']}", HTTPStatus.SERVICE_UNAVAILABLE)
        if not self.assist_slots.acquire(blocking=False):
            raise BadRequest("L'agent Rédacteur est déjà occupé : réessayez dans un instant.", HTTPStatus.TOO_MANY_REQUESTS)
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
        """Textes des documents de référence : dépôts de la session (ids) et, si demandé, sources de l'application."""
        ids, app_id = body.get("documents") or [], body.get("app")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise BadRequest("Documents invalides.")
        files: list[Path] = []
        for upload_id in dict.fromkeys(ids):
            info = self.uploads.get(upload_id)
            if info is None:
                raise BadRequest("Document inconnu : déposez-le à nouveau.")
            files.append(Path(info["path"]))
        documents: list[tuple[str, str]] = []
        skipped: list[str] = []
        for path in files:
            text = extract_doc.extract(path).text
            if text.strip():
                documents.append((path.name, text))
            else:  # image, PDF scanné : rien à lire sans l'original
                skipped.append(path.name)
        if app_id:
            app = self.registry.get(str(app_id))
            if app is None:
                raise BadRequest("Application inconnue.", HTTPStatus.NOT_FOUND)
            if self.platform and not can_manage(app, user):
                raise BadRequest("Seuls son auteur et les administrateurs utilisent les documents de cette application.", HTTPStatus.FORBIDDEN)
            for path in app_sources(Path(app["path"])):
                documents.append((path.name.removesuffix(".md"), path.read_text(encoding="utf-8", errors="replace")))
        return documents, skipped

    def update_brief(self, app: dict[str, Any], text: str, user: auth.User | None, kind: str = "revision") -> dict[str, Any]:
        """Nouvelle entrée de la description (demande d'évolution typée, ou révision complète) : ajoutée à
        l'historique, la description adaptée est réécrite dans le dossier de l'application et, sur le serveur,
        poussée dans son dépôt Forgejo (l'historique Git garde aussi chaque version)."""
        with self.brief_lock:
            return self._update_brief(self.registry.get(app["id"]) or app, text, user, kind)

    def _update_brief(self, app: dict[str, Any], text: str, user: auth.User | None, kind: str) -> dict[str, Any]:
        if kind not in BRIEF_KINDS or kind == "origine":
            raise BadRequest("Type de demande inconnu.")
        history = list(app.get("brief_history") or [])
        if not history:
            kind = "origine"  # première description d'une application créée sans
        last = history[-1] if history else None
        same = (text == app.get("brief", "")) if kind == "revision" else bool(last and last["text"] == text)
        if last and same:
            return {"changed": False, "version": last["version"], "pushed": False}
        if not text:
            raise BadRequest("La description est vide.")
        author = user.name if user else ""
        entry = brief_entry(text, author, (last["version"] if last else 0) + 1, kind)
        history = [*history, entry]
        consolidated = consolidate_brief(history)
        if len(consolidated) > 3 * MAX_BRIEF:
            raise BadRequest("La description adaptée devient trop longue : faites une révision complète qui intègre les demandes.")
        base, _ = brief_parts(history)
        while len(history) > MAX_BRIEF_VERSIONS and history[0] is not base:  # le texte de base en cours reste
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
                message = f"Description de l'application, version {entry['version']} ({STUDIO_NAME})"
                identity = (user.name, user.email) if user else None
                pushed = self.platform.push_update(dest, app["slug"], [BRIEF_FILE, BRIEF_HISTORY_FILE], message, identity)
        return {"changed": True, "version": entry["version"], "pushed": pushed}

    def _server_app(self, app: dict[str, Any]) -> dict[str, Any]:
        assert self.platform is not None
        name = app.get("container")
        running = bool(name) and self.platform.container_state(str(name)) == "running"
        url = self.platform.config.app_url(str(app.get("slug") or name)) if running else None
        return {**app, "exists": Path(app["path"]).is_dir(), "url": url, "deployed": url}

    def add_upload(self, filename: str, data: bytes) -> dict[str, Any]:
        with self.upload_lock:
            if len(self.uploads) >= MAX_UPLOADS:
                raise BadRequest(f"{MAX_UPLOADS} documents au maximum par session.")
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
    """Dossier d'export désigné par le navigateur : uniquement sous le dossier des exports de cette application."""
    base = (studio.export_dir / app["id"]).resolve()
    path = Path(folder).resolve() if folder else base
    if not path.is_relative_to(base) or not path.is_dir():
        raise BadRequest("Dossier d'export inconnu.")
    return path


def can_manage(app: dict[str, Any], user: auth.User | None) -> bool:
    """Mode serveur : seuls la personne qui a créé l'application et les administrateurs la pilotent.
    Les applications sans créateur connu (créées avant l'étape 2) restent ouvertes à toute l'équipe."""
    if user is None:
        return False
    return user.is_admin or not app.get("owner") or app.get("owner") == user.login


def deployed_url(app: dict[str, Any]) -> str | None:
    """URL du dernier déploiement Docker réussi, si l'instance répond encore."""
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
    studio: Studio  # injecté par make_server
    session: auth.Session | None = None  # mode serveur : session de la requête (fixée par token_ok)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature imposée
        if os.environ.get("STUDIO_DEBUG"):
            super().log_message(format, *args)

    # -- réponses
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
        link: tuple[str, str] = ("Se connecter", "/auth/login"),
        cookies: tuple[str, ...] = (),
    ) -> None:
        """Petite page HTML (connexion refusée, déconnexion…), sans script."""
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
        if ctype.startswith("video/"):
            self.send_media(path, ctype)
            return
        self.send_bytes(path.read_bytes(), ctype)

    def send_media(self, path: Path, ctype: str) -> None:
        """Vidéo servie par morceaux, avec prise en charge de Range (206) pour pouvoir avancer dans la lecture."""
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
            pass  # le navigateur interrompt souvent une requête vidéo pour en lancer une autre

    # -- contrôles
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
        if self.studio.auth:  # mode serveur : session ouverte et jeton anti-CSRF de cette session
            self.session = self.current_session()
            sent = self.headers.get("X-Studio-Token", "")
            return self.session is not None and hmac.compare_digest(sent, self.session.csrf)
        return hmac.compare_digest(self.headers.get("X-Studio-Token", ""), self.studio.token)

    def deny_api(self) -> None:
        if self.studio.auth and self.current_session() is None:
            self.send_json({"detail": "Session expirée : reconnectez-vous.", "login": "/auth/login"}, HTTPStatus.UNAUTHORIZED)
        else:
            self.send_problem(HTTPStatus.FORBIDDEN, "Jeton de session manquant ou invalide.")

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
            raise BadRequest("Requête trop volumineuse.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if length and "application/json" not in self.headers.get("Content-Type", ""):
            raise BadRequest("JSON attendu.", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError as exc:
            raise BadRequest("JSON invalide.", HTTPStatus.BAD_REQUEST) from exc

    # -- routes
    def do_GET(self) -> None:  # noqa: N802 - nom imposé par http.server
        if not self.host_ok():
            self.send_problem(HTTPStatus.BAD_REQUEST, "Hôte non autorisé.")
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
            page = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("{{token}}", token)
            self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
        elif path.startswith("/shared/") and path.removeprefix("/shared/") in SHARED_FILES:
            self.send_file(SHARED_FILES[path.removeprefix("/shared/")])
        elif path.startswith("/static/") and self._static(path.removeprefix("/static/")):
            self.send_file(STATIC_DIR / path.removeprefix("/static/"))
        elif path.startswith("/api/"):
            if not self.token_ok():
                self.deny_api()
                return
            self._api_get(path, {k: v[0] for k, v in parse_qs(url.query).items()})
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Introuvable.")

    def _auth_get(self, path: str, query: dict[str, str]) -> None:
        """Connexion avec les comptes Forgejo (mode serveur)."""
        studio_auth = self.studio.auth
        assert studio_auth is not None
        secure = studio_auth.secure_cookies
        clear = auth.cookie(auth.LOGIN_COOKIE, "", max_age=0, secure=secure)
        config = studio_auth.config
        if path == "/auth/login":
            try:
                state, url = studio_auth.begin()
            except auth.AuthError as exc:
                self.send_page(HTTPStatus.SERVICE_UNAVAILABLE, "Connexion impossible", str(exc), ("Réessayer", "/auth/login"))
                return
            self.redirect(url, (auth.cookie(auth.LOGIN_COOKIE, state, max_age=auth.LOGIN_TTL, secure=secure),))
        elif path == "/auth/callback":
            if query.get("error"):
                self.send_page(HTTPStatus.OK, "Connexion annulée", "Forgejo n'a pas autorisé la connexion.", cookies=(clear,))
                return
            try:
                session = studio_auth.finish(query.get("code", ""), query.get("state", ""), self.cookies().get(auth.LOGIN_COOKIE, ""))
            except auth.Denied as exc:
                message = (
                    f"Le compte « {exc.login} » n'a pas accès à {STUDIO_NAME}. Demandez à un responsable DI de vous "
                    f"ajouter à l'équipe « {config.team} » de l'organisation « {config.org} » dans Forgejo."
                )
                self.send_page(HTTPStatus.FORBIDDEN, "Accès non autorisé", message, ("Ouvrir Forgejo", config.forgejo_public_url), (clear,))
            except auth.AuthError as exc:
                self.send_page(HTTPStatus.BAD_REQUEST, "Connexion interrompue", str(exc), ("Recommencer", "/auth/login"), (clear,))
            except RuntimeError as exc:  # Forgejo injoignable pendant le calcul du rôle
                self.send_page(HTTPStatus.BAD_GATEWAY, "Connexion impossible", str(exc), ("Recommencer", "/auth/login"), (clear,))
            else:
                opened = auth.cookie(auth.SESSION_COOKIE, session.id, max_age=auth.SESSION_TTL, secure=secure)
                self.redirect("/", (clear, opened))
        elif path == "/auth/logged-out":
            message = (
                f"Votre session {STUDIO_NAME} est fermée. Votre session Forgejo reste ouverte : sur un poste partagé, "
                "déconnectez-vous aussi de Forgejo."
            )
            self.send_page(HTTPStatus.OK, "Vous êtes déconnecté", message, ("Se reconnecter", "/auth/login"))
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Introuvable.")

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
        elif path == "/api/templates":
            self.send_json(templates())
        elif path == "/api/check":
            parent, folder = query.get("parent", ""), query.get("folder", "")
            if self.studio.platform:  # serveur : dossier imposé
                parent, folder = str(self.studio.default_parent), ""
            self.send_json(check_target(query.get("name", ""), parent, folder, self._trigram()))
        elif path == "/api/apps":
            self.send_json(self.studio.apps(self.session.user if self.session else None))
        elif path == "/api/storage":
            self.send_json(storage_report(self.studio, self.session.user if self.session else None))
        elif path == "/api/admin/users":
            if not (self.studio.platform and self.admin_ok()):
                self.send_problem(HTTPStatus.FORBIDDEN, "Réservé aux administrateurs du Studio (mode serveur).")
                return
            try:
                self.send_json(self.studio.platform.list_users())
            except RuntimeError as exc:
                self.send_problem(HTTPStatus.BAD_GATEWAY, str(exc))
        elif path == "/api/admin/settings":
            if not self.admin_ok():
                self.send_problem(HTTPStatus.UNAUTHORIZED, "Session administrateur requise.")
                return
            self.send_json(self._admin_view())
        elif path == "/api/jobs":
            user = self.session.user if self.session else None
            self.send_json([j.summary() for j in self.studio.creator.visible(user, bool(self.studio.platform))])
        elif (m := JOB_PATH.match(path)) and (job := self.studio.creator.get(m.group(1))):
            user = self.session.user if self.session else None
            if self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
                self.send_problem(HTTPStatus.FORBIDDEN, "Journal réservé à la personne qui a lancé la génération et aux administrateurs.")
            else:
                self.send_json(job.snapshot())
        elif (m := JOB_DIAG_PATH.match(path)) and (job := self.studio.creator.get(m.group(1))) and job.diag:
            user = self.session.user if self.session else None
            if self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
                self.send_problem(HTTPStatus.FORBIDDEN, "Rapport réservé à la personne qui a lancé la génération et aux administrateurs.")
            else:
                self.send_bytes(job.diag.markdown(job.name).encode("utf-8"), "text/markdown; charset=utf-8")
        elif (m := APP_EXPORT_FILE.match(path)) and (app := self.studio.registry.get(m.group(1))):
            self._send_export(app, m.group(2))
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
        elif path == "/api/brief-templates":
            self.send_json(brief_templates())
        else:
            self.send_problem(HTTPStatus.NOT_FOUND, "Introuvable.")

    def _discard_body(self) -> None:
        """Lit et jette le corps d'une requête refusée (sinon le client voit une connexion réinitialisée)."""
        try:
            remaining = min(int(self.headers.get("Content-Length") or 0), MAX_UPLOAD)
        except ValueError:
            return
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)

    def do_POST(self) -> None:  # noqa: N802 - nom imposé par http.server
        if not self.host_ok():
            self._discard_body()
            self.send_problem(HTTPStatus.BAD_REQUEST, "Hôte non autorisé.")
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
            body = self.read_json()
            if path == "/api/admin/users" or USER_ACTION_PATH.match(path):
                self._accounts(path, body if isinstance(body, dict) else {})
            elif path in ADMIN_PATHS:
                self._admin(path, body if isinstance(body, dict) else {})
            elif path == "/api/create":
                if self.studio.platform and isinstance(body, dict):
                    body = {**body, "parent": str(self.studio.default_parent), "folder": ""}  # serveur : dossier imposé
                req = validate_create(
                    body, self.studio.uploads, default_docker_prefix(self.studio.settings.load()), self._trigram()
                )
                if self.session:  # mode serveur : l'application et son premier commit portent le nom de son auteur
                    user = self.session.user
                    req = {**req, "owner": {"login": user.login, "name": user.name, "email": user.email}}
                self.send_json(self.studio.creator.start(req).snapshot(), HTTPStatus.ACCEPTED)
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
                self.send_problem(HTTPStatus.NOT_FOUND, "Introuvable.")
        except BadRequest as exc:
            self.send_problem(exc.status, str(exc))
        except conf.SettingsError as exc:
            self.send_problem(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
        except conf.AdminError as exc:
            self.send_problem(HTTPStatus.UNAUTHORIZED, str(exc))
        except RuntimeError as exc:
            self.send_problem(HTTPStatus.CONFLICT, str(exc))

    # -- administration
    def _accounts(self, path: str, body: dict[str, Any]) -> None:
        """Comptes Forgejo (mode serveur, administrateurs) : création, rôle, mot de passe, activation."""
        platform, studio_auth = self.studio.platform, self.studio.auth
        if not (platform and studio_auth and self.session and self.admin_ok()):
            raise BadRequest("Réservé aux administrateurs du Studio (mode serveur).", HTTPStatus.FORBIDDEN)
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
                raise BadRequest("Votre propre compte se gère dans Forgejo (pour ne pas perdre l'accès).", HTTPStatus.CONFLICT)
            if action == "role":
                platform.set_role(login, str(body.get("role", "")))
                result: dict[str, Any] = {"ok": True}
            elif action == "password":
                result = {"password": platform.reset_password(login)}
            else:
                active = body.get("active")
                if not isinstance(active, bool):
                    raise BadRequest("Valeur « active » attendue (oui ou non).")
                platform.set_active(login, active)
                result = {"ok": True}
            result["sessions_closed"] = studio_auth.revoke(login)  # le nouveau rôle s'applique tout de suite
            self.send_json(result)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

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
        if self.studio.auth:  # mode serveur : pas de mot de passe du poste, le rôle Forgejo décide
            if path != "/api/admin/settings":
                raise BadRequest("Indisponible sur le serveur : les comptes sont ceux de Forgejo.", HTTPStatus.NOT_FOUND)
            if not self.admin_ok():
                raise BadRequest("Réservé aux administrateurs du Studio.", HTTPStatus.FORBIDDEN)
            _, notes = settings.update(body, normalize_docker_prefix)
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
            raise conf.AdminError("Session administrateur expirée : reconnectez-vous.")
        if path == "/api/admin/password":
            settings.change_password(body.get("current"), body.get("new"))
            self.send_json({"ok": True})
        else:
            _, notes = settings.update(body, normalize_docker_prefix)
            self.send_json({**self._admin_view(), "notes": notes})

    def _upload(self) -> dict[str, Any]:
        """Dépôt d'un document brut (corps = octets du fichier, nom dans X-File-Name encodé URL)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0:
            raise BadRequest("Fichier vide.")
        if length > MAX_UPLOAD:
            raise BadRequest("Fichier trop volumineux (30 Mo au maximum).", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        filename = unquote(self.headers.get("X-File-Name", "")).strip()
        if not filename:
            raise BadRequest("Nom de fichier manquant.")
        return self.studio.add_upload(filename, self.rfile.read(length))

    def _cancel_job(self, job_id: str) -> None:
        job = self.studio.creator.get(job_id)
        user = self.session.user if self.session else None
        if job is None:
            self.send_problem(HTTPStatus.NOT_FOUND, "Tâche inconnue.")
        elif self.studio.auth and not (user and (user.is_admin or job.owner == user.login)):
            self.send_problem(HTTPStatus.FORBIDDEN, "Seuls la personne qui a lancé la génération et les administrateurs peuvent l'interrompre.")
        else:
            self.send_json(job.summary() if (job := self.studio.creator.cancel(job_id)) else {})

    def _app_action(self, app_id: str, action: str, body: dict[str, Any]) -> None:
        app = self.studio.registry.get(app_id)
        if not app:
            self.send_problem(HTTPStatus.NOT_FOUND, "Application inconnue.")
        elif self.studio.auth and not can_manage(app, self.session.user if self.session else None):
            self.send_problem(
                HTTPStatus.FORBIDDEN, "Seuls la personne qui a créé l'application et les administrateurs peuvent la piloter."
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
                raise BadRequest("Retapez le nom exact de l'application pour confirmer la suppression.")
            if job := self.studio.creator.running_for(app_id):  # génération en cours : l'interrompre, elle supprime tout
                self.studio.creator.cancel(job.id)
                label = "Génération en cours interrompue : la suppression se termine dans le sablier des tâches"
                self.send_json({"items": [{"key": "job", "label": label, "status": "ok"}], "ok": True, "job": job.id})
                return
            items = purge_app(app, self.studio)
            self.send_json({"items": items, "ok": all(i["status"] in ("ok", "manual") or i["key"] == "docker" and i["status"] == "skip" for i in items)})
        elif action == "export":
            self._export(app, body)
        elif action == "brief":
            text = clean_brief(body.get("text", ""))
            kind = body.get("kind", "revision")
            self.send_json(self.studio.update_brief(app, text, self.session.user if self.session else None, kind if isinstance(kind, str) else ""))
        else:
            target = body.get("target", "folder")
            if target == "export":  # dossier d'un export de cette application
                folder = export_folder(self.studio, app, str(body.get("folder", "")))
                open_path(folder, "folder")
                self.send_json({"ok": True})
                return
            if target not in {"folder", "code"}:
                raise BadRequest("Cible inconnue.")
            open_path(Path(app["path"]), target)
            self.studio.registry.touch(app_id, "open")
            self.send_json({"ok": True})


    def _export(self, app: dict[str, Any], body: dict[str, Any]) -> None:
        """Export de l'image et des scripts de déploiement (Docker Compose, Kubernetes, push vers un registre)."""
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
            raise RuntimeError(f"Export impossible : {exc}") from exc
        data = result.public()
        if result.archive:
            data["download"] = f"/api/apps/{app['id']}/exports/{result.archive.name}"
        data["log"] = lines
        self.send_json(data)

    def _send_export(self, app: dict[str, Any], filename: str) -> None:
        if self.studio.auth and not can_manage(app, self.session.user if self.session else None):
            self.send_problem(HTTPStatus.FORBIDDEN, "Export réservé à la personne qui a créé l'application et aux administrateurs.")
            return
        path = self.studio.export_dir / app["id"] / filename
        if not path.is_file():
            self.send_problem(HTTPStatus.NOT_FOUND, "Export introuvable.")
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
            raise BadRequest("Action indisponible sur le serveur : l'application n'a pas de conteneur.")
        if action == "stop":
            platform.stop_app(str(name))
            self.send_json({"url": None})
        elif platform.resume_app(str(name), app.get("image"), app.get("slug"), Path(app["path"])):
            self.studio.registry.touch(app["id"], "run")
            self.send_json({"url": platform.config.app_url(str(app.get("slug") or name))})
        else:
            raise RuntimeError("Démarrage du conteneur impossible.")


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
    raise OSError(f"aucun port libre à partir de {port}") from last


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765, help="port d'écoute (essaie les 20 suivants si occupé)")
    parser.add_argument("--parent", help="dossier parent proposé pour les nouvelles applications (défaut : dossier courant)")
    parser.add_argument("--open", action="store_true", help="ouvre le navigateur")
    parser.add_argument("--host", default="127.0.0.1", help="adresse d'écoute (0.0.0.0 dans le conteneur du mode serveur)")
    args = parser.parse_args(argv)

    studio = Studio(Path(args.parent or os.getcwd()).expanduser().resolve(), parent_fixed=bool(args.parent))
    server = make_server(studio, args.port, args.host)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"{STUDIO_NAME} : {url}  (Ctrl+C pour arrêter)", flush=True)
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
