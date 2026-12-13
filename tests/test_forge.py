"""Server-mode tests: configuration, Forgejo/Docker (simulated commands), accepted hosts, tests through the proxy."""

from __future__ import annotations

import base64
import http.client
import http.server
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from test_studio import server

forge = server.forge
deployer = server.deployer
auth = server.auth

SERVER_ENV = {
    "UTILSPARC_MODE": "server",
    "UTILSPARC_STUDIO_HOSTS": "studio.localhost, Studio.Example.com",
    "UTILSPARC_APPS_DOMAIN": "apps.example.com.",
    "UTILSPARC_PUBLIC_SCHEME": "https",
    "UTILSPARC_PUBLIC_PORT": "443",
    "UTILSPARC_REGISTRY": "registry.example.com",
    "FORGEJO_URL": "http://forgejo:3000/",
    "FORGEJO_PUBLIC_URL": "https://git.example.com",
    "FORGEJO_ORG": "di",
    "FORGEJO_USER": "utilsparc-admin",
}
TOKEN = "test-token-0123456789"


@pytest.fixture
def config(tmp_path: Path) -> forge.ServerConfig:
    token_file = tmp_path / "token"
    token_file.write_text(TOKEN + "\n", encoding="utf-8")
    cfg = forge.ServerConfig.from_env({**SERVER_ENV, "FORGEJO_TOKEN_FILE": str(token_file)})
    assert cfg is not None
    return cfg


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replaces forge.run: records each command instead of running it."""
    recorded: list[dict[str, Any]] = []

    def fake_run(cmd: list[str], log: Any, *, cwd: Path | None = None, env: Any = None, stdin: Any = None, timeout: int = 900) -> int:
        recorded.append({"cmd": cmd, "cwd": cwd, "env": env or {}, "stdin": stdin})
        return 0

    monkeypatch.setattr(forge, "run", fake_run)
    return recorded


# -- configuration


def test_local_mode_has_no_server_config() -> None:
    assert forge.ServerConfig.from_env({}) is None
    assert forge.ServerConfig.from_env({"UTILSPARC_MODE": "local"}) is None


def test_server_config_normalises_values(config: forge.ServerConfig) -> None:
    assert config.studio_hosts == ("studio.localhost", "studio.example.com")
    assert config.apps_domain == "apps.example.com"
    assert config.forgejo_url == "http://forgejo:3000"
    assert config.proxy_url == "http://caddy/"
    assert config.app_url("hgs-suivi") == "https://hgs-suivi.apps.example.com/"
    assert config.repo_url("suivi") == "https://git.example.com/di/suivi"
    assert config.image("hgs-suivi", "0.1.0") == "registry.example.com/di/hgs-suivi:0.1.0"


def test_public_url_keeps_non_default_port() -> None:
    cfg = forge.ServerConfig.from_env({"UTILSPARC_MODE": "server", "UTILSPARC_PUBLIC_PORT": "8080"})
    assert cfg is not None
    assert cfg.app_url("app") == "http://app.localhost:8080/"


# -- Forgejo and Docker


def test_missing_or_empty_token_is_a_clear_error(tmp_path: Path) -> None:
    cfg = forge.ServerConfig.from_env({"UTILSPARC_MODE": "server", "FORGEJO_TOKEN_FILE": str(tmp_path / "absent")})
    assert cfg is not None
    with pytest.raises(RuntimeError, match="Unreadable"):
        forge.Forge(cfg).token()
    (tmp_path / "empty").write_text("", encoding="utf-8")
    cfg = forge.ServerConfig.from_env({"UTILSPARC_MODE": "server", "FORGEJO_TOKEN_FILE": str(tmp_path / "empty")})
    assert cfg is not None
    with pytest.raises(RuntimeError, match="Empty"):
        forge.Forge(cfg).token()


def test_push_keeps_token_out_of_command_line(config: forge.ServerConfig, calls: list[dict[str, Any]], tmp_path: Path) -> None:
    assert forge.Forge(config).push(tmp_path, "suivi", "Initialisation", print)
    assert [c["cmd"][1] for c in calls[:2]] == ["init", "add"]
    push = calls[-1]
    assert push["cmd"] == ["git", "push", "-q", "http://forgejo:3000/di/suivi.git", "HEAD:main"]
    assert push["env"]["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert push["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert all(TOKEN not in " ".join(c["cmd"]) for c in calls)


def test_build_and_push_tags_version_and_latest(config: forge.ServerConfig, calls: list[dict[str, Any]], tmp_path: Path) -> None:
    ref = forge.Forge(config).build_and_push(tmp_path, "hgs-suivi", "0.2.0", print)
    assert ref == "registry.example.com/di/hgs-suivi:0.2.0"
    build, login, *pushes = calls
    assert build["cmd"][:3] == ["docker", "build", "-q"]
    assert "registry.example.com/di/hgs-suivi:latest" in build["cmd"]
    assert login["cmd"][-1] == "--password-stdin" and login["stdin"] == TOKEN
    assert [p["cmd"][-1] for p in pushes] == [
        "registry.example.com/di/hgs-suivi:0.2.0",
        "registry.example.com/di/hgs-suivi:latest",
    ]
    assert all(TOKEN not in " ".join(c["cmd"]) for c in calls)


def test_start_app_joins_apps_network(config: forge.ServerConfig, calls: list[dict[str, Any]]) -> None:
    assert forge.Forge(config).start_app("hgs-suivi", "img:1", print)
    run = calls[-1]["cmd"]
    assert run[:3] == ["docker", "run", "-d"]
    assert run[run.index("--network") + 1] == "utilsparc-apps"
    assert run[run.index("--name") + 1] == "hgs-suivi"
    assert "--network-alias" not in run


def test_start_app_adds_short_alias_for_the_public_address(config: forge.ServerConfig, calls: list[dict[str, Any]]) -> None:
    # Caddy sends suivi.<domain> to the "suivi" container: the alias makes the short address reachable.
    assert forge.Forge(config).start_app("hgs-suivi", "img:1", print, alias="suivi")
    run = calls[-1]["cmd"]
    assert run[run.index("--network-alias") + 1] == "suivi"
    assert run[run.index("--name") + 1] == "hgs-suivi"
    with pytest.raises(RuntimeError, match="Invalid"):
        forge.Forge(config).start_app("hgs-suivi", "img:1", print, alias="a;b")


@pytest.mark.parametrize("name", ["", "-x", "x-", "Majuscule", "a" * 64, "a;rm", "a b"])
def test_start_app_rejects_invalid_names(config: forge.ServerConfig, calls: list[dict[str, Any]], name: str) -> None:
    with pytest.raises(RuntimeError, match="Invalid"):
        forge.Forge(config).start_app(name, "img:1", print)
    assert calls == []


def test_create_repo_reports_existing_repo(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    answers = {("GET", "/orgs/di"): (200, {}), ("POST", "/orgs/di/repos"): (409, {"message": "exists"})}
    monkeypatch.setattr(platform, "api", lambda method, path, body=None, timeout=20: answers[(method, path)])
    with pytest.raises(RuntimeError, match="already exists"):
        platform.create_repo("suivi", "Suivi")
    answers[("POST", "/orgs/di/repos")] = (201, {})
    assert platform.create_repo("suivi", "Suivi") == "https://git.example.com/di/suivi"


# -- smoke tests through the proxy (Host header)


@pytest.fixture
def proxy() -> Iterator[tuple[str, list[str]]]:
    """Small server that only answers the expected host, like Caddy."""
    seen: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - API de http.server
            seen.append(self.headers.get("Host", ""))
            ok = self.headers.get("Host") == "hgs-suivi.localhost"
            self.send_response(200 if ok else 404)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/", seen
    finally:
        srv.shutdown()
        srv.server_close()


def test_fetch_and_wait_send_host_header(proxy: tuple[str, list[str]]) -> None:
    url, seen = proxy
    assert deployer.fetch(url + "health", 2, "hgs-suivi.localhost")[0] == 200
    assert deployer.fetch(url + "health", 2)[0] == 404
    assert deployer.wait_healthy(url, 5, "hgs-suivi.localhost")
    assert seen[0] == "hgs-suivi.localhost"


# -- role and commit author


def test_role_from_forgejo_teams(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    members = {"/teams/1/members/chef": 200, "/teams/2/members/marie": 200}

    def fake_api(method: str, path: str, body: Any = None, timeout: float = 20) -> tuple[int, Any]:
        if path.startswith("/users/"):
            login = path.removeprefix("/users/")
            return (404, None) if login == "unknown" else (200, {"login": login, "is_admin": login == "root"})
        if path.startswith("/orgs/di/teams"):
            return 200, [{"id": 1, "name": "Owners"}, {"id": 2, "name": "studio"}]
        return members.get(path, 404), None

    monkeypatch.setattr(platform, "api", fake_api)
    assert platform.role("root") == "admin"
    assert platform.role("chef") == "admin"
    assert platform.role("marie") == "user"
    assert platform.role("paul") is None
    assert platform.role("unknown") is None


def test_push_signs_commit_with_author(config: forge.ServerConfig, calls: list[dict[str, Any]], tmp_path: Path) -> None:
    forge.Forge(config).push(tmp_path, "suivi", "Initialisation", print, ("Jane Doe", "jane@example.com"))
    commit = next(c["cmd"] for c in calls if "commit" in c["cmd"])
    assert "user.name=Jane Doe" in commit and "user.email=jane@example.com" in commit


# -- Studio in server mode: sign-in with Forgejo accounts

MARIE = auth.User("marie", "Marie Dupont", "marie@example.com", "user")
CHEF = auth.User("chef", "IT manager", "chef@example.com", "admin")


class Web:
    """Minimal HTTP client with cookies, for the Studio in server mode."""

    def __init__(self, port: int) -> None:
        self.port = port

    def request(
        self, method: str, path: str, body: Any = None, *, cookie: str = "", csrf: str = "", host: str = "studio.localhost"
    ) -> tuple[int, Any, Any]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": host}
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-Studio-Token"] = csrf
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        ctype = resp.getheader("Content-Type", "")
        data: Any = json.loads(raw) if ctype.startswith("application/json") else raw.decode("utf-8", "replace")
        return resp.status, data, resp.headers


@pytest.fixture
def platform_studio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Web, server.Studio]]:
    for key, value in SERVER_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("FORGEJO_TOKEN_FILE", str(tmp_path / "token"))
    oauth_file = tmp_path / "oauth.json"
    oauth_file.write_text(json.dumps({"id": 1, "client_id": "client-studio", "client_secret": "secret-studio"}), encoding="utf-8")
    monkeypatch.setenv("UTILSPARC_OAUTH_FILE", str(oauth_file))
    parent = tmp_path / "apps"
    parent.mkdir()
    st = server.Studio(parent, home=tmp_path / "home")
    assert st.server_config is not None and st.auth is not None
    srv = server.make_server(st, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield Web(srv.server_address[1]), st
    finally:
        srv.shutdown()
        srv.server_close()


def login_as(st: server.Studio, user: auth.User) -> tuple[str, str]:
    assert st.auth is not None
    session = st.auth._open(user)
    return f"{auth.SESSION_COOKIE}={session.id}", session.csrf


def test_page_redirects_to_forgejo_login(platform_studio: tuple[Web, server.Studio]) -> None:
    web, _ = platform_studio
    status, _, headers = web.request("GET", "/")
    assert status == 302 and headers["Location"] == "/auth/login"
    status, _, headers = web.request("GET", "/auth/login")
    assert status == 302
    target = urlsplit(headers["Location"])
    query = parse_qs(target.query)
    assert f"{target.scheme}://{target.netloc}{target.path}" == "https://git.example.com/login/oauth/authorize"
    assert query["client_id"] == ["client-studio"]
    assert query["redirect_uri"] == ["https://studio.localhost/auth/callback"]
    assert query["code_challenge_method"] == ["S256"]
    state_cookie = headers["Set-Cookie"]
    assert f"{auth.LOGIN_COOKIE}={query['state'][0]}" in state_cookie
    assert "HttpOnly" in state_cookie and "SameSite=Lax" in state_cookie and "Secure" in state_cookie


def test_callback_opens_session(platform_studio: tuple[Web, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    web, st = platform_studio
    assert st.auth is not None
    monkeypatch.setattr(st.auth, "_exchange", lambda code, verifier: "oauth-token" if code == "code-ok" else "")
    monkeypatch.setattr(st.auth, "_userinfo", lambda token: {"preferred_username": "marie", "name": "Marie Dupont", "email": "m@e.ch"})
    monkeypatch.setattr(st.platform, "role", lambda login: "user")
    state = urlsplit(web.request("GET", "/auth/login")[2]["Location"]).query.split("state=")[1].split("&")[0]
    login_cookie = f"{auth.LOGIN_COOKIE}={state}"

    status, page, _ = web.request("GET", f"/auth/callback?code=code-ok&state=autre", cookie=login_cookie)
    assert status == 400 and "Sign-in interrupted" in page

    status, _, headers = web.request("GET", f"/auth/callback?code=code-ok&state={state}", cookie=login_cookie)
    assert status == 302 and headers["Location"] == "/"
    session_cookie = next(c for c in headers.get_all("Set-Cookie") if c.startswith(auth.SESSION_COOKIE)).split(";")[0]
    status, page, _ = web.request("GET", "/", cookie=session_cookie)
    assert status == 200
    csrf = page.split('name="studio-token" content="')[1].split('"')[0]
    status, env, _ = web.request("GET", "/api/env", cookie=session_cookie, csrf=csrf)
    assert status == 200 and env["user"] == {"login": "marie", "name": "Marie Dupont", "role": "user"}
    # the state only works once
    status, _, _ = web.request("GET", f"/auth/callback?code=code-ok&state={state}", cookie=login_cookie)
    assert status == 400


def test_callback_refuses_account_without_role(platform_studio: tuple[Web, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    web, st = platform_studio
    assert st.auth is not None
    monkeypatch.setattr(st.auth, "_exchange", lambda code, verifier: "oauth-token")
    monkeypatch.setattr(st.auth, "_userinfo", lambda token: {"preferred_username": "paul"})
    monkeypatch.setattr(st.platform, "role", lambda login: None)
    state = urlsplit(web.request("GET", "/auth/login")[2]["Location"]).query.split("state=")[1].split("&")[0]
    status, page, headers = web.request("GET", f"/auth/callback?code=c&state={state}", cookie=f"{auth.LOGIN_COOKIE}={state}")
    assert status == 403
    assert "“paul”" in page and "“studio”" in page
    assert not any(c.startswith(auth.SESSION_COOKIE) for c in headers.get_all("Set-Cookie"))


def test_api_needs_session_and_its_csrf_token(platform_studio: tuple[Web, server.Studio]) -> None:
    web, st = platform_studio
    status, data, _ = web.request("GET", "/api/env")
    assert status == 401 and data["login"] == "/auth/login"
    cookie, csrf = login_as(st, MARIE)
    assert web.request("GET", "/api/env", cookie=cookie)[0] == 403
    assert web.request("GET", "/api/env", cookie=cookie, csrf=st.token)[0] == 403
    assert web.request("GET", "/api/env", cookie=cookie, csrf=csrf)[0] == 200
    assert web.request("GET", "/api/env", cookie=cookie, csrf=csrf, host="evil.example")[0] == 400
    assert web.request("GET", "/api/env", cookie=cookie, csrf=csrf, host="studio.example.com")[0] == 200


def test_admin_settings_follow_forgejo_role(platform_studio: tuple[Web, server.Studio]) -> None:
    web, st = platform_studio
    cookie, csrf = login_as(st, MARIE)
    assert web.request("GET", "/api/admin/settings", cookie=cookie, csrf=csrf)[0] == 401
    assert web.request("POST", "/api/admin/settings", {}, cookie=cookie, csrf=csrf)[0] == 403
    cookie, csrf = login_as(st, CHEF)
    assert web.request("GET", "/api/admin/settings", cookie=cookie, csrf=csrf)[0] == 200
    assert web.request("POST", "/api/admin/setup", {"password": "x" * 12}, cookie=cookie, csrf=csrf)[0] == 404


def test_only_owner_or_admin_manage_an_app(platform_studio: tuple[Web, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    web, st = platform_studio
    assert st.platform is not None
    monkeypatch.setattr(st.platform, "container_state", lambda name: None)
    app = {"id": "a1b2c3d4e5f6", "name": "Suivi", "path": "/x", "created": "2026-12-10T10:00:00", "owner": "chef", "owner_name": "Chef DI"}
    st.registry.add(app)
    cookie, csrf = login_as(st, MARIE)
    apps = web.request("GET", "/api/apps", cookie=cookie, csrf=csrf)[1]
    assert apps[0]["can_manage"] is False
    status, data, _ = web.request("POST", f"/api/apps/{app['id']}/forget", {}, cookie=cookie, csrf=csrf)
    assert status == 403 and "created" in data["detail"]
    cookie, csrf = login_as(st, CHEF)
    assert web.request("GET", "/api/apps", cookie=cookie, csrf=csrf)[1][0]["can_manage"] is True
    assert web.request("POST", f"/api/apps/{app['id']}/forget", {}, cookie=cookie, csrf=csrf)[0] == 200
    assert st.registry.all() == []


def test_job_log_is_for_its_author_and_admins(platform_studio: tuple[Web, server.Studio]) -> None:
    web, st = platform_studio
    job = server.Job("c" * 32, [server.Step("scaffold", "Architecte", "ok")], status="ok", name="Suivi", owner="chef")
    st.creator.jobs[job.id] = job
    cookie, csrf = login_as(st, MARIE)
    status, data, _ = web.request("GET", f"/api/jobs/{job.id}", cookie=cookie, csrf=csrf)
    assert status == 403 and "Log reserved" in data["detail"]
    assert web.request("GET", "/api/jobs", cookie=cookie, csrf=csrf)[1] == []
    cookie, csrf = login_as(st, CHEF)
    status, data, _ = web.request("GET", f"/api/jobs/{job.id}", cookie=cookie, csrf=csrf)
    assert status == 200 and data["name"] == "Suivi"


def test_delete_on_the_server_removes_containers_and_studio_repo(platform_studio: tuple[Web, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    web, st = platform_studio
    assert st.platform is not None
    monkeypatch.setattr(st.platform, "container_state", lambda name: None)
    done: list[tuple[str, Any]] = []
    monkeypatch.setattr(st.platform, "remove_app", lambda name, image, log=None: done.append(("docker", name)) or True)
    monkeypatch.setattr(st.platform, "delete_repo", lambda slug: done.append(("repo", slug)) or True)
    app = {"id": "a1b2c3d4e5f6", "name": "Suivi", "slug": "suivi", "path": "/nulle-part", "created": "2026-12-10T10:00:00",
           "owner": "chef", "owner_name": "Chef DI", "container": "hgs-suivi", "image": "reg/suivi:1", "repo": "https://git/x/suivi",
           "published": "jfrog/suivi:1"}
    st.registry.add(app)
    cookie, csrf = login_as(st, MARIE)
    assert web.request("POST", f"/api/apps/{app['id']}/delete", {"confirm": "Suivi"}, cookie=cookie, csrf=csrf)[0] == 403
    cookie, csrf = login_as(st, CHEF)
    status, data, _ = web.request("POST", f"/api/apps/{app['id']}/delete", {"confirm": "Suivi"}, cookie=cookie, csrf=csrf)
    assert status == 200 and data["ok"] is True, data
    assert done == [("docker", "hgs-suivi"), ("repo", "suivi")]
    assert [i["key"] for i in data["items"] if i["status"] == "manual"] == ["published"]  # JFrog: by hand
    assert st.registry.all() == []


def test_logout_closes_session(platform_studio: tuple[Web, server.Studio]) -> None:
    web, st = platform_studio
    cookie, csrf = login_as(st, MARIE)
    status, data, headers = web.request("POST", "/auth/logout", {}, cookie=cookie, csrf=csrf)
    assert status == 200 and data["next"] == "/auth/logged-out"
    assert "Max-Age=0" in headers["Set-Cookie"]
    assert web.request("GET", "/api/env", cookie=cookie, csrf=csrf)[0] == 401
    status, page, _ = web.request("GET", "/auth/logged-out")
    assert status == 200 and "signed out" in page


def test_sessions_expire(config: forge.ServerConfig, tmp_path: Path) -> None:
    now = [1000.0]
    studio_auth = auth.Auth(forge.Forge(config), tmp_path / "oauth.json", clock=lambda: now[0])
    session = studio_auth._open(MARIE)
    assert studio_auth.get(session.id) == session
    now[0] += auth.SESSION_TTL + 1
    assert studio_auth.get(session.id) is None


def test_missing_oauth_client_gives_clear_page(platform_studio: tuple[Web, server.Studio]) -> None:
    web, st = platform_studio
    assert st.auth is not None
    st.auth.oauth_file.write_text("", encoding="utf-8")
    status, page, _ = web.request("GET", "/auth/login")
    assert status == 503 and "utilsparc.py up" in page


# -- JFrog connection (server mode)

JFROG = {"enabled": True, "registry": "faux-jfrog.example.com", "repository": "di-docker-local", "username": "svc", "token_saved": None}


def publish_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, jfrog: dict[str, Any], image: str | None) -> tuple[server.Job, server.Step, list[list[str]]]:
    commands: list[list[str]] = []
    monkeypatch.setattr(server, "stream", lambda job, cmd, cwd, timeout=900: commands.append(cmd) or 0)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "suivi"\nversion = "0.3.0"\n', encoding="utf-8")
    creator = server.Creator(server.Registry(tmp_path / "home"))
    step = server.Step("publish", "Publishing the image to JFrog")
    job = server.Job("a" * 32, [step], app={"id": "a1b2c3d4e5f6", "name": "Suivi", **({"image": image} if image else {})})
    req = {"settings": {"jfrog": jfrog}, "docker_prefix": "hgs"}
    creator._server_publish(job, step, req, tmp_path, {"installed": True, "git": False, "image": False})
    return job, step, commands


def test_server_steps_offer_jfrog_publication() -> None:
    options = {"git": True, "install": True, "gates": True, "deploy": True, "publish": True, "azure": True, "kube": True}
    keys = [s.key for s in server.Creator._server_steps({"options": options, "documents": []})]
    assert keys[-5:] == ["forge", "azure", "deploy", "publish", "kube"]


def test_jfrog_disabled_skips_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, step, commands = publish_job(tmp_path, monkeypatch, {**JFROG, "enabled": False}, "localhost:3000/di/hgs-suivi:0.3.0")
    assert step.status == "skip" and "Connections" in step.detail
    assert commands == []


def test_jfrog_reuses_forgejo_image(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    job, step, commands = publish_job(tmp_path, monkeypatch, JFROG, "localhost:3000/di/hgs-suivi:0.3.0")
    target = f"faux-jfrog.example.com/di-docker-local/hgs-{tmp_path.name.replace('_', '-')}"
    assert step.status == "ok"
    assert commands == [
        ["docker", "tag", "localhost:3000/di/hgs-suivi:0.3.0", f"{target}:0.3.0"],
        ["docker", "push", f"{target}:0.3.0"],
        ["docker", "tag", "localhost:3000/di/hgs-suivi:0.3.0", f"{target}:latest"],
        ["docker", "push", f"{target}:latest"],
    ]
    assert job.app is not None and job.app["published"] == f"{target}:0.3.0"


def test_jfrog_builds_image_without_deploy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, step, commands = publish_job(tmp_path, monkeypatch, JFROG, None)
    assert step.status == "ok"
    assert commands[0][:4] == ["docker", "build", "-q", "-t"]
    assert commands[1][2] == commands[0][4]  # the built image is the one that is tagged


# -- Azure DevOps connection (server mode): fake in-memory Azure DevOps

azdo = server.azdo
PAT = "pat-de-test-azure"


@pytest.fixture
def fake_azure() -> Iterator[tuple[str, list[tuple[str, str, Any]]]]:
    """Imitates the Azure DevOps REST API: project "DI", creation of repositories and pipelines, token checked."""
    calls: list[tuple[str, str, Any]] = []
    repos: set[str] = set()
    expected = "Basic " + base64.b64encode(f":{PAT}".encode()).decode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, status: int, data: Any, ctype: str = "application/json") -> None:
            raw = json.dumps(data).encode() if ctype == "application/json" else str(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _route(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            path = urlsplit(self.path).path
            calls.append((method, path, body))
            if self.headers.get("Authorization") != expected:
                self._send(203, "<html>Sign in</html>", "text/html")
            elif method == "GET" and path == "/hg/_apis/projects/DI":
                self._send(200, {"id": "p1", "name": "DI"})
            elif method == "GET" and path.startswith("/hg/_apis/projects/"):
                self._send(404, {"message": "unknown project"})
            elif method == "POST" and path == "/hg/DI/_apis/git/repositories":
                if body["name"] in repos:
                    self._send(409, {"message": "already exists"})
                    return
                repos.add(body["name"])
                web = f"http://azure.example/hg/DI/_git/{body['name']}"
                self._send(201, {"id": f"r-{body['name']}", "remoteUrl": web, "webUrl": web})
            elif method == "POST" and path == "/hg/DI/_apis/pipelines":
                self._send(200, {"id": 7, "_links": {"web": {"href": "http://azure.example/hg/DI/_build?definitionId=7"}}})
            else:
                self._send(404, {"message": "unknown"})

        def do_GET(self) -> None:  # noqa: N802
            self._route("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._route("POST")

        def log_message(self, *_args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/hg", calls
    finally:
        srv.shutdown()
        srv.server_close()


def test_azure_check_reports_token_and_project(fake_azure: tuple[str, list[Any]]) -> None:
    url, _ = fake_azure
    assert azdo.AzureDevOps(url, "DI", PAT).check() == (True, "Connected to Azure DevOps: project “DI”.")
    ok, message = azdo.AzureDevOps(url, "DI", "mauvais").check()
    assert not ok and "refused the token" in message
    ok, message = azdo.AzureDevOps(url, "Autre", PAT).check()
    assert not ok and "not found" in message
    ok, message = azdo.AzureDevOps("http://127.0.0.1:9/hg", "DI", PAT).check()
    assert not ok and "unreachable" in message


def test_azure_settings_verify_and_keep_token_aside(tmp_path: Path, fake_azure: tuple[str, list[Any]]) -> None:
    url, _ = fake_azure
    settings = server.conf.Settings(tmp_path)
    payload = {"azure": {"enabled": True, "url": url + "/", "project": "DI", "pipeline": True, "token": PAT}}
    values, notes = settings.update(payload, server.normalize_docker_prefix)
    assert notes == [{"ok": True, "message": "Connected to Azure DevOps: project “DI”."}]
    assert values["azure"]["url"] == url and values["azure"]["token_saved"]
    assert azdo.read_pat(tmp_path) == PAT
    assert PAT not in (tmp_path / server.conf.SETTINGS_FILE).read_text(encoding="utf-8")
    # without a new token: the current one is kept
    payload["azure"].pop("token")
    values, notes = settings.update(payload, server.normalize_docker_prefix)
    assert notes == [] and values["azure"]["token_saved"]


def test_azure_settings_need_token_when_enabled(tmp_path: Path) -> None:
    settings = server.conf.Settings(tmp_path)
    payload = {"azure": {"enabled": True, "url": "https://dev.azure.com/hg", "project": "DI", "pipeline": False}}
    with pytest.raises(server.conf.SettingsError, match="token"):
        settings.update(payload, server.normalize_docker_prefix)
    with pytest.raises(server.conf.SettingsError, match="address"):
        settings.update({"azure": {"url": "ftp://x"}}, server.normalize_docker_prefix)


def test_azure_step_creates_repo_pushes_and_pipeline(
    tmp_path: Path, config: forge.ServerConfig, fake_azure: tuple[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, calls = fake_azure
    commands: list[dict[str, Any]] = []
    monkeypatch.setattr(forge, "run", lambda cmd, log, *, cwd=None, env=None, stdin=None, timeout=900: commands.append({"cmd": cmd, "env": env or {}}) or 0)
    home = tmp_path / "home"
    azdo.save_pat(home, PAT)
    dest = tmp_path / "suivi"
    dest.mkdir()
    (dest / azdo.PIPELINE_FILE).write_text(azdo.PIPELINE_YAML, encoding="utf-8")
    creator = server.Creator(server.Registry(home), server.conf.Settings(home), forge.Forge(config))
    step = server.Step("azure", "Azure DevOps repository")
    job = server.Job("b" * 32, [step], app={"id": "a1b2c3d4e5f6", "name": "Suivi"})
    azure = {"enabled": True, "url": url, "project": "DI", "pipeline": True, "token_saved": "x"}
    req = {"settings": {"azure": azure}, "name": "Suivi", "owner": {"login": "marie", "name": "Marie", "email": "m@e.ch"}}
    creator._azure(job, step, req, dest)
    assert step.status == "ok", step.detail
    assert "pipeline created" in step.detail
    push = commands[-1]
    assert push["cmd"] == ["git", "push", "-q", "http://azure.example/hg/DI/_git/suivi", "HEAD:main"]
    assert push["env"]["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert all(PAT not in " ".join(c["cmd"]) for c in commands)
    pipeline = next(body for method, path, body in calls if path.endswith("/_apis/pipelines"))
    assert pipeline["configuration"]["repository"] == {"id": "r-suivi", "type": "azureReposGit"}
    assert job.app is not None and job.app["azure_pipeline"].endswith("definitionId=7")
    # second pass: the repository already exists
    with pytest.raises(azdo.AzureError, match="already exists"):
        creator._azure(job, step, req, dest)


def test_azure_step_skipped_when_disabled(tmp_path: Path, config: forge.ServerConfig) -> None:
    creator = server.Creator(server.Registry(tmp_path), server.conf.Settings(tmp_path), forge.Forge(config))
    step = server.Step("azure", "Azure DevOps repository")
    azure = {"enabled": False, "url": "", "project": "", "pipeline": True, "token_saved": None}
    creator._azure(server.Job("c" * 32, [step]), step, {"settings": {"azure": azure}, "name": "x"}, tmp_path)
    assert step.status == "skip" and "Connections" in step.detail


# -- Kubernetes connection (server mode): fake in-memory cluster

kube = server.kube
KUBE_TOKEN = "service-account-token"
TARGET = kube.Target(namespace="di-apps", domain="apps.example.com", ingress_class="nginx", image_auth="jfrog-pull", tls_certificate="wildcard-apps")


@pytest.fixture
def fake_kube() -> Iterator[tuple[str, dict[str, dict[str, Any]], list[tuple[str, str, str]]]]:
    """Imitates the Kubernetes API: namespace "di-apps", server-side apply, Deployment ready on the 2nd call."""
    objects: dict[str, dict[str, Any]] = {}
    calls: list[tuple[str, str, str]] = []
    reads: dict[str, int] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, status: int, data: Any) -> None:
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _guard(self) -> bool:
            if self.headers.get("Authorization") != f"Bearer {KUBE_TOKEN}":
                self._send(401, {"kind": "Status", "message": "Unauthorized"})
                return False
            if "/namespaces/di-apps/" not in self.path:
                self._send(403, {"kind": "Status", "message": "forbidden"})
                return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            calls.append(("GET", path, ""))
            if not self._guard():
                return
            if path.endswith("/deployments"):
                self._send(200, {"kind": "DeploymentList", "items": []})
            elif path in objects:
                reads[path] = reads.get(path, 0) + 1
                ready = reads[path] >= 2
                status = {"observedGeneration": 1, "updatedReplicas": 1 if ready else 0, "availableReplicas": 1 if ready else 0}
                self._send(200, {**objects[path], "metadata": {**objects[path]["metadata"], "generation": 1}, "status": status})
            else:
                self._send(404, {"kind": "Status", "message": "not found"})

        def do_PATCH(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            calls.append(("PATCH", url.path, self.headers.get("Content-Type", "")))
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            if not self._guard():
                return
            assert parse_qs(url.query) == {"fieldManager": ["utilsparc_studio"], "force": ["true"]}
            objects[url.path] = body
            self._send(200, body)

        def log_message(self, *_args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}", objects, calls
    finally:
        srv.shutdown()
        srv.server_close()


def test_kube_manifests_describe_a_routed_app() -> None:
    (dep_path, dep), (svc_path, svc), (ing_path, ing) = kube.manifests("hgs-suivi", "jfrog.example.com/di/hgs-suivi:0.3.0", TARGET)
    assert dep_path == "/apis/apps/v1/namespaces/di-apps/deployments/hgs-suivi"
    container = dep["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "jfrog.example.com/di/hgs-suivi:0.3.0"
    assert container["readinessProbe"]["httpGet"] == {"path": "/health", "port": 8000}
    assert dep["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "jfrog-pull"}]
    assert svc_path.endswith("/services/hgs-suivi") and svc["spec"]["ports"][0]["targetPort"] == 8000
    assert ing_path.endswith("/ingresses/hgs-suivi")
    assert ing["spec"]["rules"][0]["host"] == "hgs-suivi.apps.example.com"
    assert ing["spec"]["ingressClassName"] == "nginx"
    assert ing["spec"]["tls"] == [{"hosts": ["hgs-suivi.apps.example.com"], "secretName": "wildcard-apps"}]
    assert TARGET.url("hgs-suivi") == "https://hgs-suivi.apps.example.com/"
    bare = kube.manifests("x", "img", kube.Target("di-apps", "apps.example.com"))
    assert "imagePullSecrets" not in bare[0][1]["spec"]["template"]["spec"] and "tls" not in bare[2][1]["spec"]


def test_kube_check_reports_token_and_rights(fake_kube: tuple[str, Any, Any]) -> None:
    url, _, _ = fake_kube
    assert kube.Kubernetes(url, "di-apps", KUBE_TOKEN).check()[0]
    ok, message = kube.Kubernetes(url, "di-apps", "mauvais").check()
    assert not ok and "refused the token" in message
    ok, message = kube.Kubernetes(url, "autre", KUBE_TOKEN).check()
    assert not ok and "without rights" in message
    ok, message = kube.Kubernetes("http://127.0.0.1:9", "di-apps", KUBE_TOKEN).check()
    assert not ok and "unreachable" in message


def test_kube_settings_verify_and_keep_token_aside(tmp_path: Path, fake_kube: tuple[str, Any, Any]) -> None:
    url, _, _ = fake_kube
    settings = server.conf.Settings(tmp_path)
    cluster = {"enabled": True, "url": url + "/", "namespace": "di-apps", "domain": "Apps.Example.com", "token": KUBE_TOKEN}
    values, notes = settings.update({"kube": cluster}, server.normalize_docker_prefix)
    assert notes[0]["ok"] and "di-apps" in notes[0]["message"]
    assert values["kube"]["domain"] == "apps.example.com" and values["kube"]["token_saved"]
    assert kube.read_token(tmp_path) == KUBE_TOKEN
    assert KUBE_TOKEN not in (tmp_path / server.conf.SETTINGS_FILE).read_text(encoding="utf-8")
    with pytest.raises(server.conf.SettingsError, match="PEM"):
        settings.update({"kube": {**cluster, "ca": "not a certificate"}}, server.normalize_docker_prefix)
    with pytest.raises(server.conf.SettingsError, match="domain"):
        settings.update({"kube": {**cluster, "domain": ""}}, server.normalize_docker_prefix)


def test_kube_step_deploys_published_image(tmp_path: Path, config: forge.ServerConfig, fake_kube: tuple[str, Any, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    url, objects, calls = fake_kube
    monkeypatch.setattr(kube.time, "sleep", lambda _s: None)
    home = tmp_path / "home"
    kube.save_token(home, KUBE_TOKEN)
    creator = server.Creator(server.Registry(home), server.conf.Settings(home), forge.Forge(config))
    step = server.Step("kube", "Deploying to Kubernetes")
    job = server.Job("d" * 32, [step], app={"id": "a1b2c3d4e5f6", "name": "Suivi", "published": "jfrog.example.com/di/hgs-suivi:0.3.0"})
    cluster = {"enabled": True, "url": url, "namespace": "di-apps", "domain": "apps.example.com", "ingress_class": "",
               "image_auth": "", "tls_certificate": "", "token_saved": "x", "ca_saved": None}  # fmt: skip
    dest = tmp_path / "suivi"
    creator._kube(job, step, {"settings": {"kube": cluster}, "docker_prefix": "hgs"}, dest)
    assert step.status == "ok", step.detail
    assert job.app is not None and job.app["kube_url"] == "http://hgs-suivi.apps.example.com/"
    assert sorted(o["kind"] for o in objects.values()) == ["Deployment", "Ingress", "Service"]
    assert {c for m, _, c in calls if m == "PATCH"} == {"application/apply-patch+yaml"}


def test_kube_step_needs_jfrog_image(tmp_path: Path, config: forge.ServerConfig) -> None:
    home = tmp_path / "home"
    kube.save_token(home, KUBE_TOKEN)
    creator = server.Creator(server.Registry(home), server.conf.Settings(home), forge.Forge(config))
    step = server.Step("kube", "Deploying to Kubernetes")
    cluster = {"enabled": True, "url": "http://x", "namespace": "di-apps", "domain": "apps.example.com", "ingress_class": "",
               "image_auth": "", "tls_certificate": "", "token_saved": "x", "ca_saved": None}  # fmt: skip
    creator._kube(server.Job("e" * 32, [step], app={"id": "a1b2c3d4e5f6"}), step, {"settings": {"kube": cluster}, "docker_prefix": "hgs"}, tmp_path)
    assert step.status == "skip" and "JFrog" in step.detail


def test_kube_wait_ready_times_out() -> None:
    client = kube.Kubernetes("http://x", "di-apps", "t")
    client.api = lambda method, path, body=None, ctype="": (200, {"metadata": {"generation": 2}, "status": {"observedGeneration": 1}})  # type: ignore[method-assign]
    now = [0.0]

    def tick(seconds: float) -> None:
        now[0] += seconds

    assert client.wait_ready("x", timeout=10, sleep=tick, clock=lambda: now[0]) is False


# -- Forgejo accounts (Administration > Accounts)


def fake_forgejo_accounts(platform: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, Any]]:
    calls: list[tuple[str, str, Any]] = []
    users = [
        {"login": "utilsparc-admin", "full_name": "", "email": "f@x", "is_admin": True},
        {"login": "marie", "full_name": "Marie Test", "email": "m@x", "is_admin": False},
        {"login": "chef", "full_name": "Chef Test", "email": "c@x", "is_admin": False},
        {"login": "paul", "full_name": "Paul Test", "email": "p@x", "is_admin": False, "prohibit_login": True},
    ]

    def fake_api(method: str, path: str, body: Any = None, timeout: float = 20) -> tuple[int, Any]:
        calls.append((method, path, body))
        if path.startswith("/orgs/di/teams"):
            return 200, [{"id": 1, "name": "Owners"}, {"id": 2, "name": "studio"}]
        if path.startswith("/teams/1/members?"):
            return 200, [{"login": "utilsparc-admin"}, {"login": "chef"}]
        if path.startswith("/teams/2/members?"):
            return 200, [{"login": "marie"}]
        if path.startswith("/admin/users?"):
            return 200, users
        if method == "POST" and path == "/admin/users":
            return (422, {"message": "user already exists"}) if body["username"] == "marie" else (201, {})
        if method in ("PUT", "DELETE") and path.startswith("/teams/"):
            return 204, None
        if method == "PATCH" and path.startswith("/admin/users/"):
            return 200, {}
        return 404, None

    monkeypatch.setattr(platform, "api", fake_api)
    return calls


def test_list_users_with_roles(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    fake_forgejo_accounts(platform, monkeypatch)
    users = {u["login"]: u for u in platform.list_users()}
    assert "utilsparc-admin" not in users  # technical account hidden
    assert (users["chef"]["role"], users["marie"]["role"], users["paul"]["role"]) == ("admin", "user", "none")
    assert users["paul"]["active"] is False and users["marie"]["active"] is True


def test_create_user_sets_temporary_password_and_role(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    calls = fake_forgejo_accounts(platform, monkeypatch)
    password = platform.create_user("lea.test", "Lea Test", "lea@example.com", "admin")
    created = next(body for method, path, body in calls if method == "POST" and path == "/admin/users")
    assert created["password"] == password and created["must_change_password"] is True and len(password) >= 16
    assert ("PUT", "/teams/1/members/lea.test", None) in calls and ("DELETE", "/teams/2/members/lea.test", None) in calls
    with pytest.raises(RuntimeError, match="already exists"):
        platform.create_user("marie", "", "m@example.com", "user")
    for bad in ("", "-x", "a b", "utilsparc-admin"):
        with pytest.raises(ValueError):
            platform.create_user(bad, "", "x@example.com", "user")
    with pytest.raises(ValueError, match="e-mail"):
        platform.create_user("ok.login", "", "not-an-email", "user")


def test_role_none_and_deactivation(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    calls = fake_forgejo_accounts(platform, monkeypatch)
    platform.set_role("marie", "none")
    assert {(m, p) for m, p, _ in calls if p.endswith("/members/marie")} == {("DELETE", "/teams/1/members/marie"), ("DELETE", "/teams/2/members/marie")}
    platform.set_active("marie", False)
    assert calls[-1] == ("PATCH", "/admin/users/marie", {"prohibit_login": True, "login_name": "marie", "source_id": 0})
    new = platform.reset_password("marie")
    assert calls[-1][2]["password"] == new and calls[-1][2]["must_change_password"] is True


def test_deactivated_account_has_no_role(config: forge.ServerConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    platform = forge.Forge(config)
    monkeypatch.setattr(platform, "api", lambda method, path, body=None, timeout=20: (200, {"login": "x", "is_admin": True, "prohibit_login": True}))
    assert platform.role("x") is None


def test_accounts_api_for_admins_only(platform_studio: tuple[Web, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    web, st = platform_studio
    assert st.platform is not None and st.auth is not None
    fake_forgejo_accounts(st.platform, monkeypatch)
    cookie, csrf = login_as(st, MARIE)
    assert web.request("GET", "/api/admin/users", cookie=cookie, csrf=csrf)[0] == 403
    assert web.request("POST", "/api/admin/users", {"login": "x.y", "email": "x@y.ch"}, cookie=cookie, csrf=csrf)[0] == 403
    marie_session = st.auth.get(cookie.split("=", 1)[1])
    assert marie_session is not None

    cookie, csrf = login_as(st, CHEF)
    status, users, _ = web.request("GET", "/api/admin/users", cookie=cookie, csrf=csrf)
    assert status == 200 and {u["login"] for u in users} == {"marie", "chef", "paul"}
    status, data, _ = web.request("POST", "/api/admin/users", {"login": "lea.test", "name": "Lea", "email": "lea@example.com", "role": "user"}, cookie=cookie, csrf=csrf)
    assert status == 201 and data["login"] == "lea.test" and len(data["password"]) >= 16
    # changing Marie's role closes her session
    status, data, _ = web.request("POST", "/api/admin/users/marie/role", {"role": "none"}, cookie=cookie, csrf=csrf)
    assert status == 200 and data["sessions_closed"] == 1
    assert st.auth.get(marie_session.id) is None
    # one's own account is managed in Forgejo
    status, data, _ = web.request("POST", "/api/admin/users/chef/active", {"active": False}, cookie=cookie, csrf=csrf)
    assert status == 409 and "own account" in data["detail"]
    assert web.request("POST", "/api/admin/users/marie/active", {"active": "no"}, cookie=cookie, csrf=csrf)[0] == 422
    status, data, _ = web.request("POST", "/api/admin/users/paul/password", {}, cookie=cookie, csrf=csrf)
    assert status == 200 and data["password"]
