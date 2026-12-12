"""Tests de l'administration de MaranSoft Studio : accès protégé, réglages Git/JFrog, effet sur la création."""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio, wait_job  # noqa: F401 - fixture réutilisée

conf = server.conf
PASSWORD = "mot-de-passe-admin"
GIT_SETTINGS = {
    "enabled": True,
    "user_name": "Équipe DI",
    "user_email": "di@exemple.ch",
    "remote_template": "https://git.exemple.ch/di/{slug}.git",
    "default_branch": "main",
    "username": "svc-di",
    "push": False,
}
JFROG_SETTINGS = {"enabled": True, "registry": "exemple.jfrog.io", "repository": "di-docker-local", "username": "svc-di"}
NO_OPTIONS = {"git": False, "install": False, "gates": False, "deploy": False, "publish": False}

Studio = tuple[Client, Path, server.Studio]


@pytest.fixture(autouse=True)
def fast_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conf, "PBKDF2_ITERATIONS", 1000)


@pytest.fixture
def tools(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], str | None]]:
    """Remplace git/docker : enregistre les appels (et ce qui passe par stdin) au lieu de les exécuter."""
    calls: list[tuple[list[str], str | None]] = []

    def fake(cmd: list[str], stdin: str | None = None, timeout: int = 60) -> tuple[int, str]:
        calls.append((cmd, stdin))
        if cmd[:3] == ["git", "config", "--get"]:
            return 0, "manager"
        return 0, "Login Succeeded"

    monkeypatch.setattr(conf, "run_tool", fake)
    monkeypatch.setattr(conf.shutil, "which", lambda name: f"/usr/bin/{name}")
    return calls


def admin(client: Client, method: str, path: str, token: str | None, body: Any = None) -> tuple[int, Any]:
    """Appel avec le jeton de session ET l'en-tête administrateur (Client ne gère que le premier)."""
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    headers = {"Host": f"127.0.0.1:{client.port}", "X-Studio-Token": client.token}
    if token:
        headers["X-Admin-Token"] = token
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = json.loads(resp.read() or b"null")
    conn.close()
    return resp.status, data


def login(client: Client) -> str:
    status, data, _ = client.request("POST", "/api/admin/setup", {"password": PASSWORD})
    assert status == 201, data
    return data["admin_token"]


def test_page_is_branded_maransoft_studio(studio: Studio) -> None:
    client, _, _ = studio
    _, page, _ = client.request("GET", "/", token=None)
    assert "<title>MaranSoft Studio</title>" in page
    assert "stuDIo" not in page and "UnFabric stu" not in page  # ancien nom retiré
    assert 'src="/static/maransoft-studio-logo.png"' in page and "UnFabric Studio" not in page
    assert "Powered by" not in page  # mention retirée à la demande
    assert 'href="#/reglages"' in page and 'href="#/connexions"' in page  # administration : barre latérale
    assert "FAST" not in page  # FAST : nom de domaine possible, pas le nom de l'outil
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    conn.request("GET", "/static/unfabric-studio-logo.png", headers={"Host": f"127.0.0.1:{client.port}"})
    resp = conn.getresponse()
    assert resp.status == 200
    assert resp.getheader("Content-Type") == "image/png"
    assert resp.read().startswith(b"\x89PNG")
    conn.close()


def test_setup_then_login_and_lockout(studio: Studio) -> None:
    client, _, _ = studio
    assert client.request("GET", "/api/env")[1]["admin_configured"] is False
    assert client.request("POST", "/api/admin/setup", {"password": "court"})[0] == 422
    token = login(client)
    assert client.request("GET", "/api/env")[1]["admin_configured"] is True
    assert client.request("POST", "/api/admin/setup", {"password": "autre-mot-de-passe"})[0] == 401
    assert admin(client, "GET", "/api/admin/settings", token)[0] == 200

    for _ in range(conf.MAX_FAILURES):
        assert client.request("POST", "/api/admin/login", {"password": "mauvais-mot-de-passe"})[0] == 401
    status, data, _ = client.request("POST", "/api/admin/login", {"password": PASSWORD})
    assert status == 401
    assert "Trop d'essais" in data["detail"]


