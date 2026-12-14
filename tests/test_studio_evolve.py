"""Change requests integrated into an existing application (POST /api/apps/<id>/integrate)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio, wait_job  # noqa: F401  (studio: shared fixture)

import developer

BRIEF = "I want an application to **track the requests** for equipment.\n"
OPTIONS = {"git": True, "install": False, "gates": False, "develop": True}


def git(dest: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=dest, capture_output=True, text=True, check=True).stdout


def agent(monkeypatch: pytest.MonkeyPatch, prompts: list[str], write: dict[str, str], rounds: int = 3) -> None:
    def fake_run(root: Path, prompt: str, log: Any, settings: Any, budget: float, resume: str | None = None, env: Any = None, track: Any = None) -> developer.Result:
        prompts.append(prompt)
        for name, text in write.items():
            (root / name).write_text(text, encoding="utf-8")
        log(f"✎ {', '.join(write)}")
        return developer.Result(True, "s-1", 0.5, 3, "Done.")

    monkeypatch.setattr(developer, "run", fake_run)
    monkeypatch.setattr(developer, "status", lambda _server: {"ready": True, "why": "", "budget": 8, "rounds": rounds})


def built_app(client: Client, parent: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path]:
    """An application built by the (fake) agent, then a change request saved in its description."""
    agent(monkeypatch, [], {"models.py": "VERSION = 1\n"})
    monkeypatch.setattr(server.Creator, "_verify_build", lambda self, job, dest, ctx: None)
    body = {"name": "Prêts", "parent": str(parent), "brief": BRIEF, "options": OPTIONS}
    job = wait_job(client, client.request("POST", "/api/create", body)[1]["id"])
    assert job["status"] == "ok", job
    app = client.request("GET", "/api/apps")[1][0]
    assert app["brief_pending"] == 0
    status, _, _ = client.request("POST", f"/api/apps/{app['id']}/brief", {"kind": "ajout", "text": "Add a CSV export of the loans."})
    assert status == 200
    app = client.request("GET", "/api/apps")[1][0]
    assert app["brief_pending"] == 1
    return app, Path(app["path"])


def test_bump_version_and_evolve_prompt(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.x]\nversion = "9.9.9"\n[project]\nname = "a"\nversion = "0.1.9"\n', encoding="utf-8")
    lines: list[str] = []
    assert server.bump_version(tmp_path, lines.append) == "0.1.10"
    assert 'version = "9.9.9"' in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")  # only [project]
    assert lines == ["Version 0.1.9 → 0.1.10 (pyproject.toml)"]
    assert server.bump_version(tmp_path / "missing", lines.append) is None

    prompt = developer.evolve_prompt("Loans", [(2, "Addition", "Add a CSV export.")], 2)
    for text in ("Loans", "Request 2 · Addition", "Add a CSV export.", "Evolution, version 2", "ALTER TABLE", "`api`", '{"status": "ok"}'):
        assert text in prompt, text
    assert "{{" not in prompt


def test_integrate_builds_commits_and_marks_requests_integrated(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    app, dest = built_app(client, parent, monkeypatch)
    prompts: list[str] = []
    agent(monkeypatch, prompts, {"models.py": "VERSION = 2\n", "export.py": "CSV = True\n"})

    status, job, _ = client.request("POST", f"/api/apps/{app['id']}/integrate", {})
    assert status == 202, job
    assert job["kind"] == "evolve" and job["app"]["id"] == app["id"]
    assert [s["key"] for s in job["steps"]] == ["develop", "commit"]  # never deployed: nothing to redeploy
    job = wait_job(client, job["id"])
    assert job["status"] == "ok", job
    assert "Add a CSV export of the loans." in prompts[0] and "Existing data must survive" in prompts[0]

    assert (dest / "export.py").exists()
    assert 'version = "0.1.1"' in (dest / "pyproject.toml").read_text(encoding="utf-8")
    assert git(dest, "status", "--porcelain") == ""
    assert "Change requests integrated, description version 2" in git(dest, "log", "-1", "--format=%s")
    app = client.request("GET", "/api/apps")[1][0]
    assert app["brief_pending"] == 0 and app["job"] == job["id"] and app["brief_versions"] == 2
    _, brief, _ = client.request("GET", f"/api/apps/{app['id']}/brief")
    assert [(e["version"], e["built"]) for e in brief["history"]] == [(2, True), (1, True)]

    status, problem, _ = client.request("POST", f"/api/apps/{app['id']}/integrate", {})
    assert status == 409 and "No request to integrate" in problem["detail"]


def test_failing_checks_leave_the_application_unchanged(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, st = studio
    app, dest = built_app(client, parent, monkeypatch)
    agent(monkeypatch, [], {"models.py": "VERSION = 'broken'\n", "export.py": "CSV = True\n"}, rounds=1)
    monkeypatch.setattr(server.Creator, "_verify_build", lambda self, job, dest, ctx: "pytest: 3 failures")

    job = wait_job(client, client.request("POST", f"/api/apps/{app['id']}/integrate", {})[1]["id"])
    assert job["status"] == "warn", job
    assert job["steps"][1]["status"] == "skip" and "not green" in job["steps"][1]["detail"]
    assert git(dest, "log", "--format=%s").splitlines() == ["Prêts as built (UtilsParc Studio)"]  # baseline only
    assert git(dest, "status", "--porcelain") == ""
    assert not (dest / "export.py").exists() and (dest / "models.py").read_text(encoding="utf-8") == "VERSION = 1\n"
    patches = list((st.registry.file.parent / "evolutions").glob("*.patch"))
    assert len(patches) == 1 and "export.py" in patches[0].read_text(encoding="utf-8")
    assert any("Changes not kept" in line for line in job["log"])
    assert client.request("GET", "/api/apps")[1][0]["brief_pending"] == 1  # still to integrate


def test_stopping_an_integration_keeps_the_application(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    app, dest = built_app(client, parent, monkeypatch)

    def slow_run(root: Path, prompt: str, log: Any, settings: Any, budget: float, resume: str | None = None, env: Any = None, track: Any = None) -> developer.Result:
        (root / "half.py").write_text("x = 1\n", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        track(proc)
        proc.wait()
        return developer.Result(False, "s-1", 0, 1, "", "stopped")

    monkeypatch.setattr(developer, "run", slow_run)
    job = client.request("POST", f"/api/apps/{app['id']}/integrate", {})[1]
    status, _, _ = client.request("POST", f"/api/apps/{app['id']}/integrate", {})
    assert status == 409  # one task at a time on an application
    deadline = time.monotonic() + 20
    while not (dest / "half.py").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert client.request("POST", f"/api/jobs/{job['id']}/cancel", {})[0] == 200
    job = wait_job(client, job["id"])
    assert job["status"] == "cancelled" and "previous version" in job["error"]
    assert dest.is_dir() and not (dest / "half.py").exists()  # the application is kept, the half-done work undone
    assert [a["name"] for a in client.request("GET", "/api/apps")[1]] == ["Prêts"]


def test_integrate_refusals(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, _ = studio
    app, _ = built_app(client, parent, monkeypatch)
    monkeypatch.setattr(developer, "status", lambda _server: {"ready": False, "why": "Claude Code is not signed in."})
    status, problem, _ = client.request("POST", f"/api/apps/{app['id']}/integrate", {})
    assert status == 409 and "not signed in" in problem["detail"]
    assert client.request("POST", f"/api/apps/{'0' * 12}/integrate", {})[0] == 404


def test_integrate_on_the_server_pushes_and_redeploys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_forge import CHEF, MARIE, login_as, platform_studio  # noqa: F401  (server-mode fixture)

    gen = platform_studio.__wrapped__(tmp_path, monkeypatch)  # type: ignore[attr-defined]
    web, st = next(gen)
    try:
        assert st.platform is not None
        dest = tmp_path / "apps" / "suivi"
        (dest / ".harness").mkdir(parents=True)
        (dest / "pyproject.toml").write_text('[project]\nname = "suivi"\nversion = "0.1.0"\n', encoding="utf-8")
        git(dest, "init", "-q", "-b", "main")
        git(dest, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
        git(dest, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Initial commit")
        history = [server.brief_entry("A tracking app.", "Chef", 1), server.brief_entry("Add an export.", "Chef", 2, "ajout")]
        app = {"id": "a1b2c3d4e5f6", "name": "Suivi", "slug": "suivi", "path": str(dest), "created": "2026-12-10T10:00:00",
               "owner": "chef", "owner_name": "IT manager", "container": "hgs-suivi", "image": "reg/hgs-suivi:0.1.0",
               "repo": "https://git.example.com/di/suivi", "agent": {"rounds": 1, "cost": 1.0, "ok": True},
               "brief": "A tracking app.", "brief_history": history, "brief_built": 1}  # fmt: skip
        st.registry.add(app)
        agent(monkeypatch, [], {"export.py": "CSV = True\n"})
        monkeypatch.setattr(server.Creator, "_verify_build", lambda self, job, dest, ctx: ctx.update(installed=True))
        done: list[Any] = []

        def push_all(dest: Path, slug: str, message: str, log: Any, author: Any = None) -> bool:
            done.append(("push", slug, message, author))
            return server.forge.commit_all(dest, message, log, author, "x@x")

        monkeypatch.setattr(st.platform, "push_all", push_all)
        monkeypatch.setattr(st.platform, "build_and_push", lambda dest, name, version, log: done.append(("image", name, version)) or f"reg/{name}:{version}")
        monkeypatch.setattr(st.platform, "deploy_app", lambda dest, name, alias, image, log: done.append(("deploy", name, alias, image)) or True)
        monkeypatch.setattr(st.platform, "container_state", lambda name: "running")
        monkeypatch.setattr(server.deployer, "wait_healthy", lambda *a, **k: True)
        monkeypatch.setattr(server.deployer, "smoke", lambda *a, **k: [])

        cookie, csrf = login_as(st, MARIE)
        assert web.request("POST", f"/api/apps/{app['id']}/integrate", {}, cookie=cookie, csrf=csrf)[0] == 403  # not hers
        cookie, csrf = login_as(st, CHEF)
        apps = web.request("GET", "/api/apps", cookie=cookie, csrf=csrf)[1]
        assert apps[0]["brief_pending"] == 1
        status, job, _ = web.request("POST", f"/api/apps/{app['id']}/integrate", {}, cookie=cookie, csrf=csrf)
        assert status == 202, job
        assert [s["key"] for s in job["steps"]] == ["develop", "commit", "deploy"]
        deadline = time.monotonic() + 30
        while job["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.1)
            job = web.request("GET", f"/api/jobs/{job['id']}", cookie=cookie, csrf=csrf)[1]
        assert job["status"] == "ok", job
        assert done == [
            ("push", "suivi", "Change requests integrated, description version 2 (UtilsParc Studio)", ("IT manager", "chef@example.com")),
            ("image", "hgs-suivi", "0.1.1"),
            ("deploy", "hgs-suivi", "suivi", "reg/hgs-suivi:0.1.1"),
        ]
        saved = st.registry.get(app["id"])
        assert saved is not None and saved["brief_built"] == 2 and saved["image"] == "reg/hgs-suivi:0.1.1"
        assert "IT manager" in git(dest, "log", "-1", "--format=%an")
    finally:
        next(gen, None)
