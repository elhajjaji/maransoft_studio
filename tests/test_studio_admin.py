"""UtilsParc Studio administration tests: protected access, Git/JFrog settings, effect on creation."""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio, wait_job  # noqa: F401 - reused fixture

conf = server.conf
PASSWORD = "admin-password"
GIT_SETTINGS = {
    "enabled": True,
    "user_name": "IT team",
    "user_email": "di@example.com",
    "remote_template": "https://git.example.com/di/{slug}.git",
    "default_branch": "main",
    "username": "svc-di",
    "push": False,
}
JFROG_SETTINGS = {"enabled": True, "registry": "example.jfrog.io", "repository": "di-docker-local", "username": "svc-di"}
NO_OPTIONS = {"git": False, "install": False, "gates": False, "deploy": False, "publish": False}

Studio = tuple[Client, Path, server.Studio]


@pytest.fixture(autouse=True)
def fast_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conf, "PBKDF2_ITERATIONS", 1000)


@pytest.fixture
def tools(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], str | None]]:
    """Replaces git/docker: records the calls (and what goes through stdin) instead of running them."""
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
    """Call with the session token AND the administrator header (Client only handles the first)."""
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


def test_page_is_branded_utilsparc_studio(studio: Studio) -> None:
    client, _, _ = studio
    _, page, _ = client.request("GET", "/", token=None)
    assert "<title>UtilsParc Studio</title>" in page
    old = "Un" + "Fab" + "ric"  # earlier product name, in pieces so that a global rename does not catch it
    assert "stuDIo" not in page and f"{old} stu" not in page and old.lower() not in page.lower()  # old name removed
    assert 'src="/static/utilsparc-studio-logo.png"' in page
    assert "Powered by" not in page  # mention removed on request
    assert 'href="#/settings"' in page and 'href="#/connections"' in page  # administration: sidebar
    assert "FAST" not in page  # FAST: possible domain name, not the tool's name
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    conn.request("GET", "/static/utilsparc-studio-logo.png", headers={"Host": f"127.0.0.1:{client.port}"})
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
    assert client.request("POST", "/api/admin/setup", {"password": "another-password"})[0] == 401
    assert admin(client, "GET", "/api/admin/settings", token)[0] == 200

    for _ in range(conf.MAX_FAILURES):
        assert client.request("POST", "/api/admin/login", {"password": "wrong-password"})[0] == 401
    status, data, _ = client.request("POST", "/api/admin/login", {"password": PASSWORD})
    assert status == 401
    assert "Too many attempts" in data["detail"]


def test_settings_require_admin_session(studio: Studio) -> None:
    client, _, _ = studio
    token = login(client)
    assert admin(client, "GET", "/api/admin/settings", None)[0] == 401
    assert admin(client, "GET", "/api/admin/settings", "made-up-token")[0] == 401
    assert admin(client, "POST", "/api/admin/settings", None, {"git": GIT_SETTINGS})[0] == 401
    assert client.request("GET", "/api/admin/settings", token=None)[0] == 403  # without a session token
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
    assert approve == "protocol=https\nhost=git.example.com\nusername=svc-di\npassword=glpat-secret-git\n\n"
    login_cmd, login_stdin = next((cmd, stdin) for cmd, stdin in tools if cmd[:2] == ["docker", "login"])
    assert login_cmd == ["docker", "login", "example.jfrog.io", "--username", "svc-di", "--password-stdin"]
    assert login_stdin == "jfrog-secret"
    assert all("secret" not in arg for cmd, _ in tools for arg in cmd)

    stored = st.settings.file.read_text(encoding="utf-8")
    assert "secret" not in stored
    assert PASSWORD not in stored
    env = client.request("GET", "/api/env")[1]
    assert env["docker_prefix"] == "dsi"
    assert env["git"] == {"enabled": True, "remote": GIT_SETTINGS["remote_template"], "branch": "main", "push": False}
    assert env["jfrog"]["target"] == "example.jfrog.io/di-docker-local"


@pytest.mark.parametrize(
    ("patch", "fragment"),
    [
        ({"git": {**GIT_SETTINGS, "remote_template": "https://git.example.com/di/app.git"}}, "{slug}"),
        ({"git": {**GIT_SETTINGS, "remote_template": "file:///tmp/{slug}"}}, "URL template"),
        ({"git": {**GIT_SETTINGS, "user_email": "not-an-email"}}, "e-mail"),
        ({"git": {**GIT_SETTINGS, "username": "svc\nprotocol=http"}}, "Git username"),
        ({"git": {**GIT_SETTINGS, "token": "a\nb"}}, "Git token"),
        ({"git": {**GIT_SETTINGS, "default_branch": "--force"}}, "Default branch"),
        ({"git": {**GIT_SETTINGS, "remote_template": "", "push": True}}, "Automatic push"),
        ({"jfrog": {**JFROG_SETTINGS, "registry": "https://example.jfrog.io"}}, "registry"),
        ({"jfrog": {**JFROG_SETTINGS, "repository": ""}}, "JFrog"),
        ({"general": {"docker_prefix": "HG S"}}, "Docker prefix"),
        ({"general": {"default_parent": "relative"}}, "full path"),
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
    wrong = {"current": "wrong", "new": "new-password-123"}
    assert admin(client, "POST", "/api/admin/password", token, wrong)[0] == 401
    right = {"current": PASSWORD, "new": "new-password-1"}
    assert admin(client, "POST", "/api/admin/password", token, right)[0] == 200
    assert admin(client, "GET", "/api/admin/settings", token)[0] == 401
    assert client.request("POST", "/api/admin/login", {"password": "new-password-1"})[0] == 200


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
    assert [s["key"] for s in job["steps"]] == ["scaffold", "git"]  # no push: disabled
    assert job["steps"][1]["status"] == "ok", job

    def git_out(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=parent / "suivi_rh", capture_output=True, text=True, encoding="utf-8", check=True
        ).stdout.strip()

    assert git_out("remote", "get-url", "origin") == "https://git.example.com/di/suivi-rh.git"
    assert git_out("config", "user.email") == "di@example.com"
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
    assert ["git", "remote", "add", "origin", "https://git.example.com/di/suivi-rh.git"] in commands
    assert commands[-1] == ["git", "push", "-u", "origin", "main"]


def test_image_reference_uses_prefixed_name_and_version(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.2.3"\n', encoding="utf-8")
    assert conf.app_version(tmp_path) == "1.2.3"
    assert conf.app_version(tmp_path / "absent") == "latest"
    assert conf.image_ref(JFROG_SETTINGS, "hgs-suivi-rh", "1.2.3") == "example.jfrog.io/di-docker-local/hgs-suivi-rh:1.2.3"
