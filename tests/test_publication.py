"""v1.1: organisation identity, public addresses (Caddy, HTTPS, direct ports), AI usage indicator."""

from __future__ import annotations

import http.client
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio  # noqa: F401 - reused fixture
from test_studio_admin import admin, fast_hash, login  # noqa: F401 - reused fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_usage  # noqa: E402
import auth  # noqa: E402
import forge  # noqa: E402
import publish  # noqa: E402
import scaffold  # noqa: E402

conf = server.conf
Studio = tuple[Client, Path, server.Studio]
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
BASE = forge.ServerConfig.from_env({"MARANSOFT_MODE": "server"})
PUB = {
    "studio_host": "maransoft.example.com",
    "forgejo_host": "git.maransoft.example.com",
    "apps_domain": "maransoft.example.com",
    "https": True,
    "acme_email": "it@example.com",
}


def raw_post(client: Client, path: str, data: bytes, token: str | None, ctype: str = "image/png") -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    headers = {"Host": f"127.0.0.1:{client.port}", "X-Studio-Token": client.token, "Content-Type": ctype}
    if token:
        headers["X-Admin-Token"] = token
    conn.request("POST", path, body=data, headers=headers)
    resp = conn.getresponse()
    body = json.loads(resp.read() or b"null")
    conn.close()
    return resp.status, body


# --------------------------------------------------------------------------- settings
def test_publication_settings_are_normalised_and_checked() -> None:
    out = conf.validate_publication({"studio_host": "https://Maransoft.Example.com/", "apps_domain": "maransoft.example.com", "https": True})
    assert out["studio_host"] == "maransoft.example.com" and out["https"] is True and out["port_range"] == "20000-20999"
    with pytest.raises(conf.SettingsError, match="Port range"):
        conf.validate_publication({"port_range": "80-90"})
    with pytest.raises(conf.SettingsError, match="two different"):
        conf.validate_publication({"studio_host": "a.example.com", "forgejo_host": "a.example.com"})
    with pytest.raises(conf.SettingsError, match="HTTPS"):
        conf.validate_publication({"https": True})
    with pytest.raises(conf.SettingsError, match="localhost"):
        conf.validate_publication({"studio_host": "studio.localhost", "apps_domain": "localhost", "https": True})


def test_organization_settings_are_checked() -> None:
    org = conf.validate_organization({"color": "#1A2B3C", "contact": "support@example.com", "language": "fr"}, {"logo": "logo-1.png"})
    assert org["color"] == "#1a2b3c" and org["logo"] == "logo-1.png"  # the logo is only changed by its own endpoint
    for bad in ({"color": "blue"}, {"contact": "http://plain.example.com"}, {"language": "de"}, {"forgejo_org": "a b"}):
        with pytest.raises(conf.SettingsError):
            conf.validate_organization(bad, {})


def test_logo_upload_serving_and_removal(studio: Studio) -> None:
    client, _, st = studio
    token = login(client)
    assert raw_post(client, "/api/admin/logo", PNG, None)[0] == 401  # administrator only
    status, data = raw_post(client, "/api/admin/logo", b"<svg onload=alert(1)>", token, "image/svg+xml")
    assert status == 422 and "PNG" in data["detail"]  # SVG refused: it could carry a script
    status, data = raw_post(client, "/api/admin/logo", PNG, token)
    assert status == 201
    name = data["organization"]["logo"]
    assert name.endswith(".png") and st.settings.logo_path().read_bytes() == PNG
    env = client.request("GET", "/api/env")[1]
    assert env["org"]["logo_url"] == f"/org/{name}"
    conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=30)
    conn.request("GET", f"/org/{name}", headers={"Host": f"127.0.0.1:{client.port}"})
    resp = conn.getresponse()
    assert resp.status == 200 and resp.read() == PNG
    old = st.settings.logo_path()
    status, data = admin(client, "POST", "/api/admin/logo/remove", token, {})
    assert status == 200 and data["organization"]["logo"] == "" and not old.exists()


def test_index_page_carries_the_organisation_language_and_colour(studio: Studio) -> None:
    client, _, st = studio
    values = st.settings.load()
    values["organization"].update(color="#aa3300", language="ar")
    st.settings.update(values, server.normalize_docker_prefix)
    page = client.request("GET", "/", token=None)[1]
    assert '<meta name="org-lang" content="ar">' in page and '<meta name="org-color" content="#aa3300">' in page