def test_settings_require_admin_session(studio: Studio) -> None:
    client, _, _ = studio
    token = login(client)
    assert admin(client, "GET", "/api/admin/settings", None)[0] == 401
    assert admin(client, "GET", "/api/admin/settings", "jeton-invente")[0] == 401
    assert admin(client, "POST", "/api/admin/settings", None, {"git": GIT_SETTINGS})[0] == 401
    assert client.request("GET", "/api/admin/settings", token=None)[0] == 403  # sans jeton de session
    admin(client, "POST", "/api/admin/logout", token, {})
    assert admin(client, "GET", "/api/admin/settings", token)[0] == 401


def test_saving_settings_hands_tokens_to_tools_and_never_stores_them(
    studio: Studio, tools: list[tuple[list[str], str | None]]
) -> None:
    client, _, st = studio
    token = login(client)
    body = {
        "general": {"docker_prefix": "dsi", "default_parent": ""},
        "git": {**GIT_SETTINGS, "token": "glpat-secret-git"},
        "jfrog": {**JFROG_SETTINGS, "token": "jfrog-secret"},
    }
    status, data = admin(client, "POST", "/api/admin/settings", token, body)
    assert status == 200, data
    assert [n["ok"] for n in data["notes"]] == [True, True]
    assert data["git"]["token_saved"]
    assert data["jfrog"]["token_saved"]

    approve = next(stdin for cmd, stdin in tools if cmd == ["git", "credential", "approve"])
    assert approve == "protocol=https\nhost=git.exemple.ch\nusername=svc-di\npassword=glpat-secret-git\n\n"
    login_cmd, login_stdin = next((cmd, stdin) for cmd, stdin in tools if cmd[:2] == ["docker", "login"])
    assert login_cmd == ["docker", "login", "exemple.jfrog.io", "--username", "svc-di", "--password-stdin"]
    assert login_stdin == "jfrog-secret"
    assert all("secret" not in arg for cmd, _ in tools for arg in cmd)

    stored = st.settings.file.read_text(encoding="utf-8")
    assert "secret" not in stored
    assert PASSWORD not in stored
    env = client.request("GET", "/api/env")[1]
    assert env["docker_prefix"] == "dsi"
    assert env["git"] == {"enabled": True, "remote": GIT_SETTINGS["remote_template"], "branch": "main", "push": False}
    assert env["jfrog"]["target"] == "exemple.jfrog.io/di-docker-local"


@pytest.mark.parametrize(
    ("patch", "fragment"),
    [
        ({"git": {**GIT_SETTINGS, "remote_template": "https://git.exemple.ch/di/app.git"}}, "{slug}"),
        ({"git": {**GIT_SETTINGS, "remote_template": "file:///tmp/{slug}"}}, "Modèle d'URL"),
        ({"git": {**GIT_SETTINGS, "user_email": "pas-un-mail"}}, "E-mail"),
        ({"git": {**GIT_SETTINGS, "username": "svc\nprotocol=http"}}, "Identifiant Git"),
        ({"git": {**GIT_SETTINGS, "token": "a\nb"}}, "Jeton Git"),
        ({"git": {**GIT_SETTINGS, "default_branch": "--force"}}, "Branche"),
        ({"git": {**GIT_SETTINGS, "remote_template": "", "push": True}}, "Push automatique"),
        ({"jfrog": {**JFROG_SETTINGS, "registry": "https://exemple.jfrog.io"}}, "Registre"),
        ({"jfrog": {**JFROG_SETTINGS, "repository": ""}}, "JFrog"),
        ({"general": {"docker_prefix": "HG S"}}, "Préfixe Docker"),
        ({"general": {"default_parent": "relatif"}}, "chemin complet"),
    ],
)
def test_settings_validation(studio: Studio, patch: dict[str, Any], fragment: str) -> None:
    client, _, _ = studio
    token = login(client)
    status, data = admin(client, "POST", "/api/admin/settings", token, patch)
    assert status == 422
    assert fragment in data["detail"]


