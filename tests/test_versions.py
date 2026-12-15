"""Versions of an application: list, one-gesture change, going back (code, description, image) and purge."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_studio import Client, server, studio, wait_job  # noqa: F401  (studio: shared fixture)
from test_studio_evolve import agent, built_app

import versions


def git(dest: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=dest, capture_output=True, text=True, check=True).stdout


def make_release(client: Client, app: dict[str, Any], monkeypatch: pytest.MonkeyPatch, text: str, files: dict[str, str]) -> None:
    agent(monkeypatch, [], files)
    status, job, _ = client.request("POST", f"/api/apps/{app['id']}/change", {"kind": "ajout", "text": text})
    assert status == 202, job
    assert wait_job(client, job["id"])["status"] == "ok"


def test_change_records_the_request_and_integrates_it_in_one_call(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    app, dest = built_app(client, parent, monkeypatch)  # one request already saved, not integrated
    make_release(client, app, monkeypatch, "Show the loans as a table too.", {"table.py": "T = 1\n"})
    app = client.request("GET", "/api/apps")[1][0]
    assert app["brief_pending"] == 0 and app["brief_versions"] == 3
    assert (dest / "table.py").exists()

    status, problem, _ = client.request("POST", f"/api/apps/{app['id']}/change", {"kind": "ajout", "text": ""})
    assert status == 422 and problem["detail"]
    status, problem, _ = client.request("POST", f"/api/apps/{app['id']}/change", {"kind": "origine", "text": "A complete new description of the loans application."})
    assert status == 422


def test_versions_are_read_from_git_with_their_requests(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    app, _ = built_app(client, parent, monkeypatch)
    make_release(client, app, monkeypatch, "Show the loans as a table too.", {"table.py": "T = 1\n"})
    data = client.request("GET", f"/api/apps/{app['id']}/versions")[1]
    assert data["server"] is False and data["agent"] is True and set(data["kinds"]) == {"ajout", "suppression", "correction", "amelioration"}
    listed = data["versions"]
    assert [v["version"] for v in listed] == ["0.1.1", "0.1.0"]  # newest first
    assert listed[0]["live"] and not listed[1]["live"] and listed[1]["initial"]
    assert [r["text"] for r in listed[0]["requests"]] == ["Add a CSV export of the loans.", "Show the loans as a table too."]
    assert listed[0]["can_restore"] is False  # workstation: going back needs the server's images


def test_dropped_requests_leave_the_description_and_the_pending_list() -> None:
    history = [
        {"version": 1, "at": "2026-12-01T10:00:00", "author": "a", "kind": "origine", "text": "Base."},
        {"version": 2, "at": "2026-12-02T10:00:00", "author": "a", "kind": "ajout", "text": "Table view.", "dropped": True},
        {"version": 3, "at": "2026-12-03T10:00:00", "author": "a", "kind": "ajout", "text": "CSV export."},
    ]
    text = server.consolidate_brief(history)
    assert "Table view." not in text and "CSV export." in text
    assert [e["version"] for e in server.pending_requests({"brief_history": history, "brief_built": 1})] == [3]


class FakePlatform:
    def __init__(self) -> None:
        self.config = SimpleNamespace(
            registry="reg:3000/di", proxy_url="http://x", apps_domain="localhost", app_url=lambda slug: f"http://{slug}.localhost/",
            image=lambda name, tag: f"reg:3000/di/{name}:{tag}",
        )  # fmt: skip
        self.deployed: list[str] = []
        self.deleted: list[tuple[str, str, str]] = []

    def stop_app(self, name: str) -> None: ...
    def resume_app(self, *a: Any) -> bool:
        return True

    def deploy_app(self, dest: Path, name: str, alias: str, image: str, log: Any) -> bool:
        self.deployed.append(image)
        return True

    def delete_image_version(self, owner: str, name: str, version: str) -> None:
        self.deleted.append((owner, name, version))


def server_app(client: Client, parent: Path, st: server.Studio, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path, FakePlatform]:
    app, dest = built_app(client, parent, monkeypatch)
    make_release(client, app, monkeypatch, "Show the loans as a table too.", {"table.py": "T = 1\n"})
    platform = FakePlatform()
    st.platform = platform  # type: ignore[assignment]
    st.creator.platform = platform  # type: ignore[assignment]
    monkeypatch.setattr(server.deployer, "wait_healthy", lambda *a, **k: True)
    fresh = st.registry.get(app["id"]) or app
    st.registry.add({**fresh, "container": "app-loans", "image": "reg:3000/di/app-loans:0.1.1", "slug": "loans"})
    return st.registry.get(app["id"]) or app, dest, platform


def test_going_back_restores_code_and_description_then_redeploys_the_old_image(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, dest, platform = server_app(client, parent, st, monkeypatch)
    listed = {v["version"]: v for v in st.versions_of(app)["versions"]}
    assert listed["0.1.0"]["can_restore"] and listed["0.1.1"]["live"]

    job = st.rollback(app, "0.1.0", False, None)
    job = wait_job(client, job["id"])
    assert job["status"] == "ok", job
    assert job["kind"] == "rollback"
    assert not (dest / "table.py").exists() and (dest / "models.py").read_text(encoding="utf-8") == "VERSION = 1\n"
    assert 'version = "0.1.1"' in (dest / "pyproject.toml").read_text(encoding="utf-8")  # the next update starts above 0.1.1
    assert git(dest, "log", "-1", "--format=%s").startswith("Back to version 0.1.0")
    assert platform.deployed == ["reg:3000/di/app-loans:0.1.0"]
    app = st.registry.get(app["id"]) or app
    assert app["image"].endswith(":0.1.0") and app["brief_built"] == 1
    assert [e.get("dropped", False) for e in app["brief_history"]] == [False, True, True]
    assert "table" not in app["brief"].lower()
    assert [v["version"] for v in st.versions_of(app)["versions"] if v["live"]] == ["0.1.0"]
    assert app["brief_history"] and server.pending_requests(app) == []  # undone requests are not offered again


def test_going_back_refuses_what_cannot_be_put_back(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, _, _ = server_app(client, parent, st, monkeypatch)
    with pytest.raises(RuntimeError, match="cannot be put back"):
        st.rollback(app, "0.1.1", False, None)  # the version in service
    with pytest.raises(RuntimeError, match="No data copy"):
        st.rollback(app, "0.1.0", True, None)
    with pytest.raises(server.BadRequest):
        st.rollback(app, "../etc", False, None)


def test_purge_removes_image_and_data_copy_but_keeps_the_history(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, _, platform = server_app(client, parent, st, monkeypatch)
    folder = versions.backup_folder(st.registry.file.parent, "loans", "0.1.0")
    folder.mkdir(parents=True)
    (folder / "vol.tgz").write_bytes(b"x" * 10)
    real_run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **k: SimpleNamespace(returncode=0) if cmd[0] == "docker" else real_run(cmd, *a, **k))
    assert st.versions_of(app)["versions"][1]["data"] == 10

    result = st.purge_versions(app, ["0.1.0", "0.1.1", "9.9.9"])
    assert result["purged"] == ["0.1.0"]
    assert {x["version"]: x["why"] for x in result["skipped"]} == {"0.1.1": "in service", "9.9.9": "unknown"}
    assert platform.deleted == [("di", "app-loans", "0.1.0")] and not folder.exists()
    app = st.registry.get(app["id"]) or app
    old = next(v for v in st.versions_of(app)["versions"] if v["version"] == "0.1.0")
    assert old["purged"] and not old["can_restore"] and old["requests"]  # still in the history
    assert st.purge_versions(app, ["0.1.0"])["skipped"][0]["why"] == "already purged"
    with pytest.raises(RuntimeError, match="cannot be put back"):
        st.rollback(app, "0.1.0", False, None)


def test_helpers_reject_unsafe_names(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        versions.backup_folder(tmp_path, "../x", "0.1.0")
    with pytest.raises(ValueError):
        versions.backup_folder(tmp_path, "x", "1.0")
    assert versions.image_version("reg:3000/di/app:0.2.3") == "0.2.3"
    assert versions.version_key("0.10.1") > versions.version_key("0.9.9")


def test_update_with_documents_and_a_tag_on_the_version_in_service(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, dest = built_app(client, parent, monkeypatch)
    make_release(client, app, monkeypatch, "Show the loans as a table too.", {"table.py": "T = 1\n"})
    uploaded = st.add_upload("rules.txt", b"Loans last 14 days. Late loans are flagged in red.\n")
    prompts: list[str] = []
    agent(monkeypatch, prompts, {"late.py": "LATE = 1\n"})
    status, job, _ = client.request(
        "POST", f"/api/apps/{app['id']}/change",
        {"kind": "ajout", "text": "Flag the late loans.", "documents": [uploaded["id"]], "tag": "before-late"},
    )  # fmt: skip
    assert status == 202, job
    assert wait_job(client, job["id"])["status"] == "ok"
    assert "Documents attached to this update" in prompts[0] and "rules.txt" in prompts[0]
    assert any(p.name.startswith("rules") for p in (dest / ".harness" / "specs" / "sources").glob("*.md"))
    assert "before-late" in git(dest, "tag", "--list")
    listed = {v["version"]: v for v in client.request("GET", f"/api/apps/{app['id']}/versions")[1]["versions"]}
    assert listed["0.1.1"]["tag"] == "before-late" and listed["0.1.2"]["live"] and listed["0.1.2"]["tag"] == ""
    status, problem, _ = client.request("POST", f"/api/apps/{app['id']}/change", {"kind": "ajout", "text": "Another.", "documents": ["0000000000000000"]})
    assert status == 422 and "Unknown document" in problem["detail"]


def test_tags_are_unique_visible_and_protect_from_purge(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, dest, platform = server_app(client, parent, st, monkeypatch)
    commit = {v["version"]: v["commit"] for v in st.versions_of(app)["versions"]}
    assert st.tag_version(app, "0.1.0", "stable") == {"version": "0.1.0", "tag": "stable"}
    assert git(dest, "rev-parse", "stable").startswith(commit["0.1.0"])
    with pytest.raises(server.BadRequest, match="already used by version 0.1.0"):
        st.tag_version(app, "0.1.1", "stable")
    for bad in ("0.1.5", "-x", "a b", "x" * 50):
        with pytest.raises(server.BadRequest, match="Invalid tag"):
            st.tag_version(app, "0.1.1", bad)
    app = st.registry.get(app["id"]) or app
    assert {v["version"]: v["tag"] for v in st.versions_of(app)["versions"]} == {"0.1.1": "", "0.1.0": "stable"}

    result = st.purge_versions(app, ["0.1.0"])
    assert result["purged"] == [] and result["skipped"][0]["why"] == "tagged “stable”"
    assert st.purge_versions(app, ["0.1.0"], force=True)["purged"] == ["0.1.0"]  # asked twice: allowed
    assert platform.deleted == [("di", "app-loans", "0.1.0")]

    st.tag_version(app, "0.1.0", "")
    assert "stable" not in git(dest, "tag", "--list")
    with pytest.raises(server.BadRequest, match="Unknown version"):
        st.tag_version(app, "9.9.9", "x")
