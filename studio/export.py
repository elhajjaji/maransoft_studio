"""Export d'une application : image(s) Docker et scripts pour la publier et la déployer ailleurs.

Le dossier d'export (et son .zip) contient :

    image/images.tar          les images (docker save), facultatif
    push.ps1 / push.sh        pousse l'image vers un registre (docker login au préalable)
    docker/docker-compose.yml déploiement Docker Compose, réglé par docker/.env
    docker/.env               variables : image, port, compte administrateur (à changer)
    deploy-docker.ps1 / .sh   lance l'application avec Docker Compose
    kube/app.yaml             Deployment, Service et Ingress Kubernetes
    deploy-kube.ps1 / .sh     applique kube/app.yaml (kubectl) et crée le secret depuis docker/.env
    README.md                 mode d'emploi

Aucun secret de l'application n'est repris : docker/.env contient des valeurs à remplacer.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import kube

Runner = Callable[[list[str], Path, int], subprocess.CompletedProcess[str]]
APP_PORT = 8000
PASSWORD_PLACEHOLDER = "A_CHANGER"


@dataclass(frozen=True)
class ExportConfig:
    """Réglages > Export et déploiement (valeurs reprises dans les scripts générés)."""

    registry: str = ""
    include_image: bool = True
    host_port: str = "8080"
    environment: str = "prod"
    admin_login: str = "admin"
    namespace: str = ""
    domain: str = ""
    ingress_class: str = ""
    tls_certificate: str = ""
    image_auth: str = ""
    replicas: str = "1"
    memory_limit: str = "512Mi"

    @classmethod
    def from_settings(cls, values: dict[str, Any]) -> ExportConfig:
        """Réglages d'export ; vides : registre JFrog et réglages Kubernetes du Studio."""
        exp = dict(values.get("export") or {})
        jfrog, cluster = values.get("jfrog") or {}, values.get("kube") or {}
        if not exp.get("registry") and jfrog.get("registry") and jfrog.get("repository"):
            exp["registry"] = f"{jfrog['registry']}/{jfrog['repository']}"
        for key, fallback in (("namespace", "namespace"), ("domain", "domain"), ("ingress_class", "ingress_class"),
                              ("tls_certificate", "tls_certificate"), ("image_auth", "image_auth")):
            if not exp.get(key) and cluster.get(fallback):
                exp[key] = cluster[fallback]
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in exp.items() if k in known and v not in (None, "")})


def _run(cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


@dataclass
class Export:
    folder: Path
    archive: Path | None
    images: list[str]
    image: str
    included: bool
    notes: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {
            "folder": str(self.folder),
            "archive": str(self.archive) if self.archive else "",
            "size": self.archive.stat().st_size if self.archive and self.archive.exists() else 0,
            "images": self.images,
            "image": self.image,
            "included": self.included,
            "notes": self.notes,
        }


def app_version(root: Path) -> str:
    try:
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return "1.0.0"
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    return match.group(1) if match else "1.0.0"


def compose_images(root: Path, project: str, run: Runner, own: str | None = None) -> list[str]:
    """Images de l'application (image construite en premier), d'après son docker-compose.yml."""
    own = own or f"{project}:dev"
    try:
        out = run(["docker", "compose", "-p", project, "config", "--images"], root, 60)
        listed = [line.strip() for line in out.stdout.splitlines() if line.strip()] if out.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        listed = []
    return [own, *[i for i in dict.fromkeys(listed) if i != own]]


# --------------------------------------------------------------------------- fichiers générés


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return "{}"
    if isinstance(value, list):
        return "[]"
    text = str(value)
    plain = re.fullmatch(r"[A-Za-z_./@-][A-Za-z0-9_./:@-]*", text) and not text.endswith(":")
    if plain and text.lower() not in {"true", "false", "yes", "no", "null", "on", "off", "y", "n"}:
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_yaml(value: Any, indent: int = 0) -> str:
    """YAML minimal (dictionnaires, listes, scalaires) : suffisant pour Compose et Kubernetes."""
    pad = "  " * indent
    lines: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}{key}:\n{to_yaml(item, indent + 1)}")
            else:
                lines.append(f"{pad}{key}: {_scalar(item)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}- {to_yaml(item, indent + 1).lstrip()}")
            else:
                lines.append(f"{pad}- {_scalar(item)}")
    else:
        lines.append(pad + _scalar(value))
    return "\n".join(lines)


