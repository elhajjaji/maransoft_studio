"""UtilsParc Studio administrator settings: protected access, Git, JFrog and default values.

File: `<APP_HARNESS_HOME>/studio-settings.json`, without any secret.
- The administrator password is kept as a salted PBKDF2-SHA256 hash.
- Tokens are never written to this file: the Git token is handed to the Git credential manager
  (`git credential approve`), the JFrog token to the Docker credential store (`docker login --password-stdin`);
  they only travel through the standard input of these commands. The Azure DevOps token (server mode) is
  checked then stored separately, in a protected file (see azdo.py); likewise for the token and certificate of the
  Kubernetes cluster (see kube.py).
- An administrator session lasts 30 minutes (renewed on each call); 5 failed sign-ins lock
  access for 60 seconds.

To reset a forgotten password: delete the "admin" key from the file (requires access to the computer).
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
    # docker_prefix None: value of APP_HARNESS_DOCKER_PREFIX, otherwise "app".
    # trigram: prefix of technical names (ael_expense_management); empty = derived from the Git author's name.
    # organization / team: signature shown in the Studio and in generated applications (empty: neutral values).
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
    # Organisation: what makes the Studio and the generated applications look like the organisation's own.
    # color: main colour (#rrggbb, empty: UtilsParc blue); language: default interface language (empty: browser);
    # logo: file name of the uploaded logo (see LOGO_TYPES), empty without logo; forgejo_org: server mode only.
    "organization": {"color": "", "contact": "", "legal": "", "language": "", "logo": "", "forgejo_org": ""},
    # Server mode: public addresses, HTTPS and direct access by port (empty: values of the deployment's environment).
    "publication": {
        "studio_host": "",
        "forgejo_host": "",
        "apps_domain": "",
        "https": False,
        "acme_email": "",
        "direct_ports": False,
        "port_range": "20000-20999",
        "bind": "0.0.0.0",
    },
    # Application export (image + scripts): values reused in the generated scripts.
    # Empty: JFrog registry and Kubernetes settings above, otherwise to be given when running the scripts.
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

LANGUAGES = ("en", "fr", "ar", "es", "it", "pt", "ru", "hi", "zh")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTACT = re.compile(r"^(?:[^@\s]+@[^@\s]+\.[^@\s]+|https://\S+)$")
HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$|^[a-z0-9-]+\.localhost$|^localhost$")
FORGEJO_ORG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,38}[A-Za-z0-9])?$")
IPV4 = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$")
# Logo: raster images only (an SVG served by the Studio could carry a script); checked by their first bytes.
LOGO_TYPES = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "webp": b"RIFF"}
MAX_LOGO = 300 * 1024

REGISTRY_PATH = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::\d{2,5})?(?:/[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?)*$")

# No value may inject a line into the `git credential` protocol nor a command option.
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BRANCH = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,100}(?<![./])$")
USERNAME = re.compile(r"^[A-Za-z0-9._@+-]{1,100}$")
REGISTRY = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::\d{2,5})?$")
REPOSITORY = re.compile(r"^[a-z0-9](?:[a-z0-9._/-]{0,98}[a-z0-9])?$")
REMOTE = re.compile(r"^(?:https://[^\s@/]+(?::\d+)?/|ssh://[^\s/]+/|git@[^\s:]+:)[^\s]*\{slug\}[^\s]*$")

Runner = Callable[[list[str], str | None, int], tuple[int, str]]


class SettingsError(ValueError):
    """Rejected value: the message is shown as is to the administrator."""


class AdminError(PermissionError):
    """Administrator access refused (password, expired session, lockout)."""


def run_tool(cmd: list[str], stdin: str | None = None, timeout: int = 60) -> tuple[int, str]:
    """Runs a tool without a shell; any secret goes through stdin, never through the command line."""
    try:
        proc = subprocess.run(  # noqa: S603 - resolved executable, validated arguments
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
        raise SettingsError(f"{label}: text expected.")
    value = value.strip()
    if len(value) > limit or CONTROL.search(value):
        raise SettingsError(f"{label}: {limit} characters at most, on a single line.")
    if value and pattern and not pattern.match(value):
        raise SettingsError(f"Invalid {label}{': ' + hint if hint else '.'}")
    return value


def _flag(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{label}: yes or no expected.")
    return value


def _secret(value: Any, label: str) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or len(value) > 1000 or CONTROL.search(value) or value != value.strip():
        raise SettingsError(f"{label}: invalid token (a single line, no surrounding spaces).")
    return value


def _pem(value: Any) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or len(value) > 20000 or not kube.PEM.match(value.strip()):
        raise SettingsError("Certificate authority: PEM text expected (-----BEGIN CERTIFICATE----- …).")
    return value.strip()


def _number(value: Any, label: str, low: int, high: int, default: str) -> str:
    text = str(value).strip() if value not in (None, "") else default
    if not text.isdigit() or not low <= int(text) <= high:
        raise SettingsError(f"{label}: number between {low} and {high}.")
    return str(int(text))


def validate_export(exp: dict[str, Any]) -> dict[str, Any]:
    """Export settings; a missing key keeps its default value."""
    base = DEFAULTS["export"]
    registry = exp.get("registry")
    registry = registry.strip().lower().rstrip("/") if isinstance(registry, str) else registry
    for scheme in ("https://", "http://"):
        if isinstance(registry, str) and registry.startswith(scheme):
            registry = registry[len(scheme):]
    return {
        "registry": _text(registry, "Image registry", limit=250, pattern=REGISTRY_PATH, hint="e.g. registry.example.com/team"),
        "include_image": _flag(exp.get("include_image", base["include_image"]), "Include the image"),
        "host_port": _number(exp.get("host_port"), "Port on the Docker server", 1, 65535, base["host_port"]),
        "environment": _text(exp.get("environment") or base["environment"], "Environment", limit=20, pattern=re.compile(r"^[a-z0-9_-]+$"), hint="e.g. prod"),
        "admin_login": _text(exp.get("admin_login") or base["admin_login"], "Administrator login", limit=40, pattern=re.compile(r"^[A-Za-z0-9._@-]+$")),
        "namespace": _text(exp.get("namespace"), "Namespace (export)", limit=63, pattern=kube.DNS_LABEL, hint="e.g. di-apps"),
        "domain": _text(exp.get("domain").strip().lower() if isinstance(exp.get("domain"), str) else exp.get("domain"), "Domain (export)", limit=200, pattern=kube.DOMAIN, hint="e.g. apps.example.com"),
        "ingress_class": _text(exp.get("ingress_class"), "Ingress class (export)", limit=63, pattern=kube.NAME),
        "tls_certificate": _text(exp.get("tls_certificate"), "TLS secret (export)", limit=253, pattern=kube.NAME),
        "image_auth": _text(exp.get("image_auth"), "Image pull secret (export)", limit=253, pattern=kube.NAME),
        "replicas": _number(exp.get("replicas"), "Number of replicas", 1, 20, base["replicas"]),
        "memory_limit": _text(exp.get("memory_limit") or base["memory_limit"], "Maximum memory", limit=10, pattern=re.compile(r"^[1-9]\d{0,5}(Mi|Gi)$"), hint="e.g. 512Mi or 1Gi"),
    }


def _host(value: Any, label: str) -> str:
    text = value.strip().lower().rstrip(".") if isinstance(value, str) else value
    for scheme in ("https://", "http://"):
        if isinstance(text, str) and text.startswith(scheme):
            text = text[len(scheme):].rstrip("/")
    return _text(text, label, limit=253, pattern=HOST, hint="a DNS name such as utilsparc.example.com")


def validate_organization(org: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Organisation section; the logo is not changed here (see Settings.save_logo)."""
    color = _text(org.get("color"), "Main colour", limit=7, pattern=COLOR, hint="#rrggbb").lower()
    language = _text(org.get("language"), "Default language", limit=2)
    if language and language not in LANGUAGES:
        raise SettingsError(f"Default language: one of {', '.join(LANGUAGES)}, or empty (browser language).")
    return {
        "color": color,
        "contact": _text(org.get("contact"), "Support contact", limit=200, pattern=CONTACT, hint="an e-mail address or an https:// link"),
        "legal": _text(org.get("legal"), "Legal notice", limit=200),
        "language": language,
        "logo": current.get("logo", ""),
        "forgejo_org": _text(org.get("forgejo_org"), "Forgejo organisation", limit=40, pattern=FORGEJO_ORG, hint="letters, digits, dots, hyphens"),
    }