# --------------------------------------------------------------------------- Caddy and addresses
def test_effective_configuration_follows_the_publication_settings() -> None:
    cfg = publish.effective(BASE, PUB)
    assert cfg.studio_hosts[0] == "maransoft.example.com" and "studio.localhost" in cfg.studio_hosts
    assert cfg.app_url("notes") == "https://notes.maransoft.example.com/"
    assert cfg.forgejo_public_url == "https://git.maransoft.example.com" and cfg.registry == "git.maransoft.example.com"
    assert publish.effective(BASE, {}) == BASE


def test_caddy_sites_http_and_https() -> None:
    local = publish.caddy_sites(BASE, {})
    assert "http://studio.localhost {" in local and "http://*.localhost {" in local and "http:// {" in local
    assert "on_demand" not in local
    text = publish.caddy_sites(publish.effective(BASE, PUB), PUB)
    assert "maransoft.example.com {\n\ttls it@example.com {\n\t\ton_demand" in text
    assert "http://studio.localhost {" in text  # no certificate for *.localhost
    assert "git.maransoft.example.com {" in text and "reverse_proxy forgejo:3000" in text
    assert "*.maransoft.example.com {" in text and "{re.app.1}:8000" in text


def test_certificates_only_for_known_addresses() -> None:
    cfg = publish.effective(BASE, PUB)
    allowed = lambda d: publish.tls_allowed(d, cfg, {"notes"})  # noqa: E731
    assert allowed("maransoft.example.com") and allowed("git.maransoft.example.com") and allowed("notes.maransoft.example.com")
    assert not allowed("other.maransoft.example.com") and not allowed("a.notes.maransoft.example.com") and not allowed("evil.com")


def test_tls_ask_endpoint_answers_caddy(studio: Studio) -> None:
    client, _, _ = studio
    status, _, _ = client.request("GET", "/internal/tls-ask?domain=anything.example.com", token=None, host="studio:8765")
    assert status != 200  # local mode: never a certificate (the host is refused before)


def test_reserved_names_cannot_be_taken_by_an_application(tmp_path: Path) -> None:
    cfg = publish.effective(BASE, {**PUB, "studio_host": "studio2.maransoft.example.com"})
    reserved = publish.reserved_labels(cfg)
    assert {"git", "studio2", "www"} <= reserved
    result = server.check_target("Git", str(tmp_path), "", "", frozenset(reserved))
    assert not result["ok"] and "reserved" in result["message"]


def test_dns_check_reports_missing_and_foreign_records() -> None:
    cfg = publish.effective(BASE, PUB)
    table = {"maransoft.example.com": ["203.0.113.5"], "git.maransoft.example.com": ["198.51.100.9"]}
    rows = publish.dns_check(cfg.studio_hosts[0], cfg.apps_domain, PUB, lambda host: table.get(host, []))
    assert [r["ok"] for r in rows] == [True, False, False]
    assert "another server" in rows[1]["note"] and "No DNS record" in rows[2]["note"]


def test_port_book_gives_each_application_a_stable_port(tmp_path: Path) -> None:
    book = publish.PortBook(tmp_path)
    a, b = book.assign("notes", 20000, 20001), book.assign("hours", 20000, 20001)
    assert {a, b} == {20000, 20001} and publish.PortBook(tmp_path).assign("notes", 20000, 20001) == a
    with pytest.raises(RuntimeError):
        book.assign("third", 20000, 20001)
    book.release("hours")
    assert book.assign("third", 20000, 20001) == b


