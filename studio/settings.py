"""Réglages administrateur de MaranSoft Studio : accès protégé, Git, JFrog et valeurs par défaut.

Fichier : `<APP_HARNESS_HOME>/studio-settings.json`, sans aucun secret.
- Le mot de passe administrateur est conservé sous forme d'empreinte PBKDF2-SHA256 salée.
- Les jetons ne sont jamais écrits dans ce fichier : le jeton Git est confié au gestionnaire d'identifiants Git
  (`git credential approve`), le jeton JFrog au magasin d'identifiants Docker (`docker login --password-stdin`) ;
  ils transitent uniquement par l'entrée standard de ces commandes. Le jeton Azure DevOps (mode serveur) est
  vérifié puis rangé à part, dans un fichier protégé (voir azdo.py) ; de même pour le jeton et le certificat du
  cluster Kubernetes (voir kube.py).
- Une session administrateur dure 30 minutes (renouvelées à chaque appel) ; 5 échecs de connexion bloquent
  l'accès 60 secondes.

Pour réinitialiser un mot de passe oublié : supprimer la clé "admin" du fichier (accès au poste requis).
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import azdo
import kube

SETTINGS_FILE = "studio-settings.json"
PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD = 10
MAX_PASSWORD = 200
ADMIN_TTL = 30 * 60
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULTS: dict[str, dict[str, Any]] = {
    # docker_prefix None : valeur de APP_HARNESS_DOCKER_PREFIX, sinon « app ».
    # trigram : préfixe des noms techniques (ael_gestion_frais) ; vide = déduit du nom de l'auteur Git.
    # organization / team : signature affichée dans le Studio et dans les applications générées (vide : valeurs neutres).
    "general": {"docker_prefix": None, "default_parent": "", "trigram": "", "organization": "", "team": ""},
    "git": {
        "enabled": False,
        "user_name": "",
        "user_email": "",
        "remote_template": "",
        "default_branch": "main",
        "username": "",
        "push": False,
        "token_saved": None,
    },
    "jfrog": {"enabled": False, "registry": "", "repository": "", "username": "", "token_saved": None},
    "azure": {"enabled": False, "url": "", "project": "", "pipeline": True, "token_saved": None},
    "kube": {
        "enabled": False,
        "url": "",
        "namespace": "",
        "domain": "",
        "ingress_class": "",
        "image_auth": "",
        "tls_certificate": "",
        "token_saved": None,
        "ca_saved": None,
    },
    # Export d'une application (image + scripts) : valeurs reprises dans les scripts générés.
    # Vides : registre JFrog et réglages Kubernetes ci-dessus, sinon à indiquer au lancement des scripts.
    "export": {
        "registry": "",
        "include_image": True,
        "host_port": "8080",
        "environment": "prod",
        "admin_login": "admin",
        "namespace": "",
        "domain": "",
        "ingress_class": "",
        "tls_certificate": "",
        "image_auth": "",
        "replicas": "1",
        "memory_limit": "512Mi",
    },
}

REGISTRY_PATH = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::\d{2,5})?(?:/[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?)*$")

# Aucune valeur ne doit pouvoir injecter une ligne dans le protocole `git credential` ni une option de commande.
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BRANCH = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,100}(?<![./])$")
USERNAME = re.compile(r"^[A-Za-z0-9._@+-]{1,100}$")
REGISTRY = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::\d{2,5})?$")
REPOSITORY = re.compile(r"^[a-z0-9](?:[a-z0-9._/-]{0,98}[a-z0-9])?$")
REMOTE = re.compile(r"^(?:https://[^\s@/]+(?::\d+)?/|ssh://[^\s/]+/|git@[^\s:]+:)[^\s]*\{slug\}[^\s]*$")

Runner = Callable[[list[str], str | None, int], tuple[int, str]]


class SettingsError(ValueError):
    """Valeur refusée : le message est montré tel quel à l'administrateur."""


class AdminError(PermissionError):
    """Accès administrateur refusé (mot de passe, session expirée, verrouillage)."""


