"""Export d'une application : image(s) Docker et scripts de déploiement (registre, Docker Compose, Kubernetes)."""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "studio"))

import export  # noqa: E402


def fake_docker(calls: list[list[str]], missing: set[str] = frozenset()) -> Any:
    def run(cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["docker", "compose", "-p"] and "--images" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "hgs-frais:dev\npostgres:16\n", "")
        if cmd[:3] == ["docker", "image", "inspect"] and cmd[3] in missing:
            return subprocess.CompletedProcess(cmd, 1, "", "No such image")
        if cmd[:2] == ["docker", "save"]:
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"tar")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


def make_app(tmp_path: Path) -> dict[str, Any]:
    root = tmp_path / "ael_gestion_frais"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "ael-gestion-frais"\nversion = "1.4.0"\n', encoding="utf-8")
    (root / "docker-compose.yml").write_text("name: hgs-frais\n", encoding="utf-8")
    return {"id": "a" * 12, "name": "Gestion des frais", "slug": "ael-gestion-frais", "path": str(root)}


def test_export_writes_images_scripts_compose_env_and_kube(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    built: set[str] = {"hgs-frais:dev"}
    result = export.export_app(make_app(tmp_path), "hgs-frais", tmp_path / "exports", lambda _l: None, run=fake_docker(calls, built))

    assert ["docker", "compose", "-p", "hgs-frais", "build"] in calls  # image absente : construite
    assert ["docker", "save", "-o", str(result.folder / "image" / "images.tar"), "hgs-frais:dev", "postgres:16"] in calls
    assert result.image == "hgs-frais:dev" and result.images == ["hgs-frais:dev", "postgres:16"]
    names = {p.relative_to(result.folder).as_posix() for p in result.folder.rglob("*") if p.is_file()}
    assert names == {
        "image/images.tar", "push.ps1", "push.sh", "deploy-docker.ps1", "deploy-docker.sh", "deploy-kube.ps1",
        "deploy-kube.sh", "docker/docker-compose.yml", "docker/.env", "kube/app.yaml", "README.md",
        "docker/docker-compose.source.yml",
    }

    env = (result.folder / "docker" / ".env").read_text(encoding="utf-8")
    assert "APP_IMAGE=hgs-frais:dev" in env and f"APP_ADMIN_PASSWORD={export.PASSWORD_PLACEHOLDER}" in env
    compose = (result.folder / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${APP_IMAGE:?" in compose and "- .env" in compose and "build" not in compose
    kube_yaml = (result.folder / "kube" / "app.yaml").read_text(encoding="utf-8")
    assert kube_yaml.count("\n---\n") == 2 and "kind: Deployment" in kube_yaml and "kind: Ingress" in kube_yaml
    assert "image: __IMAGE__" in kube_yaml and "name: ael-gestion-frais-env" in kube_yaml
    assert "host: ael-gestion-frais.__DOMAIN__" in kube_yaml
    push = (result.folder / "push.sh").read_text(encoding="utf-8")
    assert 'TARGET="${REGISTRY%/}/ael-gestion-frais:$VERSION"' in push and "1.4.0" in push and "docker push" in push
    ps1 = (result.folder / "push.ps1").read_bytes()
    assert ps1.startswith(b"\xef\xbb\xbf") and b"\r\n" in ps1  # PowerShell 5 : BOM UTF-8, fins de ligne Windows
    assert "Changez APP_ADMIN_PASSWORD" in (result.folder / "deploy-kube.sh").read_text(encoding="utf-8")

    assert result.archive and result.archive.is_file()
    with zipfile.ZipFile(result.archive) as zf:
        entry = zf.getinfo(f"{result.folder.name}/push.sh")
        assert entry.external_attr >> 16 == 0o100755  # exécutable après décompression sous Linux
        assert f"{result.folder.name}/docker/.env" in zf.namelist()


def test_export_without_image_skips_docker_save(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    result = export.export_app(
        make_app(tmp_path), "hgs-frais", tmp_path / "out", lambda _l: None, include_image=False, run=fake_docker(calls)
    )
    assert not any(c[:2] == ["docker", "save"] for c in calls)
    assert not (result.folder / "image").exists()
    assert "Image non incluse" in (result.folder / "README.md").read_text(encoding="utf-8")


def test_yaml_quotes_ambiguous_values() -> None:
    text = export.to_yaml({"a": "8080:8000", "b": "yes", "c": "${X:-1}", "d": ["x", {"e": 1}], "f": "plain-value"})
    assert 'a: "8080:8000"' in text and 'b: "yes"' in text and 'c: "${X:-1}"' in text
    assert "- x\n  - e: 1" in text and "f: plain-value" in text


def test_export_settings_fill_the_scripts(tmp_path: Path) -> None:
    values = {
        "export": {"registry": "", "host_port": "9090", "admin_login": "gestion", "replicas": "2", "memory_limit": "1Gi",
                   "namespace": "", "tls_certificate": "apps-tls", "include_image": False},
        "jfrog": {"registry": "jfrog.exemple.ch", "repository": "di-docker"},
        "kube": {"namespace": "di-apps", "domain": "apps.exemple.ch", "image_auth": "jfrog-pull"},
    }
    cfg = export.ExportConfig.from_settings(values)
    assert cfg.registry == "jfrog.exemple.ch/di-docker" and cfg.namespace == "di-apps" and cfg.image_auth == "jfrog-pull"
    result = export.export_app(make_app(tmp_path), "hgs-frais", tmp_path / "out", lambda _l: None, run=fake_docker([]), config=cfg)
    assert not result.included  # réglage « Inclure l'image » désactivé
    read = lambda rel: (result.folder / rel).read_text(encoding="utf-8-sig")  # noqa: E731
    assert 'REGISTRY="${1:-jfrog.exemple.ch/di-docker}"' in read("push.sh")
    assert '[string]$Registry = "jfrog.exemple.ch/di-docker"' in read("push.ps1")
    assert "APP_PORT=9090" in read("docker/.env") and "APP_ADMIN_LOGIN=gestion" in read("docker/.env")
    assert "${APP_PORT:-9090}:8000" in read("docker/docker-compose.yml")
    kube_yaml = read("kube/app.yaml")
    assert "replicas: 2" in kube_yaml and 'memory: "1Gi"' in kube_yaml and "name: jfrog-pull" in kube_yaml
    assert "secretName: apps-tls" in kube_yaml
    assert 'NAMESPACE="${1:-di-apps}"' in read("deploy-kube.sh") and "https://" in read("deploy-kube.sh")
    assert '[string]$Domain = "apps.exemple.ch"' in read("deploy-kube.ps1")