def test_compose_override_publishes_the_direct_port(tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("t")
    platform = forge.Forge(forge.ServerConfig.from_env({"MARANSOFT_MODE": "server", "FORGEJO_TOKEN_FILE": str(token)}))
    assert "ports: !reset []" in platform.compose_override("notes", "notes", "img:1")
    platform.direct = lambda alias: ("10.0.0.5", 20007)
    assert 'ports: !override ["10.0.0.5:20007:8000"]' in platform.compose_override("notes", "notes", "img:1")


def test_sign_in_keeps_a_return_address_known_to_forgejo(tmp_path: Path) -> None:
    oauth = tmp_path / "oauth.json"
    oauth.write_text(json.dumps({"client_id": "x", "client_secret": "y", "redirect_uris": ["http://studio.localhost/auth/callback"]}))

    class Platform:
        config = publish.effective(BASE, PUB)

    sign_in = auth.Auth(Platform(), oauth)  # type: ignore[arg-type]
    # the new public address is not registered yet: the local one keeps working
    assert sign_in.redirect_uri == "http://studio.localhost/auth/callback"
    oauth.write_text(json.dumps({"client_id": "x", "client_secret": "y", "redirect_uris": [
        "https://maransoft.example.com/auth/callback", "http://studio.localhost/auth/callback"]}))
    assert sign_in.redirect_uri == "https://maransoft.example.com/auth/callback"


# --------------------------------------------------------------------------- generated applications
def test_generated_application_carries_the_organisation_identity(tmp_path: Path) -> None:
    logo = tmp_path / "logo-12345678.png"
    logo.write_bytes(PNG)
    dest = tmp_path / "app"
    brand = {"logo": str(logo), "contact": "help@example.com", "legal": "© Demo City"}
    scaffold.scaffold("Notes", "python-api", dest, organization="Demo City", brand=brand)
    page = next(dest.rglob("web/static/index.html")).read_text(encoding="utf-8")
    assert 'src="/img/org-logo.png"' in page and "© Demo City" in page and 'href="mailto:help@example.com"' in page
    assert next(dest.rglob("web/static/img/org-logo.png")).read_bytes() == PNG
    plain = tmp_path / "plain"
    scaffold.scaffold("Notes", "python-api", plain)
    page = next(plain.rglob("web/static/index.html")).read_text(encoding="utf-8")
    assert 'src="/img/logo.svg"' in page and " hidden>" in page and "{{" not in page


# --------------------------------------------------------------------------- AI usage
EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "resetsAt": 4_000_000_000,
        "unifiedWindows": {
            "five_hour": {"utilization": 0.78, "resetsAt": 4_000_000_000, "status": "allowed"},
            "seven_day": {"utilization": 0.13, "resetsAt": 4_000_600_000, "status": "allowed"},
        },
    },
}


def test_ai_usage_is_read_from_claude_code_events(tmp_path: Path) -> None:
    ai_usage.configure(tmp_path)
    assert not ai_usage.record({"type": "assistant"})
    assert ai_usage.record(EVENT)
    view = ai_usage.view()
    assert view["available"] and view["windows"]["five_hour"]["percent"] == 78 and view["windows"]["seven_day"]["percent"] == 13
    ai_usage.configure(tmp_path)  # kept across a restart
    assert ai_usage.view()["windows"]["five_hour"]["percent"] == 78
    # a window whose reset time has passed starts again from zero
    assert ai_usage.view(now=4_000_000_100)["windows"]["five_hour"]["percent"] == 0


