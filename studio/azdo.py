"""Connexion Azure DevOps de MaranSoft Studio (mode serveur, facultative, désactivée par défaut).

Une fois activée (Administration > Connexions), l'option « Publier le code dans Azure DevOps » de l'étape 3 :
1. crée le dépôt Git `<slug>` dans le projet configuré (API REST `git/repositories`) ;
2. y pousse le même commit que dans Forgejo (branche main) ;
3. si « Pipeline » est coché : le fichier azure-pipelines.yml est ajouté à l'application dès sa génération,
   puis le pipeline correspondant est créé (API `pipelines`), dans le dossier « MaranSoft Studio ».

Adresse : celle de l'organisation (https://dev.azure.com/<organisation>) ou de la collection d'un serveur
Azure DevOps interne (https://devops.exemple.ch/DefaultCollection).

Le jeton d'accès personnel (PAT, droits Code : lecture et écriture, Build : lecture et exécution) est vérifié à
l'enregistrement puis conservé dans `<APP_HARNESS_HOME>/secrets/azure-devops-pat` (droits 600, volume du
Studio). Il n'est jamais renvoyé au navigateur ni écrit sur une ligne de commande : git le reçoit par
variables d'environnement (en-tête HTTP), comme le jeton Forgejo.
Bibliothèque standard uniquement.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_VERSION = "7.1"
PAT_FILE = Path("secrets") / "azure-devops-pat"
PIPELINE_FILE = "azure-pipelines.yml"
PIPELINE_FOLDER = "\\MaranSoft Studio"
URL = re.compile(r"^https?://[A-Za-z0-9.-]+(?::\d{2,5})?(?:/[A-Za-z0-9._~%-]+)*$")
PROJECT = re.compile(r"^(?![ .])[^\x00-\x1f/\\:*?\"<>|#%&+$@;=,]{1,64}(?<![ .])$")

PIPELINE_YAML = """\
# Pipeline Azure DevOps généré par MaranSoft Studio : contrôles qualité puis image Docker.
# À adapter au pool d'agents de votre organisation (pool: name: <pool interne>) si les agents hébergés ne sont pas autorisés.
trigger:
  branches:
    include: [main]

pool:
  vmImage: ubuntu-latest

steps:
  - script: |
      pip install --user uv
      export PATH="$HOME/.local/bin:$PATH"
      uv sync --frozen
      uv run ruff check .
      uv run mypy
      uv run pytest -q
    displayName: Contrôles qualité (ruff, mypy, pytest)

  - script: docker build -t "$(Build.Repository.Name):$(Build.BuildNumber)" .
    displayName: Image Docker
"""


class AzureError(RuntimeError):
    """Refus ou indisponibilité d'Azure DevOps : le message est montré tel quel."""


# --------------------------------------------------------------------------- jeton (fichier protégé)


def pat_path(home: Path) -> Path:
    return home / PAT_FILE


def save_pat(home: Path, pat: str) -> None:
    path = pat_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(pat)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def read_pat(home: Path) -> str:
    try:
        return pat_path(home).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def has_pat(home: Path) -> bool:
    return bool(read_pat(home))


# --------------------------------------------------------------------------- client REST


class AzureDevOps:
    def __init__(self, url: str, project: str, pat: str) -> None:
        self.url = url.rstrip("/")
        self.project = project
        self.pat = pat

    @property
    def _basic(self) -> str:
        return base64.b64encode(f":{self.pat}".encode()).decode()

    def git_env(self) -> dict[str, str]:
        """Authentification de git push par en-tête HTTP (le jeton ne figure pas sur la ligne de commande)."""
        return {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {self._basic}",
            "GIT_TERMINAL_PROMPT": "0",
        }

    def api(self, method: str, path: str, body: dict[str, Any] | None = None, *, scoped: bool = True) -> tuple[int, Any]:
        base = f"{self.url}/{urllib.parse.quote(self.project, safe='')}" if scoped else self.url
        sep = "&" if "?" in path else "?"
        req = urllib.request.Request(  # noqa: S310 - adresse fixée par l'administrateur
            f"{base}/_apis/{path}{sep}api-version={API_VERSION}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Authorization": f"Basic {self._basic}", "Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                raw, status, ctype = resp.read(), resp.status, resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            raw, status, ctype = exc.read(), exc.code, exc.headers.get("Content-Type", "")
        except OSError as exc:
            raise AzureError(f"Azure DevOps injoignable ({self.url}) : {exc}") from exc
        if "json" not in ctype:
            # Jeton refusé : Azure DevOps répond souvent 203 avec la page de connexion HTML.
            return (401 if status < 400 else status), None
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    @staticmethod
    def _detail(data: Any) -> str:
        return str(data.get("message", "")) if isinstance(data, dict) else ""

    def check(self) -> tuple[bool, str]:
        """Vérifie l'adresse, le projet et le jeton (lecture du projet)."""
        try:
            status, data = self.api("GET", f"projects/{urllib.parse.quote(self.project, safe='')}", scoped=False)
        except AzureError as exc:
            return False, str(exc)
        if status == 200 and isinstance(data, dict) and data.get("name"):
            return True, f"Connecté à Azure DevOps : projet « {data['name']} »."
        if status in (401, 403):
            return False, "Azure DevOps a refusé le jeton (droits ou date d'expiration)."
        if status == 404:
            return False, f"Projet « {self.project} » introuvable dans {self.url}."
        return False, f"Réponse inattendue d'Azure DevOps ({status}) {self._detail(data)}".rstrip()

    def create_repo(self, name: str) -> dict[str, str]:
        status, data = self.api("POST", "git/repositories", {"name": name})
        if status == 409 or (status == 400 and "already exists" in self._detail(data).lower()):
            raise AzureError(f"Le dépôt « {name} » existe déjà dans le projet {self.project}.")
        if status not in (200, 201) or not isinstance(data, dict) or not data.get("remoteUrl"):
            raise AzureError(f"Création du dépôt refusée par Azure DevOps ({status}) {self._detail(data)}".rstrip())
        return {"id": str(data["id"]), "remote": str(data["remoteUrl"]), "web": str(data.get("webUrl") or data["remoteUrl"])}

    def create_pipeline(self, repo_id: str, name: str) -> str:
        body = {
            "name": name,
            "folder": PIPELINE_FOLDER,
            "configuration": {
                "type": "yaml",
                "path": f"/{PIPELINE_FILE}",
                "repository": {"id": repo_id, "type": "azureReposGit"},
            },
        }
        status, data = self.api("POST", "pipelines", body)
        if status not in (200, 201) or not isinstance(data, dict):
            raise AzureError(f"Création du pipeline refusée par Azure DevOps ({status}) {self._detail(data)}".rstrip())
        links = data.get("_links") if isinstance(data.get("_links"), dict) else {}
        web = links.get("web", {}).get("href") if isinstance(links.get("web"), dict) else None
        return str(web or data.get("url") or "")