def run_tool(cmd: list[str], stdin: str | None = None, timeout: int = 60) -> tuple[int, str]:
    """Exécute un outil sans shell ; le secret éventuel passe par stdin, jamais par la ligne de commande."""
    try:
        proc = subprocess.run(  # noqa: S603 - exécutable résolu, arguments validés
            cmd,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


# --------------------------------------------------------------------------- validation


def _text(value: Any, label: str, *, limit: int = 200, pattern: re.Pattern[str] | None = None, hint: str = "") -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SettingsError(f"{label} : texte attendu.")
    value = value.strip()
    if len(value) > limit or CONTROL.search(value):
        raise SettingsError(f"{label} : {limit} caractères au maximum, sur une seule ligne.")
    if value and pattern and not pattern.match(value):
        raise SettingsError(f"{label} invalide{' : ' + hint if hint else '.'}")
    return value


def _flag(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{label} : oui ou non attendu.")
    return value


def _secret(value: Any, label: str) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or len(value) > 1000 or CONTROL.search(value) or value != value.strip():
        raise SettingsError(f"{label} : jeton invalide (une seule ligne, sans espace autour).")
    return value


def _pem(value: Any) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or len(value) > 20000 or not kube.PEM.match(value.strip()):
        raise SettingsError("Certificat de l'autorité : texte PEM attendu (-----BEGIN CERTIFICATE----- …).")
    return value.strip()


def _number(value: Any, label: str, low: int, high: int, default: str) -> str:
    text = str(value).strip() if value not in (None, "") else default
    if not text.isdigit() or not low <= int(text) <= high:
        raise SettingsError(f"{label} : nombre entre {low} et {high}.")
    return str(int(text))


def validate_export(exp: dict[str, Any]) -> dict[str, Any]:
    """Réglages d'export ; une clé absente garde sa valeur par défaut."""
    base = DEFAULTS["export"]
    registry = exp.get("registry")
    registry = registry.strip().lower().rstrip("/") if isinstance(registry, str) else registry
    for scheme in ("https://", "http://"):
        if isinstance(registry, str) and registry.startswith(scheme):
            registry = registry[len(scheme):]
    return {
        "registry": _text(registry, "Registre des images", limit=250, pattern=REGISTRY_PATH, hint="ex. registry.exemple.ch/equipe"),
        "include_image": _flag(exp.get("include_image", base["include_image"]), "Inclure l'image"),
        "host_port": _number(exp.get("host_port"), "Port sur le serveur Docker", 1, 65535, base["host_port"]),
        "environment": _text(exp.get("environment") or base["environment"], "Environnement", limit=20, pattern=re.compile(r"^[a-z0-9_-]+$"), hint="ex. prod"),
        "admin_login": _text(exp.get("admin_login") or base["admin_login"], "Login administrateur", limit=40, pattern=re.compile(r"^[A-Za-z0-9._@-]+$")),
        "namespace": _text(exp.get("namespace"), "Espace de noms (export)", limit=63, pattern=kube.DNS_LABEL, hint="ex. di-apps"),
        "domain": _text(exp.get("domain").strip().lower() if isinstance(exp.get("domain"), str) else exp.get("domain"), "Domaine (export)", limit=200, pattern=kube.DOMAIN, hint="ex. apps.exemple.ch"),
        "ingress_class": _text(exp.get("ingress_class"), "Classe d'ingress (export)", limit=63, pattern=kube.NAME),
        "tls_certificate": _text(exp.get("tls_certificate"), "Secret TLS (export)", limit=253, pattern=kube.NAME),
        "image_auth": _text(exp.get("image_auth"), "Secret de téléchargement des images (export)", limit=253, pattern=kube.NAME),
        "replicas": _number(exp.get("replicas"), "Nombre de réplicas", 1, 20, base["replicas"]),
        "memory_limit": _text(exp.get("memory_limit") or base["memory_limit"], "Mémoire maximale", limit=10, pattern=re.compile(r"^[1-9]\d{0,5}(Mi|Gi)$"), hint="ex. 512Mi ou 1Gi"),
    }


def validate(payload: Any, normalize_prefix: Callable[[str | None], str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Retourne (réglages, jetons). Les jetons ne sont pas conservés : ils seront confiés aux outils."""
    if not isinstance(payload, dict):
        raise SettingsError("Réglages invalides.")
    general, git, jfrog, azure, cluster, exp = (
        payload.get(k) or {} for k in ("general", "git", "jfrog", "azure", "kube", "export")
    )
    if not all(isinstance(s, dict) for s in (general, git, jfrog, azure, cluster, exp)):
        raise SettingsError("Réglages invalides.")

    prefix = general.get("docker_prefix")
    if prefix is not None:
        if not isinstance(prefix, str):
            raise SettingsError("Préfixe Docker : texte attendu.")
        try:
            prefix = normalize_prefix(prefix)
        except ValueError as exc:
            raise SettingsError(
                "Préfixe Docker invalide : lettres minuscules, chiffres et tirets, 20 caractères au maximum."
            ) from exc
    parent = _text(general.get("default_parent"), "Dossier parent par défaut", limit=260)
    if parent and not Path(parent).expanduser().is_absolute():
        raise SettingsError("Dossier parent par défaut : chemin complet attendu (ex. D:\\dev).")

    trigram = _text(general.get("trigram"), "Trigramme", limit=4).upper()
    if trigram and not re.fullmatch(r"[A-Z]{2,4}", trigram):
        raise SettingsError("Trigramme : 2 à 4 lettres (ex. AEL).")

    out = {
        "general": {
            "docker_prefix": prefix,
            "default_parent": parent,
            "trigram": trigram,
            "organization": _text(general.get("organization"), "Organisation", limit=60),
            "team": _text(general.get("team"), "Équipe", limit=60),
        },
        "git": {
            "enabled": _flag(git.get("enabled", False), "Git"),
            "user_name": _text(git.get("user_name"), "Nom de l'auteur des commits", limit=100),
            "user_email": _text(git.get("user_email"), "E-mail de l'auteur des commits", limit=200, pattern=EMAIL),
            "remote_template": _text(
                git.get("remote_template"),
                "Modèle d'URL du dépôt distant",
                limit=300,
                pattern=REMOTE,
                hint="https://…, ssh://… ou git@…:…, contenant {slug} (ex. https://gitlab.exemple.ch/di/{slug}.git)",
            ),
            "default_branch": _text(git.get("default_branch"), "Branche par défaut", limit=100, pattern=BRANCH) or "main",
            "username": _text(git.get("username"), "Identifiant Git", limit=100, pattern=USERNAME),
            "push": _flag(git.get("push", False), "Push automatique"),
        },
        "jfrog": {
            "enabled": _flag(jfrog.get("enabled", False), "JFrog"),
            "registry": _text(
                jfrog.get("registry"), "Registre JFrog", limit=253, pattern=REGISTRY, hint="nom d'hôte, ex. exemple.jfrog.io"
            ).lower(),
            "repository": _text(
                jfrog.get("repository"), "Dépôt Docker JFrog", limit=100, pattern=REPOSITORY, hint="ex. di-docker-local"
            ),
            "username": _text(jfrog.get("username"), "Identifiant JFrog", limit=100, pattern=USERNAME),
        },
        "azure": {
            "enabled": _flag(azure.get("enabled", False), "Azure DevOps"),
            "url": _text(
                azure.get("url").strip().rstrip("/") if isinstance(azure.get("url"), str) else azure.get("url"),
                "Adresse Azure DevOps",
                limit=300,
                pattern=azdo.URL,
                hint="https://dev.azure.com/<organisation> ou https://<serveur>/<collection>",
            ),
            "project": _text(azure.get("project"), "Projet Azure DevOps", limit=64, pattern=azdo.PROJECT),
            "pipeline": _flag(azure.get("pipeline", True), "Pipeline Azure DevOps"),
        },
        "kube": {
            "enabled": _flag(cluster.get("enabled", False), "Kubernetes"),
            "url": _text(
                cluster.get("url").strip().rstrip("/") if isinstance(cluster.get("url"), str) else cluster.get("url"),
                "Adresse de l'API Kubernetes",
                limit=300,
                pattern=kube.URL,
                hint="https://<cluster>:6443",
            ),
            "namespace": _text(cluster.get("namespace"), "Espace de noms", limit=63, pattern=kube.DNS_LABEL, hint="ex. di-apps"),
            "domain": _text(
                cluster.get("domain").strip().lower() if isinstance(cluster.get("domain"), str) else cluster.get("domain"),
                "Domaine des applications",
                limit=200,
                pattern=kube.DOMAIN,
                hint="ex. apps.kube.exemple.ch",
            ),
            "ingress_class": _text(cluster.get("ingress_class"), "Classe d'ingress", limit=63, pattern=kube.NAME),
            "image_auth": _text(cluster.get("image_auth"), "Secret de téléchargement des images", limit=253, pattern=kube.NAME),
            "tls_certificate": _text(cluster.get("tls_certificate"), "Secret TLS", limit=253, pattern=kube.NAME),
        },
    }
    out["export"] = validate_export(exp)
    if out["git"]["push"] and not out["git"]["remote_template"]:
        raise SettingsError("Push automatique : renseignez le modèle d'URL du dépôt distant.")
    if out["jfrog"]["enabled"] and not (out["jfrog"]["registry"] and out["jfrog"]["repository"]):
        raise SettingsError("JFrog : renseignez le registre et le dépôt Docker.")
    if out["azure"]["enabled"] and not (out["azure"]["url"] and out["azure"]["project"]):
        raise SettingsError("Azure DevOps : renseignez l'adresse et le projet.")
    tokens = {
        "git": _secret(git.get("token"), "Jeton Git"),
        "jfrog": _secret(jfrog.get("token"), "Jeton JFrog"),
        "azure": _secret(azure.get("token"), "Jeton Azure DevOps"),
    }
    if tokens["azure"] and not (out["azure"]["url"] and out["azure"]["project"]):
        raise SettingsError("Jeton Azure DevOps : renseignez l'adresse et le projet.")
    if out["kube"]["enabled"] and not (out["kube"]["url"] and out["kube"]["namespace"] and out["kube"]["domain"]):
        raise SettingsError("Kubernetes : renseignez l'adresse de l'API, l'espace de noms et le domaine des applications.")
    tokens["kube"] = _secret(cluster.get("token"), "Jeton Kubernetes")
    tokens["kube_ca"] = _pem(cluster.get("ca"))
    if (tokens["kube"] or tokens["kube_ca"]) and not (out["kube"]["url"] and out["kube"]["namespace"]):
        raise SettingsError("Jeton Kubernetes : renseignez l'adresse de l'API et l'espace de noms.")
    if tokens["git"] and not (out["git"]["username"] and out["git"]["remote_template"].startswith("https://")):
        raise SettingsError("Jeton Git : renseignez l'identifiant et une URL https:// (les URL SSH utilisent votre clé SSH).")
    if tokens["jfrog"] and not (out["jfrog"]["registry"] and out["jfrog"]["username"]):
        raise SettingsError("Jeton JFrog : renseignez le registre et l'identifiant.")
    return out, tokens


# --------------------------------------------------------------------------- identifiants (confiés aux outils)


def git_credential_helper(run: Runner | None = None) -> str:
    code, out = (run or run_tool)(["git", "config", "--get", "credential.helper"], None, 15)
    return out.splitlines()[-1].strip() if code == 0 and out else ""


def store_git_token(remote_template: str, username: str, token: str, run: Runner | None = None) -> tuple[bool, str]:
    run = run or run_tool
    if not shutil.which("git"):
        return False, "Git n'est pas installé : jeton non enregistré."
    if not git_credential_helper(run):
        return False, "Aucun gestionnaire d'identifiants Git (credential.helper) : jeton non enregistré."
    host = urlsplit(remote_template.replace("{slug}", "x")).netloc
    request = f"protocol=https\nhost={host}\nusername={username}\npassword={token}\n\n"
    code, out = run(["git", "credential", "approve"], request, 30)
    if code != 0:
        return False, f"Le gestionnaire d'identifiants Git a refusé le jeton : {out[:200]}"
    return True, f"Jeton Git confié au gestionnaire d'identifiants pour {host}."


def docker_login(registry: str, username: str, token: str, run: Runner | None = None) -> tuple[bool, str]:
    run = run or run_tool
    if not shutil.which("docker"):
        return False, "Docker n'est pas installé : connexion JFrog impossible."
    code, out = run(["docker", "login", registry, "--username", username, "--password-stdin"], token, 60)
    if code != 0:
        return False, f"Connexion à {registry} refusée : {(out.splitlines() or ['erreur inconnue'])[-1][:200]}"
    return True, f"Connecté à {registry} : le jeton est conservé par Docker."


def docker_logged_in(registry: str) -> bool:
    """Vrai si Docker a des identifiants pour ce registre (le secret lui-même n'est pas lu)."""
    if not registry:
        return False
    config = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker") / "config.json"
    try:
        auths = json.loads(config.read_text(encoding="utf-8")).get("auths", {})
    except (OSError, ValueError, AttributeError):
        return False
    return any(key.removeprefix("https://").removeprefix("http://").rstrip("/") == registry for key in auths)


def app_version(root: Path) -> str:
    try:
        version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return "latest"
    return version if isinstance(version, str) and re.match(r"^[A-Za-z0-9_.-]{1,64}$", version) else "latest"


def remote_url(template: str, slug: str) -> str:
    return template.replace("{slug}", slug)


def image_ref(jfrog: dict[str, Any], name: str, tag: str) -> str:
    return f"{jfrog['registry']}/{jfrog['repository']}/{name}:{tag}"


# --------------------------------------------------------------------------- stockage et accès administrateur


def _hash(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


class Settings:
    def __init__(self, home: Path) -> None:
        self.file = home / SETTINGS_FILE
        self.lock = threading.Lock()
        self.sessions: dict[str, float] = {}
        self.failures = 0
        self.locked_until = 0.0

    # -- lecture / écriture
    def _raw(self) -> dict[str, Any]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, Any]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.file)

    def load(self) -> dict[str, Any]:
        """Réglages complets (sans la section admin), valeurs par défaut comprises."""
        raw = self._raw()
        out = copy.deepcopy(DEFAULTS)
        for section, defaults in out.items():
            stored = raw.get(section)
            if isinstance(stored, dict):
                defaults.update({k: v for k, v in stored.items() if k in defaults})
        return out

    def admin_configured(self) -> bool:
        admin = self._raw().get("admin")
        return isinstance(admin, dict) and bool(admin.get("hash"))

    # -- accès administrateur
    def _new_session(self) -> str:
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        self.sessions = {t: exp for t, exp in self.sessions.items() if exp > now}
        self.sessions[token] = now + ADMIN_TTL
        return token

    @staticmethod
    def _check_password(password: Any) -> str:
        if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise SettingsError(f"Mot de passe : {MIN_PASSWORD} à {MAX_PASSWORD} caractères.")
        return password

    def _set_password(self, data: dict[str, Any], password: str) -> None:
        salt = secrets.token_bytes(16)
        data["admin"] = {
            "algorithm": "pbkdf2-sha256",
            "iterations": PBKDF2_ITERATIONS,
            "salt": salt.hex(),
            "hash": _hash(password, salt, PBKDF2_ITERATIONS).hex(),
            "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }

    def setup(self, password: Any) -> str:
        """Premier lancement : définit le mot de passe administrateur et ouvre une session."""
        password = self._check_password(password)
        with self.lock:
            if self.admin_configured():
                raise AdminError("Le mot de passe administrateur est déjà défini : connectez-vous.")
            data = self._raw()
            self._set_password(data, password)
            self._write(data)
            return self._new_session()

    def _verify(self, password: str) -> bool:
        admin = self._raw().get("admin") or {}
        try:
            salt = bytes.fromhex(admin["salt"])
            expected = bytes.fromhex(admin["hash"])
            iterations = int(admin["iterations"])
        except (KeyError, ValueError, TypeError):
            return False
        return hmac.compare_digest(_hash(password, salt, iterations), expected)

    def login(self, password: Any) -> str:
        with self.lock:
            now = time.monotonic()
            if now < self.locked_until:
                raise AdminError(f"Trop d'essais : réessayez dans {int(self.locked_until - now) + 1} s.")
            if not self.admin_configured():
                raise AdminError("Aucun mot de passe administrateur : définissez-le d'abord.")
            if not isinstance(password, str) or not self._verify(password):
                self.failures += 1
                if self.failures >= MAX_FAILURES:
                    self.failures, self.locked_until = 0, now + LOCKOUT_SECONDS
                raise AdminError("Mot de passe incorrect.")
            self.failures = 0
            return self._new_session()

    def check(self, token: str | None) -> bool:
        if not token:
            return False
        with self.lock:
            now = time.monotonic()
            match = next((t for t in self.sessions if hmac.compare_digest(t, token)), None)
            if match is None:
                return False
            if self.sessions[match] <= now:
                del self.sessions[match]
                return False
            self.sessions[match] = now + ADMIN_TTL
            return True

    def logout(self, token: str | None) -> None:
        with self.lock:
            self.sessions.pop(token or "", None)

    def change_password(self, current: Any, new: Any) -> None:
        new = self._check_password(new)
        with self.lock:
            if not isinstance(current, str) or not self._verify(current):
                raise AdminError("Mot de passe actuel incorrect.")
            data = self._raw()
            self._set_password(data, new)
            self._write(data)
            self.sessions.clear()

    # -- mise à jour des réglages
    def update(
        self, payload: Any, normalize_prefix: Callable[[str | None], str], run: Runner | None = None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Valide et enregistre ; confie les jetons fournis aux outils. Retourne (réglages, comptes rendus)."""
        values, tokens = validate(payload, normalize_prefix)
        notes: list[dict[str, Any]] = []
        current = self.load()
        values["git"]["token_saved"] = current["git"]["token_saved"]
        values["jfrog"]["token_saved"] = current["jfrog"]["token_saved"]
        values["azure"]["token_saved"] = current["azure"]["token_saved"]
        home = self.file.parent
        if tokens["azure"]:
            ok, message = azdo.AzureDevOps(values["azure"]["url"], values["azure"]["project"], tokens["azure"]).check()
            notes.append({"ok": ok, "message": message})
            if ok:
                azdo.save_pat(home, tokens["azure"])
                values["azure"]["token_saved"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        elif values["azure"]["enabled"] and not azdo.has_pat(home):
            raise SettingsError("Azure DevOps : renseignez le jeton d'accès (PAT).")
        values["kube"]["token_saved"] = current["kube"]["token_saved"]
        values["kube"]["ca_saved"] = current["kube"]["ca_saved"]
        if tokens["kube"] or tokens["kube_ca"]:
            cluster = values["kube"]
            token = tokens["kube"] or kube.read_token(home)
            ca = tokens["kube_ca"] or kube.read_ca(home)
            ok, message = kube.Kubernetes(cluster["url"], cluster["namespace"], token, ca).check() if token else (
                False, "Jeton Kubernetes manquant : certificat non vérifié."
            )
            notes.append({"ok": ok, "message": message})
            if ok:
                stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
                if tokens["kube"]:
                    kube.save_token(home, tokens["kube"])
                    cluster["token_saved"] = stamp
                if tokens["kube_ca"]:
                    kube.save_ca(home, tokens["kube_ca"])
                    cluster["ca_saved"] = stamp
        elif values["kube"]["enabled"] and not kube.read_token(home):
            raise SettingsError("Kubernetes : renseignez le jeton du compte de service.")
        if tokens["git"]:
            ok, message = store_git_token(values["git"]["remote_template"], values["git"]["username"], tokens["git"], run)
            notes.append({"ok": ok, "message": message})
            if ok:
                values["git"]["token_saved"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        if tokens["jfrog"]:
            ok, message = docker_login(values["jfrog"]["registry"], values["jfrog"]["username"], tokens["jfrog"], run)
            notes.append({"ok": ok, "message": message})
            if ok:
                values["jfrog"]["token_saved"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self.lock:
            data = self._raw()
            data.update(values)
            self._write(data)
        return self.load(), notes