def test_ai_usage_endpoint(studio: Studio, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _ = studio
    started: list[bool] = []
    monkeypatch.setattr(ai_usage, "start_probe", lambda force=False, env=None: started.append(force) or False)
    ai_usage.record(EVENT)
    status, data, _ = client.request("GET", "/api/ai-usage")
    assert status == 200 and data["windows"]["five_hour"]["percent"] == 78 and data["can_refresh"]
    assert client.request("POST", "/api/ai-usage/refresh", {})[0] == 200 and started == [False, True]


# --------------------------------------------------------------------------- code view
def test_code_view_lists_reads_and_shows_history(tmp_path: Path) -> None:
    import subprocess

    import codeview

    folder = tmp_path / "app"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "main.py").write_bytes(b"print('hi')\n")
    (folder / "logo.png").write_bytes(PNG)
    git = ["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "First version"], check=True)
    subprocess.run([*git, "remote", "add", "origin", "https://user:secret@git.example.com/di/app.git"], check=True)
    assert [f["path"] for f in codeview.tree(folder)["files"]] == ["logo.png", "src/main.py"]
    assert codeview.read(folder, "src/main.py")["text"] == "print('hi')\n"
    assert codeview.read(folder, "logo.png")["reason"] == "binary"
    for bad in ("../secret.txt", "/etc/passwd", "C:/Windows/win.ini", ".git/config"):
        with pytest.raises(ValueError):
            codeview.read(folder, bad)
    hist = codeview.history(folder)
    assert hist["commits"][0]["subject"] == "First version"
    assert hist["remote"] == "https://git.example.com/di/app"  # credentials never shown
    assert "print('hi')" in codeview.show(folder, hist["commits"][0]["hash"])["text"]
    with pytest.raises(ValueError):
        codeview.show(folder, "HEAD; rm -rf /")
    assert codeview.web_url("git@github.com:org/repo.git") == "https://github.com/org/repo"


# --------------------------------------------------------------------------- technical name chosen by hand
def test_technical_name_can_be_chosen(tmp_path: Path) -> None:
    computed = server.check_target("Suivi des demandes", str(tmp_path), "", "ael")
    assert computed["ok"] and computed["tech"] == computed["computed"] and not computed["generated"]
    chosen = server.check_target("Suivi des demandes", str(tmp_path), "", "ael", tech_name="Ael-Tickets")
    assert chosen["ok"] and chosen["tech"] == "ael_tickets" and chosen["dest"] == str(tmp_path / "ael_tickets")
    bad = server.check_target("Suivi", str(tmp_path), "", "", tech_name="9 lives!")
    assert not bad["ok"] and bad["field"] == "tech"
    # a name without Latin letters: the computed identifier is flagged, a chosen one replaces it
    arabic = server.check_target("متابعة الطلبات", str(tmp_path), "", "")
    assert arabic["ok"] and arabic["generated"] and arabic["tech"].startswith("app_")
    assert server.check_target("متابعة الطلبات", str(tmp_path), "", "", tech_name="requests")["tech"] == "requests"
    assert not server.check_target("Git", str(tmp_path), "", "", frozenset({"git"}), tech_name="git")["ok"]
    req = server.validate_create({"name": "متابعة", "parent": str(tmp_path), "tech": "ael_requests"})
    assert req["tech"] == "ael_requests" and req["dest"] == str(tmp_path / "ael_requests")


def test_workstation_saves_the_server_addresses_and_checks_their_dns(studio: Studio, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, st = studio
    token = login(client)
    status, data = admin(client, "POST", "/api/admin/publication/check", token, {})
    assert status == 422 and "Studio address" in data["detail"]  # nothing saved yet
    payload = admin(client, "GET", "/api/admin/settings", token)[1]
    payload["publication"] = {**payload["publication"], **PUB}
    status, data = admin(client, "POST", "/api/admin/settings", token, payload)
    assert status == 200, data
    assert st.settings.load()["publication"]["studio_host"] == "maransoft.example.com"
    monkeypatch.setattr(publish, "_resolve", lambda host: ["203.0.113.5"])
    monkeypatch.setattr(publish.dns_check, "__defaults__", (publish._resolve,))
    status, data = admin(client, "POST", "/api/admin/publication/check", token, {})
    assert status == 200 and [r["role"] for r in data["rows"]][:2] == ["Studio", "Forgejo"]
    assert all(r["ok"] for r in data["rows"])


def test_deployment_takes_the_domain_as_options(monkeypatch: pytest.MonkeyPatch) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
    import maransoft

    seen: list[Any] = []
    monkeypatch.setattr(maransoft, "up", lambda changes=None: seen.append(changes) or 0)
    assert maransoft.main(["up", "--domain", "MaranSoft.Example.com.", "--https", "--acme-email", "it@example.com"]) == 0
    assert seen == [{"studio_host": "maransoft.example.com", "forgejo_host": "git.maransoft.example.com",
                     "apps_domain": "maransoft.example.com", "acme_email": "it@example.com", "https": True}]
    with pytest.raises(SystemExit):
        maransoft.main(["status", "--domain", "example.com"])


def test_studio_image_carries_the_whole_claude_code_plugin() -> None:
    """The Writer and Developer agents read skills/ in the image: a missing folder breaks them on a server."""
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "deploy" / "studio.Dockerfile").read_text(encoding="utf-8")
    for folder in ("skills", "agents", "commands", "hooks", ".claude-plugin", "scripts", "templates", "studio"):
        assert (root / folder).is_dir()
        assert f"COPY {folder} ./{folder}" in dockerfile, folder