def test_password_change_closes_sessions(studio: Studio) -> None:
    client, _, _ = studio
    token = login(client)
    wrong = {"current": "faux", "new": "nouveau-mot-de-passe"}
    assert admin(client, "POST", "/api/admin/password", token, wrong)[0] == 401
    right = {"current": PASSWORD, "new": "nouveau-mot-de-passe"}
    assert admin(client, "POST", "/api/admin/password", token, right)[0] == 200
    assert admin(client, "GET", "/api/admin/settings", token)[0] == 401
    assert client.request("POST", "/api/admin/login", {"password": "nouveau-mot-de-passe"})[0] == 200


def test_admin_prefix_applies_to_new_apps(studio: Studio) -> None:
    client, parent, _ = studio
    token = login(client)
    assert admin(client, "POST", "/api/admin/settings", token, {"general": {"docker_prefix": "di"}})[0] == 200
    body = {"name": "Suivi RH", "parent": str(parent), "options": NO_OPTIONS}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    assert wait_job(client, job["id"])["status"] == "ok"
    assert (parent / "suivi_rh" / "docker-compose.yml").read_text(encoding="utf-8").startswith("name: di-suivi-rh\n")


@pytest.mark.skipif(not shutil.which("git"), reason="Git absent")
def test_git_settings_configure_new_repository(studio: Studio) -> None:
    client, parent, _ = studio
    token = login(client)
    git = {**GIT_SETTINGS, "default_branch": "develop"}
    assert admin(client, "POST", "/api/admin/settings", token, {"git": git})[0] == 200
    body = {"name": "Suivi RH", "parent": str(parent), "options": {**NO_OPTIONS, "git": True}}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    job = wait_job(client, job["id"])
    assert [s["key"] for s in job["steps"]] == ["scaffold", "git"]  # pas de push : désactivé
    assert job["steps"][1]["status"] == "ok", job

    def git_out(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=parent / "suivi_rh", capture_output=True, text=True, encoding="utf-8", check=True
        ).stdout.strip()

    assert git_out("remote", "get-url", "origin") == "https://git.exemple.ch/di/suivi-rh.git"
    assert git_out("config", "user.email") == "di@exemple.ch"
    assert git_out("symbolic-ref", "--short", "HEAD") == "develop"


def test_publish_is_skipped_without_jfrog(studio: Studio) -> None:
    client, parent, _ = studio
    body = {"name": "Suivi RH", "parent": str(parent), "options": {**NO_OPTIONS, "publish": True}}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    job = wait_job(client, job["id"])
    publish = job["steps"][-1]
    assert publish["key"] == "publish"
    assert publish["status"] == "skip"
    assert "JFrog" in publish["detail"]


def test_push_step_commits_and_pushes_when_enabled(studio: Studio, monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    token = login(client)
    assert admin(client, "POST", "/api/admin/settings", token, {"git": {**GIT_SETTINGS, "push": True}})[0] == 200
    commands: list[list[str]] = []
    monkeypatch.setattr(server, "stream", lambda _job, cmd, _cwd, _timeout=900: commands.append(cmd) or 0)
    monkeypatch.setattr(server.shutil, "which", lambda name: f"/usr/bin/{name}")
    body = {"name": "Suivi RH", "parent": str(parent), "options": {**NO_OPTIONS, "git": True}}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    job = wait_job(client, job["id"])
    assert [s["key"] for s in job["steps"]] == ["scaffold", "git", "push"]
    assert job["steps"][2]["status"] == "ok", job
    assert ["git", "remote", "add", "origin", "https://git.exemple.ch/di/suivi-rh.git"] in commands
    assert commands[-1] == ["git", "push", "-u", "origin", "main"]


def test_image_reference_uses_prefixed_name_and_version(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.2.3"\n', encoding="utf-8")
    assert conf.app_version(tmp_path) == "1.2.3"
    assert conf.app_version(tmp_path / "absent") == "latest"
    assert conf.image_ref(JFROG_SETTINGS, "hgs-suivi-rh", "1.2.3") == "exemple.jfrog.io/di-docker-local/hgs-suivi-rh:1.2.3"