def port_range(text: str) -> tuple[int, int]:
    low, _, high = text.partition("-")
    return int(low), int(high)


def validate_publication(pub: dict[str, Any]) -> dict[str, Any]:
    base = DEFAULTS["publication"]
    rng = str(pub.get("port_range") or base["port_range"]).replace(" ", "")
    match = re.fullmatch(r"(\d{4,5})-(\d{4,5})", rng)
    if not match or not 1024 <= int(match[1]) <= int(match[2]) <= 65535 or int(match[2]) - int(match[1]) > 10000:
        raise SettingsError("Port range: two numbers between 1024 and 65535, e.g. 20000-20999 (10,000 ports at most).")
    bind = _text(pub.get("bind") or base["bind"], "Listening address", limit=15, pattern=IPV4, hint="an IPv4 address, 0.0.0.0 for all")
    out = {
        "studio_host": _host(pub.get("studio_host"), "Studio address"),
        "forgejo_host": _host(pub.get("forgejo_host"), "Forgejo address"),
        "apps_domain": _host(pub.get("apps_domain"), "Application domain"),
        "https": _flag(pub.get("https", False), "HTTPS"),
        "acme_email": _text(pub.get("acme_email"), "Certificate e-mail", limit=200, pattern=EMAIL),
        "direct_ports": _flag(pub.get("direct_ports", False), "Direct access by port"),
        "port_range": f"{int(match[1])}-{int(match[2])}",
        "bind": bind,
    }
    hosts = [out["studio_host"], out["forgejo_host"]]
    if hosts[0] and hosts[0] == hosts[1]:
        raise SettingsError("The Studio and Forgejo need two different addresses.")
    if out["https"] and not (out["studio_host"] and out["apps_domain"]):
        raise SettingsError("HTTPS: enter the Studio address and the application domain (public DNS names).")
    if out["https"] and any(h == "localhost" or h.endswith(".localhost") for h in (*hosts, out["apps_domain"]) if h):
        raise SettingsError("HTTPS: certificates are only issued for public DNS names, not for *.localhost.")
    return out


