"""Application description (Markdown, several lines) and its history; agent log (/api/jobs)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio, wait_job  # noqa: F401  (studio: shared fixture)

OPTIONS = {"git": False, "install": False, "gates": False, "deploy": False}
BRIEF = "I want an application to **track the requests** for equipment.\n\n## For whom?\n- The social workers\n"


def create(client: Client, parent: Path, **extra: Any) -> dict[str, Any]:
    body = {"name": "Demandes Matériel", "parent": str(parent), "options": OPTIONS, **extra}
    status, job, _ = client.request("POST", "/api/create", body)
    assert status == 202, job
    job = wait_job(client, job["id"])
    assert job["status"] == "ok", job
    return job


def test_tagline_from_brief_skips_markdown() -> None:
    assert server.tagline_from("\n\n## I want **an** application\n- detail") == "I want an application"
    assert server.tagline_from("- `list` first") == "list first"
    assert server.tagline_from("   \n") == ""
    long = server.tagline_from("word " * 100)
    assert len(long) <= 240 and long.endswith("…")


def test_clean_brief_normalises_and_limits() -> None:
    assert server.clean_brief("  a\r\nb\rc  ") == "a\nb\nc"
    with pytest.raises(server.BadRequest):
        server.clean_brief(42)
    with pytest.raises(server.BadRequest):
        server.clean_brief("x" * (server.MAX_BRIEF + 1))


def test_create_with_brief_writes_it_for_the_agents(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    job = create(client, parent, brief=BRIEF)
    dest = parent / "demandes_materiel"
    current = (dest / server.BRIEF_FILE).read_text(encoding="utf-8")
    assert "version 1" in current and BRIEF.strip() in current
    assert "## Version 1 · Original version ·" in (dest / server.BRIEF_HISTORY_FILE).read_text(encoding="utf-8")

    _, apps, _ = client.request("GET", "/api/apps")
    app = apps[0]
    assert app["brief"] == BRIEF.strip()
    assert app["brief_versions"] == 1
    assert "brief_history" not in app  # the full history goes through GET /api/apps/<id>/brief
    assert app["description"] == "I want an application to track the requests for equipment."
    assert app["job"] == job["id"]


def test_brief_update_keeps_history(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    create(client, parent, brief=BRIEF, description="Chosen tagline.")
    app_id = client.request("GET", "/api/apps")[1][0]["id"]

    text = BRIEF + "\n## Rules\n- Approval by the manager\n"
    status, result, _ = client.request("POST", f"/api/apps/{app_id}/brief", {"text": text})
    assert status == 200
    assert result == {"changed": True, "version": 2, "pushed": False}
    _, same, _ = client.request("POST", f"/api/apps/{app_id}/brief", {"text": text})
    assert same["changed"] is False and same["version"] == 2

    _, data, _ = client.request("GET", f"/api/apps/{app_id}/brief")
    assert [h["version"] for h in data["history"]] == [2, 1]  # the most recent first
    assert "Approval by the manager" in data["brief"]
    app = client.request("GET", "/api/apps")[1][0]
    assert app["description"] == "Chosen tagline."  # the given tagline is not overwritten
    assert app["brief_versions"] == 2

    dest = parent / "demandes_materiel"
    assert "version 2" in (dest / server.BRIEF_FILE).read_text(encoding="utf-8")
    history = (dest / server.BRIEF_HISTORY_FILE).read_text(encoding="utf-8")
    assert history.index("## Version 2") < history.index("## Version 1")


@pytest.mark.parametrize("body", [{"text": ""}, {"text": 3}, {}, {"text": "x" * 12_001}])
def test_brief_update_rejects_invalid_text(studio: tuple[Client, Path, server.Studio], body: dict[str, Any]) -> None:
    client, parent, _ = studio
    create(client, parent)
    app_id = client.request("GET", "/api/apps")[1][0]["id"]
    status, data, _ = client.request("POST", f"/api/apps/{app_id}/brief", body)
    assert status in (400, 422)
    assert data["detail"]


def test_brief_of_unknown_app_is_404(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    assert client.request("GET", "/api/apps/0123456789ab/brief")[0] == 404
    assert client.request("POST", "/api/apps/0123456789ab/brief", {"text": "x"})[0] == 404


def test_jobs_list_and_log_lines_tagged_by_agent(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    job = create(client, parent, brief=BRIEF)
    status, jobs, _ = client.request("GET", "/api/jobs")
    assert status == 200
    assert [j["id"] for j in jobs] == [job["id"]]
    summary = jobs[0]
    assert summary["name"] == "Demandes Matériel"
    assert summary["status"] == "ok" and summary["percent"] == 100
    assert summary["app"]["name"] == "Demandes Matériel"
    assert "log" not in summary and "entries" not in summary  # the summary stays light
    assert job["entries"], "the detailed log must contain lines"
    assert {e["step"] for e in job["entries"]} <= {s["key"] for s in job["steps"]} | {""}
    assert any(e["step"] == "scaffold" for e in job["entries"])


def test_increments_build_the_adapted_description(studio: tuple[Client, Path, server.Studio]) -> None:
    client, parent, _ = studio
    create(client, parent, brief=BRIEF)
    app_id = client.request("GET", "/api/apps")[1][0]["id"]
    post = lambda body: client.request("POST", f"/api/apps/{app_id}/brief", body)  # noqa: E731
    assert post({"kind": "ajout", "text": "Add a CSV export of the requests."})[1]["version"] == 2
    assert post({"kind": "correction", "text": "Fix: 10 days instead of 30."})[1]["version"] == 3
    assert post({"kind": "correction", "text": "Fix: 10 days instead of 30."})[1]["changed"] is False
    assert post({"kind": "origine", "text": "x"})[0] == 422  # the original version cannot be replaced
    assert post({"kind": "unknown", "text": "x"})[0] == 422

    _, data, _ = client.request("GET", f"/api/apps/{app_id}/brief")
    assert [(e["version"], e["kind"]) for e in data["history"]] == [(3, "correction"), (2, "ajout"), (1, "origine")]
    assert data["origin"] == BRIEF.strip()  # the original text stays intact
    adapted = data["brief"]
    assert adapted.startswith(BRIEF.strip())
    assert adapted.index("### Request 2 · Addition") < adapted.index("### Request 3 · Correction")
    assert "the most recent one prevails" in adapted
    besoin = (parent / "demandes_materiel" / server.BRIEF_FILE).read_text(encoding="utf-8")
    assert "Add a CSV export" in besoin and "2 change request(s)" in besoin

    # A full revision replaces the requests made since the base: refused until confirmed, nothing saved meanwhile.
    revised = "# Requests\n\nRevised text with CSV export and 10 days."
    status, refused, _ = post({"kind": "revision", "text": revised})
    assert status == 409 and "versions 2, 3" in refused["detail"]
    assert client.request("GET", f"/api/apps/{app_id}/brief")[1]["history"][0]["version"] == 3
    # Confirmed, it becomes the new base: the requests leave the adapted text.
    assert post({"kind": "revision", "text": revised, "confirm": True})[1]["version"] == 4
    _, data, _ = client.request("GET", f"/api/apps/{app_id}/brief")
    assert data["brief"] == data["origin"] == "# Requests\n\nRevised text with CSV export and 10 days."
    assert data["history"][0]["kind"] == "revision"


def test_legacy_history_without_kind_reads_as_full_versions() -> None:
    history = [
        {"version": 1, "at": "2026-11-01T10:00:00", "author": "", "text": "Base"},
        {"version": 2, "at": "2026-11-02T10:00:00", "author": "", "text": "Revised base"},
        server.brief_entry("Add X", "Marie Test", 3, "ajout"),
    ]
    assert [server.brief_kind(e) for e in history] == ["origine", "revision", "ajout"]
    adapted = server.consolidate_brief(history)
    assert adapted.startswith("Revised base\n\n## Change requests")
    assert "Addition (" in adapted and "Marie Test" in adapted and "Base\n" not in adapted


def test_brief_templates_are_served(studio: tuple[Client, Path, server.Studio]) -> None:
    client, _, _ = studio
    status, templates, _ = client.request("GET", "/api/brief-templates")
    assert status == 200
    ids = [t["id"] for t in templates]
    assert ids[-1] == "blank" and {"request-tracking", "booking", "equipment-loans"} <= set(ids)
    for t in templates:
        assert t["title"] and not t["title"].startswith("#")
        assert "## Desired look" in t["text"] and len(t["text"]) <= server.MAX_BRIEF


def test_brief_assist_proposes_without_saving(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _ = studio
    seen: dict[str, Any] = {}

    def fake(task: str, text: str, context: str = "", documents: Any = None, env: Any = None) -> dict[str, Any]:
        seen.update(task=task, text=text, context=context)
        return {"text": "Add a CSV export.", "kind": "ajout", "notes": "- Which format?", "cost": 0.04}

    monkeypatch.setattr(server.developer, "assist", fake)
    monkeypatch.setattr(server.developer, "status", lambda _server: {"ready": True, "why": ""})
    status, result, _ = client.request("POST", "/api/brief-assist", {"task": "demande", "text": "csv export", "context": "Base"})
    assert status == 200, result
    assert result["kind"] == "ajout" and result["notes"]
    assert seen == {"task": "demande", "text": "csv export", "context": "Base"}

    assert client.request("POST", "/api/brief-assist", {"task": "pirater", "text": "x"})[0] == 422
    assert client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "  "})[0] == 422  # ni texte ni document
    monkeypatch.setattr(server.developer, "status", lambda _server: {"ready": False, "why": "Claude Code is not installed."})
    status, data, _ = client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "notes"})
    assert status == 503 and "not installed" in data["detail"]


def test_brief_assist_reads_reference_documents(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, parent, app_studio = studio
    seen: dict[str, Any] = {}

    def fake(task: str, text: str, context: str = "", documents: Any = None, env: Any = None) -> dict[str, Any]:
        seen["documents"] = documents
        return {"text": "I want an application…", "kind": "", "notes": "", "cost": 0.1}

    monkeypatch.setattr(server.developer, "assist", fake)
    monkeypatch.setattr(server.developer, "status", lambda _server: {"ready": True, "why": ""})
    spec = app_studio.add_upload("specification.txt", "Loans last 30 days at most.".encode())
    image = app_studio.add_upload("maquette.png", b"\x89PNG\r\n\x1a\n")

    # Without text, from a specification alone; the image has no usable text.
    status, result, _ = client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "", "documents": [spec["id"], image["id"]]})
    assert status == 200, result
    [(name, text)] = seen["documents"]
    assert name.endswith(".txt") and "30 days" in text
    assert result["documents"] == [name]
    assert len(result["skipped"]) == 1 and result["skipped"][0].endswith(".png")

    # Sources already imported into the application.
    create(client, parent, brief=BRIEF)
    app_id = client.request("GET", "/api/apps")[1][0]["id"]
    sources = parent / "demandes_materiel" / server.extract_doc.SOURCES_DIR
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "INDEX.md").write_text("# index", encoding="utf-8")
    (sources / "cdc.docx.md").write_text("Approval by the head of department.", encoding="utf-8")
    assert client.request("GET", f"/api/apps/{app_id}/brief")[1]["sources"] == ["cdc.docx"]
    status, result, _ = client.request("POST", "/api/brief-assist", {"task": "demande", "text": "approve", "app": app_id})
    assert status == 200 and seen["documents"] == [("cdc.docx", "Approval by the head of department.")]

    assert client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "x", "documents": ["0123456789abcdef"]})[0] == 422
    assert client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "x", "documents": "not-a-list"})[0] == 422
    assert client.request("POST", "/api/brief-assist", {"task": "rediger", "text": "x", "app": "0123456789ab"})[0] == 404
