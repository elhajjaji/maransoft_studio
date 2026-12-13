"""Studio tests (local HTTP server): security, name check, full creation."""

from __future__ import annotations

import http.client
import json
import re
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "studio"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402
from docgen import make_docx  # noqa: E402


class Client:
    def __init__(self, port: int, token: str) -> None:
        self.port = port
        self.token = token

    def request(
        self, method: str, path: str, body: Any = None, *, token: str | None = "default", host: str | None = None
    ) -> tuple[int, Any, dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-Studio-Token"] = self.token if token == "default" else token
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
        return resp.status, data, dict(resp.getheaders())


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[tuple[Client, Path, server.Studio]]:
    parent = tmp_path / "apps"
    parent.mkdir()
    st = server.Studio(parent, home=tmp_path / "home")
    srv = server.make_server(st, 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield Client(srv.server_address[1], st.token), parent, st
    finally:
        srv.shutdown()
        srv.server_close()


def test_index_injects_token_and_security_headers(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, st = studio
    status, page, headers = client.request("GET", "/", token=None)
    assert status == 200
    assert f'content="{st.token}"' in page
    assert "{{token}}" not in page
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_serves_shared_design_system_and_static_files(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    for path, ctype in (
        ("/shared/tokens.css", "text/css"),
        ("/shared/theme.js", "text/javascript"),
        ("/shared/logo.svg", "image/svg+xml"),
        ("/static/studio.js", "text/javascript"),
        ("/static/early-theme.js", "text/javascript"),
    ):
        status, _, headers = client.request("GET", path, token=None)
        assert status == 200, path
        assert headers["Content-Type"].startswith(ctype), path


def _raw(client: Client, path: str, headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{client.port}", **(headers or {})})
    resp = conn.getresponse()
    resp.body = resp.read()  # type: ignore[attr-defined]
    conn.close()
    return resp


def test_help_section_embeds_demo_video(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    _, page, headers = client.request("GET", "/", token=None)
    assert 'href="#/help"' in page  # "Help and demo" page of the sidebar
    assert 'src="/static/help/demo.mp4"' in page
    assert page.count('data-t="') >= 2 * 7  # chapters + transcript (7 parts)
    assert 'id="demo-lang"' in page  # voice and subtitles selector
    help_section = page.split('id="help-title"')[1].split("</section>")[0]
    for chapter in ("Meet UtilsParc Studio", "Example 1: contractor time tracker", "Example 2: task calendar", "Example 3: maths games for children", "Open source, Apache 2.0"):
        assert chapter in help_section  # introduction, the three examples, outro
    assert "media-src 'self'" in headers["Content-Security-Policy"]
    poster = _raw(client, "/static/help/demo-poster.jpg")
    assert poster.status == 200
    assert poster.getheader("Content-Type") == "image/jpeg"


def test_demo_video_supports_range_requests(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    size = (server.STATIC_DIR / "help" / "demo.mp4").stat().st_size
    full = _raw(client, "/static/help/demo.mp4")
    assert full.status == 200
    assert full.getheader("Content-Type") == "video/mp4"
    assert full.getheader("Accept-Ranges") == "bytes"
    assert len(full.body) == size  # type: ignore[attr-defined]
    part = _raw(client, "/static/help/demo.mp4", {"Range": "bytes=100-199"})
    assert part.status == 206
    assert part.getheader("Content-Range") == f"bytes 100-199/{size}"
    assert part.body == full.body[100:200]  # type: ignore[attr-defined]
    tail = _raw(client, "/static/help/demo.mp4", {"Range": "bytes=-10"})
    assert tail.status == 206
    assert tail.body == full.body[-10:]  # type: ignore[attr-defined]
    assert _raw(client, "/static/help/demo.mp4", {"Range": f"bytes={size}-"}).status == 416
    assert _raw(client, "/static/help/demo.mp4", {"Range": "pages=1"}).status == 416


@pytest.mark.parametrize("lang", ["en", "fr", "ar", "es", "it", "pt", "ru", "hi", "zh"])
def test_demo_has_voice_and_subtitles_per_language(studio: tuple[Client, Path, server.Studio], lang: str) -> None:
    client, _, _ = studio
    voice = _raw(client, f"/static/help/demo.{lang}.m4a")
    assert voice.status == 200
    assert voice.getheader("Content-Type") == "audio/mp4"
    assert voice.getheader("Accept-Ranges") == "bytes"  # seekable in the browser
    assert _raw(client, f"/static/help/demo.{lang}.m4a", {"Range": "bytes=0-9"}).status == 206
    subtitles = _raw(client, f"/static/help/demo.{lang}.vtt")
    assert subtitles.status == 200
    assert subtitles.getheader("Content-Type") == "text/vtt; charset=utf-8"
    assert subtitles.body.decode("utf-8").startswith("WEBVTT\n\n1\n00:00:")  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "path", ["/static/help/../server.py", "/static/help/demo.exe", "/static/other/demo.mp4", "/static/help/demo.xyz.m4a", "/static/help/demo.de.vtt"]
)
def test_help_assets_are_whitelisted(studio: tuple[Client, Path, server.Studio], path: str) -> None:
    client, _, _ = studio
    assert _raw(client, path).status == 404


@pytest.mark.parametrize(
    "path", ["/static/../server.py", "/static/%2e%2e/server.py", "/shared/../server.py", "/shared/app.js", "/server.py"]
)
def test_refuses_path_traversal(studio: tuple[Client, Path, server.Studio], path: str) -> None:
    client, _, _ = studio
    status, _, _ = client.request("GET", path, token=None)
    assert status == 404


def test_rejects_foreign_host(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    status, _, _ = client.request("GET", "/api/env", host="evil.example:80")
    assert status == 400


@pytest.mark.parametrize("token", [None, "fake-token"])
def test_api_requires_session_token(studio: tuple[Client, Path, server.Studio], token: str | None) -> None:
    client, _, _ = studio
    assert client.request("GET", "/api/apps", token=token)[0] == 403
    assert client.request("POST", "/api/create", {"name": "X"}, token=token)[0] == 403


def test_env_and_templates(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    status, env, _ = client.request("GET", "/api/env")
    assert status == 200
    assert env["tools"]["python"]["ok"] is True
    assert env["default_parent"] == str(parent)
    assert "prune" in env["accents"]
    status, templates, _ = client.request("GET", "/api/templates")
    assert status == 200
    assert templates[0]["id"] == "python-api"
    assert templates[0]["title"] == "Python web application"


def test_env_proposes_app_docker_prefix(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _ = studio
    monkeypatch.delenv(server.DOCKER_PREFIX_ENV, raising=False)
    assert client.request("GET", "/api/env")[1]["docker_prefix"] == "app"
    monkeypatch.setenv(server.DOCKER_PREFIX_ENV, "dsi")
    assert client.request("GET", "/api/env")[1]["docker_prefix"] == "dsi"


def test_create_uses_custom_docker_prefix(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    options = {"git": False, "install": False, "gates": False, "deploy": False}
    body = {"name": "Suivi RH", "parent": str(parent), "docker_prefix": "dsi", "options": options}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    assert wait_job(client, job["id"])["status"] == "ok"
    assert (parent / "suivi_rh" / "docker-compose.yml").read_text(encoding="utf-8").startswith("name: dsi-suivi-rh\n")


def test_check_reports_slug_and_conflicts(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    _, ok, _ = client.request("GET", f"/api/check?name=Suivi%20D%C3%A9mo&parent={parent}")
    assert ok["ok"] is True
    assert ok["tech"] == ok["package"] == "suivi_demo"
    assert ok["slug"] == "suivi-demo"  # Docker, address, repository
    assert ok["dest"] == str(parent / "suivi_demo")
    (parent / "suivi_demo").mkdir()
    (parent / "suivi_demo" / "x.txt").write_text("x", encoding="utf-8")
    _, taken, _ = client.request("GET", f"/api/check?name=Suivi%20D%C3%A9mo&parent={parent}")
    assert taken["ok"] is False
    assert "already exists" in taken["message"]
    _, empty, _ = client.request("GET", f"/api/check?name=%21%21&parent={parent}")
    assert empty["ok"] is False
    _, relative, _ = client.request("GET", "/api/check?name=App&parent=relatif")
    assert relative["field"] == "parent"

    # Full path edited: the last folder is the technical name; a missing parent will be created.
    folder = parent / "new" / "ael_frais"
    _, chosen, _ = client.request("GET", f"/api/check?name=Frais&folder={quote(str(folder))}")
    assert chosen["ok"] is True and chosen["tech"] == "ael_frais" and "will be created" in chosen["message"]
    _, bad, _ = client.request("GET", f"/api/check?name=Gestion%20des%20frais&folder={quote(str(parent / 'Mon App'))}")
    assert bad["ok"] is False and bad["field"] == "parent" and "gestion_frais" in bad["message"]


def test_technical_name_is_short_and_carries_the_trigram() -> None:
    assert server.scaffold.technical_name("Application de gestion des frais") == "gestion_frais"
    assert server.scaffold.technical_name("Application de gestion des frais", "ael") == "ael_gestion_frais"
    assert server.scaffold.technical_name("Expense management application", "ael") == "ael_expense_management"
    assert server.scaffold.technical_name("The tool for the expenses of the team") == "expenses_team"
    arabic = server.scaffold.technical_name("حجز قاعات الاجتماعات", "ael")
    assert re.fullmatch(r"ael_app_[0-9a-f]{6}", arabic) and arabic == server.scaffold.technical_name("حجز قاعات الاجتماعات", "AEL")
    assert re.fullmatch(r"app_[0-9a-f]{6}", server.scaffold.technical_name("预订会议室"))
    with pytest.raises(ValueError):
        server.scaffold.technical_name("!!! ---")
    assert server.scaffold.technical_name("AEL gestion des frais", "AEL") == "ael_gestion_frais"  # no duplicate
    assert server.scaffold.technical_name("Suivi d'interventions Synaltic - MVP") == "suivi_interventions_synaltic_mvp"
    assert server.scaffold.technical_name("2026 budget") == "app_2026_budget"
    assert len(server.scaffold.technical_name("Gestion " + "tres longue " * 10)) <= server.scaffold.TECH_MAX
    assert server.scaffold.trigram_from("Abderrahman El-Hajjaji") == "AEL"
    assert server.scaffold.trigram_from("Jeanne Dupont") == "JDU"
    assert server.scaffold.trigram_from("admin") == ""


def test_trigram_prefixes_the_folder_of_new_apps(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, st = studio
    values = st.settings.load()
    values["general"]["trigram"] = "jdu"
    st.settings.update(values, server.normalize_docker_prefix)
    assert client.request("GET", "/api/env")[1]["trigram"] == "JDU"
    _, ok, _ = client.request("GET", f"/api/check?name=Application%20de%20gestion%20des%20frais&parent={quote(str(parent))}")
    assert ok["dest"] == str(parent / "jdu_gestion_frais") and ok["slug"] == "jdu-gestion-frais"


def wait_job(client: Client, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        _, job, _ = client.request("GET", f"/api/jobs/{job_id}")
        if job["status"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("creation took too long")


def test_create_generates_app_and_registers_it(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    options = {"git": False, "install": False, "gates": False, "deploy": False}
    body = {"name": "Suivi RH", "parent": str(parent), "description": "Leave tracking.", "accent": "prune", "options": options}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    assert [s["key"] for s in job["steps"]] == ["scaffold"]
    job = wait_job(client, job["id"])
    assert job["status"] == "ok", job
    page = (parent / "suivi_rh" / "src" / "suivi_rh" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'data-default-accent="prune"' in page
    assert "image: app-suivi-rh:dev" in (parent / "suivi_rh" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "Leave tracking." in page

    _, apps, _ = client.request("GET", "/api/apps")
    assert [a["name"] for a in apps] == ["Suivi RH"]
    assert apps[0]["exists"] is True
    assert apps[0]["url"] is None

    status, again, _ = client.request("POST", "/api/create", body)
    assert status == 409
    assert "already exists" in again["detail"]

    status, _, _ = client.request("POST", f"/api/apps/{apps[0]['id']}/forget", {})
    assert status == 200
    assert client.request("GET", "/api/apps")[1] == []
    assert (parent / "suivi_rh").is_dir()


def test_delete_purges_docker_folder_and_list(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    body = {"name": "A purger", "parent": str(parent), "options": {"git": True, "install": False, "gates": False, "deploy": False}}
    assert wait_job(client, client.request("POST", "/api/create", body)[1]["id"])["status"] in ("ok", "warn")
    app = client.request("GET", "/api/apps")[1][0]
    folder = parent / "purger"
    (folder / ".git" / "objects").mkdir(parents=True, exist_ok=True)
    (folder / ".git" / "objects" / "read-only").write_text("x", encoding="utf-8")
    (folder / ".git" / "objects" / "read-only").chmod(0o444)  # like git objects on Windows
    composed: list[list[str]] = []
    monkeypatch.setattr(server.deployer, "compose", lambda root, args, log, env=None, timeout=1200: composed.append(args) or 0)
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: None)

    status, plan, _ = client.request("POST", f"/api/apps/{app['id']}/delete", {"dry_run": True})
    assert status == 200 and [i["key"] for i in plan["items"]] == ["docker", "folder", "registry"]
    assert folder.is_dir() and composed == []  # the preview deletes nothing

    status, data, _ = client.request("POST", f"/api/apps/{app['id']}/delete", {"confirm": "a purger"})
    assert status == 422 and "exact application name" in data["detail"]

    status, data, _ = client.request("POST", f"/api/apps/{app['id']}/delete", {"confirm": "A purger"})
    assert status == 200 and data["ok"] is True, data
    assert composed == [["down", "-v", "--remove-orphans", "--rmi", "local"]]
    assert not folder.exists()
    assert client.request("GET", "/api/apps")[1] == []


def test_delete_keeps_docker_shared_with_another_app(studio: tuple[Client, Path, server.Studio], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    for base in (parent, tmp_path / "elsewhere"):  # same folder name, so same Docker project
        (base / "twin" / ".harness").mkdir(parents=True)
    st.registry.add({"id": "aaaaaaaaaaaa", "name": "Twin", "path": str(parent / "twin"), "created": "2026-12-10T10:00:00"})
    st.registry.add({"id": "bbbbbbbbbbbb", "name": "Twin bis", "path": str(tmp_path / "elsewhere" / "twin"), "created": "2026-12-10T10:00:00"})
    monkeypatch.setattr(server.deployer, "compose", lambda *a, **k: pytest.fail("docker compose down must not be run"))
    status, data, _ = client.request("POST", "/api/apps/bbbbbbbbbbbb/delete", {"confirm": "Twin bis"})
    assert status == 200 and data["ok"] is True, data
    docker = next(i for i in data["items"] if i["key"] == "docker")
    assert docker["status"] == "skip" and "Twin" in docker["detail"]
    assert not (tmp_path / "elsewhere" / "twin").exists() and (parent / "twin").is_dir()
    assert [a["id"] for a in st.registry.all()] == ["aaaaaaaaaaaa"]


def test_delete_refuses_a_folder_not_made_by_the_studio(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, st = studio
    (parent / "perso").mkdir()
    st.registry.add({"id": "0123456789ab", "name": "Perso", "path": str(parent / "perso"), "created": "2026-12-10T10:00:00"})
    status, data, _ = client.request("POST", "/api/apps/0123456789ab/delete", {"confirm": "Perso"})
    assert status == 409 and "safety" in data["detail"]
    assert (parent / "perso").is_dir() and st.registry.get("0123456789ab")
    st.registry.add({"id": "0123456789ab", "name": "Perso", "path": str(server.PLUGIN_ROOT), "created": "2026-12-10T10:00:00"})
    assert client.request("POST", "/api/apps/0123456789ab/delete", {"dry_run": True})[0] == 409


@pytest.mark.parametrize(
    ("patch", "status"),
    [
        ({"accent": "fuchsia"}, 422),
        ({"template": "_secret"}, 422),
        ({"description": "x" * 241}, 422),
        ({"options": {"git": "yes"}}, 422),
        ({"name": 42}, 422),
        ({"docker_prefix": "HG S"}, 422),
        ({"docker_prefix": 3}, 422),
    ],
)
def test_create_validates_payload(studio: tuple[Client, Path, server.Studio], patch: dict[str, Any], status: int) -> None:
    client, parent, _ = studio
    body = {"name": "Valide", "parent": str(parent), **patch}
    code, data, _ = client.request("POST", "/api/create", body)
    assert code == status
    assert data["detail"]
    assert not (parent / "valide").exists()


def upload(client: Client, name: str, data: bytes) -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    conn.request(
        "POST",
        "/api/upload",
        body=data,
        headers={
            "Host": f"127.0.0.1:{client.port}",
            "X-Studio-Token": client.token,
            "X-File-Name": quote(name),
            "Content-Type": "application/octet-stream",
        },
    )
    resp = conn.getresponse()
    payload = json.loads(resp.read())
    conn.close()
    return resp.status, payload


def test_upload_suggests_name_and_create_imports_sources(studio: tuple[Client, Path, server.Studio], tmp_path: Path) -> None:
    client, parent, st = studio
    docx = make_docx(
        tmp_path / "cdc.docx",
        [
            ("title", "Cahier des charges – Suivi des interventions"),
            ("p", "Les gestionnaires suivent les interventions des prestataires, de la demande à la validation du rapport."),
        ],
    )
    status, doc = upload(client, "CDC interventions.docx", docx.read_bytes())
    assert status == 201
    assert doc["status"] == "ok"
    assert doc["suggest"]["name"] == "Suivi des interventions"
    assert doc["suggest"]["description"].startswith("Les gestionnaires suivent")
    assert "path" not in doc

    body = {
        "name": "Suivi des interventions",
        "parent": str(parent),
        "documents": [doc["id"]],
        "options": {"git": False, "install": False, "gates": False, "deploy": False},
    }
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202
    assert [s["key"] for s in job["steps"]] == ["scaffold", "sources"]
    job = wait_job(client, job["id"])
    assert job["status"] == "ok", job
    sources = parent / "suivi_interventions" / ".harness" / "specs" / "sources"
    assert (sources / "CDC interventions.docx").exists()
    assert "Suivi des interventions" in (sources / "INDEX.md").read_text(encoding="utf-8")

    status, _, _ = client.request("POST", f"/api/uploads/{doc['id']}/remove", {})
    assert status == 200
    assert not st.uploads


def test_upload_rejects_unknown_document_and_empty_file(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    assert upload(client, "empty.txt", b"")[0] == 422
    status, data, _ = client.request("POST", "/api/create", {"name": "X", "parent": str(parent), "documents": ["0" * 16]})
    assert status == 422
    assert "Unknown document" in data["detail"]


def test_upload_requires_token(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    assert client.request("POST", "/api/upload", {"x": 1}, token=None)[0] == 403


def test_unknown_app_and_job_return_404(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    assert client.request("GET", "/api/jobs/" + "0" * 32)[0] == 404
    assert client.request("POST", "/api/apps/" + "0" * 12 + "/run", {})[0] == 404


def test_admin_pages_never_hide_the_whole_page() -> None:
    """<body data-admin> states the rights: toggling the administration blocks must only target the Administration page."""
    js = (server.STATIC_DIR / "studio.js").read_text(encoding="utf-8")
    assert 'querySelectorAll("[data-admin]")' not in js
    assert 'querySelectorAll(".fs-page [data-admin]")' in js


def test_storage_measures_each_app_and_counts_uses(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    body = {"name": "Measured", "parent": str(parent), "options": {"git": False, "install": False, "gates": False, "deploy": False}}
    assert wait_job(client, client.request("POST", "/api/create", body)[1]["id"])["status"] == "ok"
    folder = parent / "measured"
    (folder / ".venv").mkdir()
    (folder / ".venv" / "lib.bin").write_bytes(b"x" * 5000)
    project = server.deployer.project_name(folder)
    usage = {
        "Images": [
            {"Repository": project, "Tag": "dev", "Size": "237MB", "UniqueSize": "59.5MB"},
            {"Repository": f"{project}-v2", "Tag": "dev", "Size": "237MB", "UniqueSize": "59.5MB"},  # autre application
        ],
        "Containers": [{"Names": f"{project}-api-1", "Image": f"{project}:dev", "State": "running", "Size": "1kB (virtual 237MB)", "Labels": f"com.docker.compose.project={project}"}],
        "Volumes": [{"Name": f"{project}_data", "Size": "1.5MB", "Labels": f"com.docker.compose.project={project}"}],
    }
    monkeypatch.setattr(server, "docker_usage", lambda: usage)
    monkeypatch.setattr(server, "open_path", lambda path, target: None)
    app_id = client.request("GET", "/api/apps")[1][0]["id"]
    assert client.request("POST", f"/api/apps/{app_id}/open", {"target": "folder"})[0] == 200

    status, data, _ = client.request("GET", "/api/storage")
    assert status == 200 and data["docker"] is True
    app = data["apps"][0]
    assert app["folder"]["venv"] == 5000 and app["folder"]["code"] > 0
    assert [i["name"] for i in app["docker"]["images"]] == [f"{project}:dev"]
    assert app["docker"]["volumes"][0]["size"] == 1_500_000 and app["running"] is True
    assert app["opens"] == 1 and app["runs"] == 0 and app["last_used"]
    assert app["freeable"] == sum(app["folder"].values()) + 59_500_000 + 1_500_000
    assert server.parse_size("59.52kB") == 59_520 and server.parse_size("0B") == 0 and server.parse_size("?") == 0


def test_space_page_is_in_the_navigation() -> None:
    page = (PLUGIN / "studio" / "static" / "index.html").read_text(encoding="utf-8")
    script = (PLUGIN / "studio" / "static" / "studio.js").read_text(encoding="utf-8")
    assert 'href="#/space"' in page and 'data-page="space"' in page
    assert 'space: "space"' in script and "/api/storage" in script


def test_user_guide_and_architecture_are_served(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    _, page, _ = client.request("GET", "/", token=None)
    assert 'href="#/guide"' in page and 'src="/static/guide/architecture.svg"' in page
    for name, ctype, needle in (
        ("guide/user-guide.md", "text/markdown", b"Embedded Forgejo"),
        ("guide/architecture.svg", "image/svg+xml", b"Docker image registry"),
    ):
        conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
        conn.request("GET", f"/static/{name}", headers={"Host": f"127.0.0.1:{client.port}"})
        resp = conn.getresponse()
        assert resp.status == 200 and resp.getheader("Content-Type").startswith(ctype)
        assert needle in resp.read()


def test_user_guide_exists_in_every_interface_language(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    guide = PLUGIN / "studio" / "static" / "guide"
    english = (guide / "user-guide.md").read_text(encoding="utf-8")
    shape = lambda md: ([line.split(" ")[0] for line in md.splitlines() if line.startswith("#")],  # noqa: E731
                        md.count("```"), md.count("`"))
    langs = sorted(p.stem for p in (PLUGIN / "studio" / "static" / "i18n").glob("*.json"))
    assert len(langs) == 8
    for lang in langs:
        md = (guide / f"user-guide.{lang}.md").read_text(encoding="utf-8")
        assert shape(md) == shape(english), lang  # same sections, same code, nothing dropped
        assert md.splitlines()[2] != english.splitlines()[2], lang  # translated, not copied
        assert "<text" in (guide / f"architecture.{lang}.svg").read_text(encoding="utf-8")
        for name in (f"user-guide.{lang}.md", f"architecture.{lang}.svg"):
            conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
            conn.request("GET", f"/static/guide/{name}", headers={"Host": f"127.0.0.1:{client.port}"})
            assert conn.getresponse().status == 200, name


def test_organization_and_team_are_configurable(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, st = studio
    env = client.request("GET", "/api/env")[1]
    assert env["organization"] == "My organisation" and env["team"] == "My team"
    values = st.settings.load()
    values["general"].update(organization="Demo City", team="Digital workshop")
    st.settings.update(values, server.normalize_docker_prefix)
    env = client.request("GET", "/api/env")[1]
    assert env["organization"] == "Demo City" and env["team"] == "Digital workshop"


def test_stopping_an_app_on_windows_kills_its_whole_process_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows, terminate() only stopped uv: uvicorn stayed alive and blocked deleting the folder."""
    import subprocess

    killed: list[Any] = []
    monkeypatch.setattr(server.sys, "platform", "win32")
    monkeypatch.setattr(server, "kill_tree", killed.append)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        runner = server.Runner()
        runner.procs["a1"] = (proc, 1234)
        runner.stop("a1")
        assert killed == [proc] and "a1" not in runner.procs
    finally:
        proc.kill()
        proc.wait()