def validate(payload: Any, normalize_prefix: Callable[[str | None], str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Returns (settings, tokens). Tokens are not kept: they will be handed to the tools."""
    if not isinstance(payload, dict):
        raise SettingsError("Invalid settings.")
    general, git, jfrog, azure, cluster, exp, org, pub = (
        payload.get(k) or {} for k in ("general", "git", "jfrog", "azure", "kube", "export", "organization", "publication")
    )
    if not all(isinstance(s, dict) for s in (general, git, jfrog, azure, cluster, exp, org, pub)):
        raise SettingsError("Invalid settings.")

    prefix = general.get("docker_prefix")
    if prefix is not None:
        if not isinstance(prefix, str):
            raise SettingsError("Docker prefix: text expected.")
        try:
            prefix = normalize_prefix(prefix)
        except ValueError as exc:
            raise SettingsError(
                "Invalid Docker prefix: lowercase letters, digits and hyphens, 20 characters at most."
            ) from exc
    parent = _text(general.get("default_parent"), "Default parent folder", limit=260)
    if parent and not Path(parent).expanduser().is_absolute():
        raise SettingsError("Default parent folder: full path expected (e.g. D:\\dev).")

    trigram = _text(general.get("trigram"), "Trigram", limit=4).upper()
    if trigram and not re.fullmatch(r"[A-Z]{2,4}", trigram):
        raise SettingsError("Trigram: 2 to 4 letters (e.g. AEL).")

    out = {
        "general": {
            "docker_prefix": prefix,
            "default_parent": parent,
            "trigram": trigram,
            "organization": _text(general.get("organization"), "Organisation", limit=60),
            "team": _text(general.get("team"), "Team", limit=60),
        },
        "git": {
            "enabled": _flag(git.get("enabled", False), "Git"),
            "user_name": _text(git.get("user_name"), "Commit author name", limit=100),
            "user_email": _text(git.get("user_email"), "Commit author e-mail", limit=200, pattern=EMAIL),
            "remote_template": _text(
                git.get("remote_template"),
                "Remote repository URL template",
                limit=300,
                pattern=REMOTE,
                hint="https://…, ssh://… or git@…:…, containing {slug} (e.g. https://gitlab.example.com/di/{slug}.git)",
            ),
            "default_branch": _text(git.get("default_branch"), "Default branch", limit=100, pattern=BRANCH) or "main",
            "username": _text(git.get("username"), "Git username", limit=100, pattern=USERNAME),
            "push": _flag(git.get("push", False), "Automatic push"),
        },
        "jfrog": {
            "enabled": _flag(jfrog.get("enabled", False), "JFrog"),
            "registry": _text(
                jfrog.get("registry"), "JFrog registry", limit=253, pattern=REGISTRY, hint="host name, e.g. example.jfrog.io"
            ).lower(),
            "repository": _text(
                jfrog.get("repository"), "JFrog Docker repository", limit=100, pattern=REPOSITORY, hint="e.g. di-docker-local"
            ),
            "username": _text(jfrog.get("username"), "JFrog username", limit=100, pattern=USERNAME),
        },
        "azure": {
            "enabled": _flag(azure.get("enabled", False), "Azure DevOps"),
            "url": _text(
                azure.get("url").strip().rstrip("/") if isinstance(azure.get("url"), str) else azure.get("url"),
                "Azure DevOps address",
                limit=300,
                pattern=azdo.URL,
                hint="https://dev.azure.com/<organisation> or https://<server>/<collection>",
            ),
            "project": _text(azure.get("project"), "Azure DevOps project", limit=64, pattern=azdo.PROJECT),
            "pipeline": _flag(azure.get("pipeline", True), "Azure DevOps pipeline"),
        },
        "kube": {
            "enabled": _flag(cluster.get("enabled", False), "Kubernetes"),
            "url": _text(
                cluster.get("url").strip().rstrip("/") if isinstance(cluster.get("url"), str) else cluster.get("url"),
                "Kubernetes API address",
                limit=300,
                pattern=kube.URL,
                hint="https://<cluster>:6443",
            ),
            "namespace": _text(cluster.get("namespace"), "Namespace", limit=63, pattern=kube.DNS_LABEL, hint="e.g. di-apps"),
            "domain": _text(
                cluster.get("domain").strip().lower() if isinstance(cluster.get("domain"), str) else cluster.get("domain"),
                "Application domain",
                limit=200,
                pattern=kube.DOMAIN,
                hint="e.g. apps.kube.example.com",
            ),
            "ingress_class": _text(cluster.get("ingress_class"), "Ingress class", limit=63, pattern=kube.NAME),
            "image_auth": _text(cluster.get("image_auth"), "Image pull secret", limit=253, pattern=kube.NAME),
            "tls_certificate": _text(cluster.get("tls_certificate"), "TLS secret", limit=253, pattern=kube.NAME),
        },
    }
    out["export"] = validate_export(exp)
    out["organization"] = validate_organization(org, {})
    out["publication"] = validate_publication(pub)
    if out["git"]["push"] and not out["git"]["remote_template"]:
        raise SettingsError("Automatic push: enter the remote repository URL template.")
    if out["jfrog"]["enabled"] and not (out["jfrog"]["registry"] and out["jfrog"]["repository"]):
        raise SettingsError("JFrog: enter the registry and the Docker repository.")
    if out["azure"]["enabled"] and not (out["azure"]["url"] and out["azure"]["project"]):
        raise SettingsError("Azure DevOps: enter the address and the project.")
    tokens = {
        "git": _secret(git.get("token"), "Git token"),
        "jfrog": _secret(jfrog.get("token"), "JFrog token"),
        "azure": _secret(azure.get("token"), "Azure DevOps token"),
    }
    if tokens["azure"] and not (out["azure"]["url"] and out["azure"]["project"]):
        raise SettingsError("Azure DevOps token: enter the address and the project.")
    if out["kube"]["enabled"] and not (out["kube"]["url"] and out["kube"]["namespace"] and out["kube"]["domain"]):
        raise SettingsError("Kubernetes: enter the API address, the namespace and the application domain.")
    tokens["kube"] = _secret(cluster.get("token"), "Kubernetes token")
    tokens["kube_ca"] = _pem(cluster.get("ca"))
    if (tokens["kube"] or tokens["kube_ca"]) and not (out["kube"]["url"] and out["kube"]["namespace"]):
        raise SettingsError("Kubernetes token: enter the API address and the namespace.")
    if tokens["git"] and not (out["git"]["username"] and out["git"]["remote_template"].startswith("https://")):
        raise SettingsError("Git token: enter the username and an https:// URL (SSH URLs use your SSH key).")
    if tokens["jfrog"] and not (out["jfrog"]["registry"] and out["jfrog"]["username"]):
        raise SettingsError("JFrog token: enter the registry and the username.")
    return out, tokens


# --------------------------------------------------------------------------- credentials (handed to the tools)


def git_credential_helper(run: Runner | None = None) -> str:
    code, out = (run or run_tool)(["git", "config", "--get", "credential.helper"], None, 15)
    return out.splitlines()[-1].strip() if code == 0 and out else ""


def store_git_token(remote_template: str, username: str, token: str, run: Runner | None = None) -> tuple[bool, str]:
    run = run or run_tool
    if not shutil.which("git"):
        return False, "Git is not installed: token not saved."
    if not git_credential_helper(run):
        return False, "No Git credential manager (credential.helper): token not saved."
    host = urlsplit(remote_template.replace("{slug}", "x")).netloc
    request = f"protocol=https\nhost={host}\nusername={username}\npassword={token}\n\n"
    code, out = run(["git", "credential", "approve"], request, 30)
    if code != 0:
        return False, f"The Git credential manager refused the token: {out[:200]}"
    return True, f"Git token handed to the credential manager for {host}."


def docker_login(registry: str, username: str, token: str, run: Runner | None = None) -> tuple[bool, str]:
    run = run or run_tool
    if not shutil.which("docker"):
        return False, "Docker is not installed: cannot sign in to JFrog."
    code, out = run(["docker", "login", registry, "--username", username, "--password-stdin"], token, 60)
    if code != 0:
        return False, f"Sign-in to {registry} refused: {(out.splitlines() or ['unknown error'])[-1][:200]}"
    return True, f"Signed in to {registry}: the token is kept by Docker."


def docker_logged_in(registry: str) -> bool:
    """True if Docker has credentials for this registry (the secret itself is not read)."""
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


# --------------------------------------------------------------------------- storage and administrator access


def _hash(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


class Settings:
    def __init__(self, home: Path) -> None:
        self.file = home / SETTINGS_FILE
        self.lock = threading.Lock()
        self.sessions: dict[str, float] = {}
        self.failures = 0
        self.locked_until = 0.0

    # -- read / write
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
        """Full settings (without the admin section), default values included."""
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

    # -- administrator access
    def _new_session(self) -> str:
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        self.sessions = {t: exp for t, exp in self.sessions.items() if exp > now}
        self.sessions[token] = now + ADMIN_TTL
        return token

    @staticmethod
    def _check_password(password: Any) -> str:
        if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise SettingsError(f"Password: {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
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
        """First launch: sets the administrator password and opens a session."""
        password = self._check_password(password)
        with self.lock:
            if self.admin_configured():
                raise AdminError("The administrator password is already set: sign in.")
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
                raise AdminError(f"Too many attempts: try again in {int(self.locked_until - now) + 1} s.")
            if not self.admin_configured():
                raise AdminError("No administrator password: set it first.")
            if not isinstance(password, str) or not self._verify(password):
                self.failures += 1
                if self.failures >= MAX_FAILURES:
                    self.failures, self.locked_until = 0, now + LOCKOUT_SECONDS
                raise AdminError("Incorrect password.")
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
                raise AdminError("Incorrect current password.")
            data = self._raw()
            self._set_password(data, new)
            self._write(data)
            self.sessions.clear()

    # -- organisation logo (a file next to the settings, never inside them)
    def logo_path(self) -> Path | None:
        name = self.load()["organization"]["logo"]
        path = self.file.parent / "branding" / name if name else None
        return path if path and path.is_file() else None

    def save_logo(self, data: bytes) -> str:
        if not data or len(data) > MAX_LOGO:
            raise SettingsError(f"Logo: an image of {MAX_LOGO // 1024} KB at most.")
        kind = next((ext for ext, magic in LOGO_TYPES.items() if data.startswith(magic)), None)
        if kind == "webp" and data[8:12] != b"WEBP":
            kind = None
        if not kind:
            raise SettingsError("Logo: PNG, JPEG or WebP image expected.")
        folder = self.file.parent / "branding"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"logo-{secrets.token_hex(4)}.{kind}"  # new name: browsers do not keep the old image
        (folder / name).write_bytes(data)
        self._set_logo(name)
        return name

    def remove_logo(self) -> None:
        self._set_logo("")

    def _set_logo(self, name: str) -> None:
        with self.lock:
            data = self._raw()
            org = data.get("organization") if isinstance(data.get("organization"), dict) else {}
            old = org.get("logo")
            data["organization"] = {**org, "logo": name}
            self._write(data)
        if old and old != name:
            (self.file.parent / "branding" / old).unlink(missing_ok=True)

    # -- settings update
    def update(
        self, payload: Any, normalize_prefix: Callable[[str | None], str], run: Runner | None = None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Validates and saves; hands the given tokens to the tools. Returns (settings, reports)."""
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
            raise SettingsError("Azure DevOps: enter the personal access token (PAT).")
        values["organization"]["logo"] = current["organization"]["logo"]
        values["kube"]["token_saved"] = current["kube"]["token_saved"]
        values["kube"]["ca_saved"] = current["kube"]["ca_saved"]
        if tokens["kube"] or tokens["kube_ca"]:
            cluster = values["kube"]
            token = tokens["kube"] or kube.read_token(home)
            ca = tokens["kube_ca"] or kube.read_ca(home)
            ok, message = kube.Kubernetes(cluster["url"], cluster["namespace"], token, ca).check() if token else (
                False, "Kubernetes token missing: certificate not checked."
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
            raise SettingsError("Kubernetes: enter the service account token.")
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