def compose_file(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    service = {
        "image": "${APP_IMAGE:?Indiquez APP_IMAGE dans .env}",
        "ports": [f"${{APP_PORT:-{cfg.host_port}}}:{APP_PORT}"],
        "env_file": [".env"],
        "environment": {"APP_ENVIRONMENT": f"${{APP_ENVIRONMENT:-{cfg.environment}}}"},
        "restart": "unless-stopped",
    }
    head = f"# {name} : déploiement Docker Compose (export MaranSoft Studio). Réglages : .env\n"
    return head + to_yaml({"name": name, "services": {"api": service}}) + "\n"


def env_file(name: str, image: str, cfg: ExportConfig = ExportConfig()) -> str:
    return "\n".join(
        [
            f"# {name} : variables de déploiement (export MaranSoft Studio).",
            f"# Remplacez {PASSWORD_PLACEHOLDER} avant la mise en production. Ne versionnez pas ce fichier.",
            f"APP_IMAGE={image}",
            f"APP_PORT={cfg.host_port}",
            f"APP_ENVIRONMENT={cfg.environment}",
            f"APP_ADMIN_LOGIN={cfg.admin_login}",
            f"APP_ADMIN_PASSWORD={PASSWORD_PLACEHOLDER}",
            "",
        ]
    )


def kube_file(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    """Deployment, Service, Ingress (jetons __IMAGE__, __NAMESPACE__, __DOMAIN__ remplacés par deploy-kube)."""
    target = kube.Target(
        namespace="__NAMESPACE__", domain="__DOMAIN__", ingress_class=cfg.ingress_class,
        image_auth=cfg.image_auth, tls_certificate=cfg.tls_certificate,
    )
    docs = []
    for _, obj in kube.manifests(name, "__IMAGE__", target):
        if obj["kind"] == "Deployment":
            obj["spec"]["replicas"] = int(cfg.replicas)
            container = obj["spec"]["template"]["spec"]["containers"][0]
            container["envFrom"] = [{"secretRef": {"name": f"{name}-env"}}]
            container["resources"]["limits"]["memory"] = cfg.memory_limit
        docs.append(to_yaml(obj))
    head = f"# {name} : objets Kubernetes (export MaranSoft Studio). Appliqués par deploy-kube.ps1 / deploy-kube.sh.\n"
    return head + "\n---\n".join(docs) + "\n"


def push_sh(name: str, image: str, version: str, cfg: ExportConfig = ExportConfig()) -> str:
    example = cfg.registry or "registry.exemple.ch/equipe"
    registry = f'"${{1:-{cfg.registry}}}"' if cfg.registry else '"${1:?Registre attendu, ex. registry.exemple.ch/equipe}"'
    return f"""#!/usr/bin/env sh
# Pousse l'image de {name} vers un registre Docker.
# Usage : ./push.sh [registre/dossier] [version]     ex. ./push.sh {example} {version}
# Connectez-vous d'abord : docker login <registre>
set -eu
cd "$(dirname "$0")"
REGISTRY={registry}
VERSION="${{2:-{version}}}"
SOURCE="{image}"
if ! docker image inspect "$SOURCE" >/dev/null 2>&1 && [ -f image/images.tar ]; then
  echo "Chargement de l'image depuis image/images.tar..."
  docker load -i image/images.tar
fi
TARGET="${{REGISTRY%/}}/{name}:$VERSION"
docker tag "$SOURCE" "$TARGET"
docker push "$TARGET"
# docker/.env reprend la nouvelle image (Docker Compose et Kubernetes)
sed "s#^APP_IMAGE=.*#APP_IMAGE=$TARGET#" docker/.env > docker/.env.tmp && mv docker/.env.tmp docker/.env
echo "Image publiée : $TARGET"
"""


def push_ps1(name: str, image: str, version: str, cfg: ExportConfig = ExportConfig()) -> str:
    example = cfg.registry or "registry.exemple.ch/equipe"
    registry = f'[string]$Registry = "{cfg.registry}"' if cfg.registry else "[Parameter(Mandatory = $true)][string]$Registry"
    return f"""# Pousse l'image de {name} vers un registre Docker.
# Usage : .\\push.ps1 [-Registry {example}] [-Version {version}]
# Connectez-vous d'abord : docker login <registre>
param(
  {registry},
  [string]$Version = "{version}"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Source = "{image}"
docker image inspect $Source *> $null
if ($LASTEXITCODE -ne 0 -and (Test-Path "image/images.tar")) {{
  Write-Host "Chargement de l'image depuis image/images.tar..."
  docker load -i image/images.tar
  if ($LASTEXITCODE -ne 0) {{ throw "docker load a échoué" }}
}}
$Target = "$($Registry.TrimEnd('/'))/{name}:$Version"
docker tag $Source $Target
if ($LASTEXITCODE -ne 0) {{ throw "docker tag a échoué" }}
docker push $Target
if ($LASTEXITCODE -ne 0) {{ throw "docker push a échoué (docker login ?)" }}
# docker/.env reprend la nouvelle image (Docker Compose et Kubernetes)
$envFile = Join-Path $PSScriptRoot "docker/.env"
$text = (Get-Content $envFile) -replace '^APP_IMAGE=.*', "APP_IMAGE=$Target"
[IO.File]::WriteAllLines($envFile, $text)
Write-Host "Image publiée : $Target"
"""


def deploy_docker_sh(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    return f"""#!/usr/bin/env sh
# Lance {name} avec Docker Compose. Réglages : docker/.env (image, port, mot de passe administrateur).
set -eu
cd "$(dirname "$0")"
IMAGE="$(sed -n 's/^APP_IMAGE=//p' docker/.env)"
if grep -q '^APP_ADMIN_PASSWORD={PASSWORD_PLACEHOLDER}$' docker/.env; then
  echo "Changez APP_ADMIN_PASSWORD dans docker/.env avant de déployer." >&2; exit 1
fi
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  if [ -f image/images.tar ]; then docker load -i image/images.tar; else docker pull "$IMAGE"; fi
fi
docker compose -f docker/docker-compose.yml --env-file docker/.env up -d
PORT="$(sed -n 's/^APP_PORT=//p' docker/.env)"
echo "{name} démarrée : http://localhost:${{PORT:-{cfg.host_port}}}/"
"""


def deploy_docker_ps1(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    return f"""# Lance {name} avec Docker Compose. Réglages : docker/.env (image, port, mot de passe administrateur).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$vars = @{{}}
Get-Content "docker/.env" | Where-Object {{ $_ -match '^[A-Z_]+=' }} | ForEach-Object {{ $k, $v = $_ -split '=', 2; $vars[$k] = $v }}
if ($vars["APP_ADMIN_PASSWORD"] -eq "{PASSWORD_PLACEHOLDER}") {{ throw "Changez APP_ADMIN_PASSWORD dans docker/.env avant de déployer." }}
docker image inspect $vars["APP_IMAGE"] *> $null
if ($LASTEXITCODE -ne 0) {{
  if (Test-Path "image/images.tar") {{ docker load -i image/images.tar }} else {{ docker pull $vars["APP_IMAGE"] }}
  if ($LASTEXITCODE -ne 0) {{ throw "Image introuvable : $($vars['APP_IMAGE'])" }}
}}
docker compose -f docker/docker-compose.yml --env-file docker/.env up -d
if ($LASTEXITCODE -ne 0) {{ throw "docker compose up a échoué" }}
$port = if ($vars["APP_PORT"]) {{ $vars["APP_PORT"] }} else {{ "{cfg.host_port}" }}
Write-Host "{name} démarrée : http://localhost:$port/"
"""


def deploy_kube_sh(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    namespace = f'"${{1:-{cfg.namespace}}}"' if cfg.namespace else '"${1:?Namespace attendu}"'
    domain = f'"${{2:-{cfg.domain}}}"' if cfg.domain else '"${2:?Domaine attendu, ex. apps.exemple.ch}"'
    scheme = "https" if cfg.tls_certificate else "http"
    return f"""#!/usr/bin/env sh
# Déploie {name} sur Kubernetes (kubectl configuré sur le bon cluster).
# Usage : ./deploy-kube.sh [namespace] [domaine]     ex. ./deploy-kube.sh {cfg.namespace or "equipe-di"} {cfg.domain or "apps.exemple.ch"}
# L'image est celle de docker/.env (APP_IMAGE) : poussez-la d'abord avec push.sh.
set -eu
cd "$(dirname "$0")"
NAMESPACE={namespace}
DOMAIN={domain}
IMAGE="$(sed -n 's/^APP_IMAGE=//p' docker/.env)"
if grep -q '^APP_ADMIN_PASSWORD={PASSWORD_PLACEHOLDER}$' docker/.env; then
  echo "Changez APP_ADMIN_PASSWORD dans docker/.env avant de déployer." >&2; exit 1
fi
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
grep -E '^[A-Z_]+=' docker/.env | grep -v -E '^(APP_IMAGE|APP_PORT)=' > .kube.env
kubectl -n "$NAMESPACE" create secret generic {name}-env --from-env-file=.kube.env --dry-run=client -o yaml | kubectl apply -f -
rm -f .kube.env
sed -e "s#__IMAGE__#$IMAGE#g" -e "s#__NAMESPACE__#$NAMESPACE#g" -e "s#__DOMAIN__#$DOMAIN#g" kube/app.yaml | kubectl apply -f -
kubectl -n "$NAMESPACE" rollout status deployment/{name} --timeout=180s
echo "{name} déployée : {scheme}://{name}.$DOMAIN/"
"""


def deploy_kube_ps1(name: str, cfg: ExportConfig = ExportConfig()) -> str:
    namespace = f'[string]$Namespace = "{cfg.namespace}"' if cfg.namespace else "[Parameter(Mandatory = $true)][string]$Namespace"
    domain = f'[string]$Domain = "{cfg.domain}"' if cfg.domain else "[Parameter(Mandatory = $true)][string]$Domain"
    scheme = "https" if cfg.tls_certificate else "http"
    return f"""# Déploie {name} sur Kubernetes (kubectl configuré sur le bon cluster).
# Usage : .\\deploy-kube.ps1 [-Namespace {cfg.namespace or "equipe-di"}] [-Domain {cfg.domain or "apps.exemple.ch"}]
# L'image est celle de docker/.env (APP_IMAGE) : poussez-la d'abord avec push.ps1.
param(
  {namespace},
  {domain}
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$lines = @(Get-Content "docker/.env" | Where-Object {{ $_ -match '^[A-Z_]+=' }})
$image = ($lines | Where-Object {{ $_ -like 'APP_IMAGE=*' }}) -replace '^APP_IMAGE=', ''
if ($lines -contains "APP_ADMIN_PASSWORD={PASSWORD_PLACEHOLDER}") {{ throw "Changez APP_ADMIN_PASSWORD dans docker/.env avant de déployer." }}
kubectl create namespace $Namespace --dry-run=client -o yaml | kubectl apply -f -
$secretEnv = Join-Path $PSScriptRoot ".kube.env"
[IO.File]::WriteAllLines($secretEnv, @($lines | Where-Object {{ $_ -notmatch '^(APP_IMAGE|APP_PORT)=' }}))
try {{
  kubectl -n $Namespace create secret generic {name}-env --from-env-file=$secretEnv --dry-run=client -o yaml | kubectl apply -f -
}} finally {{ Remove-Item $secretEnv -Force }}
(Get-Content "kube/app.yaml" -Raw).Replace("__IMAGE__", $image).Replace("__NAMESPACE__", $Namespace).Replace("__DOMAIN__", $Domain) | kubectl apply -f -
if ($LASTEXITCODE -ne 0) {{ throw "kubectl apply a échoué" }}
kubectl -n $Namespace rollout status deployment/{name} --timeout=180s
Write-Host "{name} déployée : {scheme}://{name}.$Domain/"
"""


def readme(app_name: str, name: str, image: str, images: list[str], included: bool, version: str, cfg: ExportConfig = ExportConfig()) -> str:
    others = [i for i in images if i != image]
    extra = (
        "\n## Autres images\n\nLe docker-compose.yml de l'application utilise aussi : "
        + ", ".join(f"`{i}`" for i in others)
        + ". Elles sont dans image/images.tar ; ajoutez leurs services à docker/docker-compose.yml "
        "(modèle : docker/docker-compose.source.yml) et à kube/app.yaml.\n"
        if others
        else ""
    )
    tar = (
        "- `image/images.tar` : les images, chargées automatiquement par les scripts (`docker load`).\n"
        if included
        else "- Image non incluse : elle doit être présente sur le poste ou dans un registre.\n"
    )
    return f"""# {app_name} : export ({name} {version})

Généré par MaranSoft Studio le {time.strftime("%d/%m/%Y à %H:%M")}. Image : `{image}`.

{tar}- `docker/.env` : **changez `APP_ADMIN_PASSWORD`** (valeur `{PASSWORD_PLACEHOLDER}`) avant tout déploiement ; ne versionnez pas ce fichier.

## 1. Pousser l'image vers un registre

Connectez-vous (`docker login <registre>`), puis :

- Windows : `.\\push.ps1 -Registry {cfg.registry or "registry.exemple.ch/equipe"} -Version {version}`
- Linux : `./push.sh {cfg.registry or "registry.exemple.ch/equipe"} {version}`
{"" if not cfg.registry else f"- Sans argument : registre configuré dans MaranSoft Studio (`{cfg.registry}`)."}

Le script met à jour `APP_IMAGE` dans `docker/.env`.

## 2a. Déployer avec Docker Compose

Réglez `docker/.env` (port, compte administrateur), puis :

- Windows : `.\\deploy-docker.ps1`
- Linux : `./deploy-docker.sh`

## 2b. Déployer sur Kubernetes

Avec `kubectl` configuré sur le cluster et l'image poussée (étape 1) :

- Windows : `.\\deploy-kube.ps1 -Namespace {cfg.namespace or "equipe-di"} -Domain {cfg.domain or "apps.exemple.ch"}`
- Linux : `./deploy-kube.sh {cfg.namespace or "equipe-di"} {cfg.domain or "apps.exemple.ch"}`
{"" if not (cfg.namespace and cfg.domain) else "- Sans argument : espace de noms et domaine configurés dans MaranSoft Studio."}

Réglages repris : {cfg.replicas} réplica(s), mémoire maximale {cfg.memory_limit}{f", classe d'ingress `{cfg.ingress_class}`" if cfg.ingress_class else ""}{f", TLS `{cfg.tls_certificate}`" if cfg.tls_certificate else ""}{f", secret d'images `{cfg.image_auth}`" if cfg.image_auth else ""}.

Le secret `{name}-env` est créé depuis `docker/.env` ; l'application répond sur `http://{name}.<domaine>/`.
{"" if cfg.image_auth else "Registre privé : ajoutez `imagePullSecrets` dans `kube/app.yaml` (ou réglez le secret dans MaranSoft Studio)."}
{extra}"""


# --------------------------------------------------------------------------- export


def export_app(
    app: dict[str, Any],
    project: str,
    out_root: Path,
    log: Callable[[str], None],
    *,
    include_image: bool | None = None,
    zip_it: bool = True,
    run: Runner = _run,
    config: ExportConfig | None = None,
) -> Export:
    """Exporte l'application `app` (dossier app["path"], projet Compose `project`) dans out_root/<nom>-<date>/."""
    root = Path(app["path"])
    if not root.is_dir():
        raise RuntimeError("Dossier de l'application introuvable.")
    if run is _run and not shutil.which("docker"):
        raise RuntimeError("Docker n'est pas installé : export impossible.")
    cfg = config or ExportConfig()
    include_image = cfg.include_image if include_image is None else include_image
    name = str(app.get("slug") or project).lower().replace("_", "-")
    version = app_version(root)
    images = compose_images(root, project, run, str(app.get("image") or "") or None)
    image = images[0]
    notes: list[str] = []

    if run(["docker", "image", "inspect", image], root, 60).returncode != 0 and app.get("image"):
        log(f"Image {image} absente du poste : téléchargement…")
        run(["docker", "pull", image], root, 900)
    if run(["docker", "image", "inspect", image], root, 60).returncode != 0:
        if app.get("image"):
            raise RuntimeError(f"Image {image} introuvable (registre inaccessible ?).")
        log(f"Image {image} absente : construction (docker compose build)…")
        built = run(["docker", "compose", "-p", project, "build"], root, 1800)
        if built.returncode != 0:
            raise RuntimeError("Construction de l'image impossible : " + (built.stderr or built.stdout).strip()[-400:])

    folder = out_root / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    (folder / "docker").mkdir(parents=True)
    (folder / "kube").mkdir()
    if include_image:
        (folder / "image").mkdir()
        present = [image]
        for extra in images[1:]:
            found = run(["docker", "image", "inspect", extra], root, 60).returncode == 0
            if not found:
                found = run(["docker", "pull", extra], root, 900).returncode == 0
            if found:
                present.append(extra)
            else:
                notes.append(f"Image {extra} introuvable : non incluse.")
        log("Export des images : " + ", ".join(present) + "…")
        saved = run(["docker", "save", "-o", str(folder / "image" / "images.tar"), *present], root, 1800)
        if saved.returncode != 0:
            raise RuntimeError("docker save a échoué : " + (saved.stderr or saved.stdout).strip()[-400:])

    files = {
        "push.sh": push_sh(name, image, version, cfg),
        "push.ps1": push_ps1(name, image, version, cfg),
        "deploy-docker.sh": deploy_docker_sh(name, cfg),
        "deploy-docker.ps1": deploy_docker_ps1(name, cfg),
        "deploy-kube.sh": deploy_kube_sh(name, cfg),
        "deploy-kube.ps1": deploy_kube_ps1(name, cfg),
        "docker/docker-compose.yml": compose_file(name, cfg),
        "docker/.env": env_file(name, image, cfg),
        "kube/app.yaml": kube_file(name, cfg),
        "README.md": readme(str(app.get("name") or name), name, image, images, include_image, version, cfg),
    }
    if len(images) > 1 and (root / "docker-compose.yml").is_file():
        files["docker/docker-compose.source.yml"] = (root / "docker-compose.yml").read_text(encoding="utf-8")
    for rel, text in files.items():
        path = folder / rel
        windows = rel.endswith(".ps1")  # UTF-8 avec BOM : accents lisibles par Windows PowerShell 5
        path.write_text(text, encoding="utf-8-sig" if windows else "utf-8", newline="\r\n" if windows else "\n")
        if rel.endswith(".sh") and sys.platform != "win32":
            path.chmod(0o755)

    archive = None
    if zip_it:
        archive = folder.with_suffix(".zip")
        log(f"Archive : {archive.name}…")
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    info = zipfile.ZipInfo.from_file(path, f"{folder.name}/{path.relative_to(folder).as_posix()}")
                    info.compress_type = zipfile.ZIP_DEFLATED
                    if path.suffix == ".sh":
                        info.external_attr = 0o100755 << 16  # exécutable une fois décompressé sous Linux
                    with path.open("rb") as src, zf.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
    log(f"Export terminé : {folder}")
    return Export(folder, archive, images, image, include_image, notes)
