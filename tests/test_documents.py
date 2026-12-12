"""Tests of importing framing documents (extract_doc) and of the deployment smoke test (deploy)."""

from __future__ import annotations

import json
import socket
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import deploy  # noqa: E402
import extract_doc  # noqa: E402
from docgen import make_docx, make_xlsx  # noqa: E402


def sample_docx(path: Path) -> Path:
    return make_docx(
        path,
        [
            ("title", "Cahier des charges – Suivi des interventions"),
            ("h1", "1. Contexte"),
            ("p", "Le service technique confie la maintenance à des prestataires externes."),
            ("li", "Le gestionnaire doit pouvoir créer une demande d'intervention."),
            ("table", [["Priorité", "Délai"], ["P1", "4 h"], ["P2", "24 h"]]),
        ],
        title="CDC interventions",
    )


def test_extract_docx_keeps_headings_lists_and_tables(tmp_path: Path) -> None:
    result = extract_doc.extract(sample_docx(tmp_path / "cdc.docx"))
    assert result.status == "ok"
    assert result.kind == "docx"
    assert result.title == "CDC interventions"
    assert "# 1. Contexte" in result.text
    assert "- Le gestionnaire doit pouvoir créer une demande d'intervention." in result.text
    assert "| P1 | 4 h |" in result.text


def test_extract_xlsx_renders_each_sheet(tmp_path: Path) -> None:
    path = make_xlsx(tmp_path / "sla.xlsx", {"SLA": [["Priorité", "Heures"], ["P1", 4], ["P2", 24]], "Sites": [["Code"], ["GE-01"]]})
    result = extract_doc.extract(path)
    assert result.status == "ok"
    assert "## Sheet “SLA”" in result.text
    assert "| P2 | 24 |" in result.text
    assert "## Sheet “Sites”" in result.text


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [
        ("notes.md", "# Besoin\n\nSuivre les interventions.", "Suivre les interventions."),
        ("liste.csv", "id;titre\n1;Fuite", "| 1 | Fuite |"),
        ("page.html", "<h1>Titre</h1><script>x()</script><p>Texte utile</p>", "Texte utile"),
        ("mail.eml", "From: a@example.org\nSubject: Besoin\n\nMerci de prévoir un export.", "Merci de prévoir un export."),
        (
            "charset.eml",
            "From: a@example.org\nContent-Type: text/plain; charset=utf-8\n\nLa durée est saisie à la tâche.",
            "La durée est saisie à la tâche.",
        ),
        (
            "b64.eml",
            "From: a@example.org\nContent-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: base64\n\n"
            "UsOpcG9uc2UgcsOpZGlnw6llLg==\n",
            "Réponse rédigée.",
        ),
        ("data.json", '{"délai": 4}', '"délai": 4'),
    ],
)
def test_extract_text_formats(tmp_path: Path, name: str, content: str, expected: str) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    result = extract_doc.extract(path)
    assert expected in result.text
    assert "x()" not in result.text


def test_images_and_binaries_are_left_to_the_agent(tmp_path: Path) -> None:
    image = tmp_path / "maquette.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)))
    blob = tmp_path / "ancien.doc"
    blob.write_bytes(bytes(range(256)) * 8)
    assert extract_doc.extract(image).status == "a-lire"
    assert "Read" in extract_doc.extract(image).note
    assert extract_doc.extract(blob).status == "a-lire"


def test_corrupted_office_file_never_raises(tmp_path: Path) -> None:
    broken = tmp_path / "casse.docx"
    broken.write_bytes(b"PK\x03\x04 not really a zip")
    assert extract_doc.extract(broken).status == "a-lire"


def test_import_sources_copies_extracts_and_indexes(tmp_path: Path) -> None:
    project = tmp_path / "app"
    project.mkdir()
    image = tmp_path / "plan du site.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    results = extract_doc.import_sources(project, [sample_docx(tmp_path / "cdc.docx"), image])
    sources = project / ".harness" / "specs" / "sources"
    assert {r.source for r in results} == {"cdc.docx", "plan du site.png"}
    assert (sources / "cdc.docx").exists()
    assert (sources / "cdc.docx.md").read_text(encoding="utf-8").count("Contexte") == 1
    index = (sources / "INDEX.md").read_text(encoding="utf-8")
    assert "| cdc.docx | docx | ok |" in index
    assert "| plan du site.png | image | a-lire |" in index
    catalog = json.loads((sources / "index.json").read_text(encoding="utf-8"))
    assert catalog["cdc.docx"]["extraction"] == "cdc.docx.md"


def test_cli_stdout_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert extract_doc.main([str(sample_docx(tmp_path / "cdc.docx")), "--stdout"]) == 0
    assert "Contexte" in capsys.readouterr().out


# --------------------------------------------------------------------------- smoke test


class FakeApp(BaseHTTPRequestHandler):
    broken = False

    def do_GET(self) -> None:  # noqa: N802
        routes = {
            "/health": (200, b'{"status":"ok"}'),
            "/": (200, b"<html><title>Demo</title></html>"),
            "/openapi.json": (200, json.dumps({"paths": {
                "/api/items": {"get": {}},
                "/api/items/{id}": {"get": {}},
                "/api/me": {"get": {}},
                "/api/planning": {"get": {"parameters": [{"name": "du", "in": "query", "required": True}]}},
            }}).encode()),
            "/api/items": (500, b"boom") if self.broken else (200, b"[]"),
            "/api/me": (401, b'{"detail":"profile required"}'),
            "/api/planning": (422, b"{}"),
        }
        status, body = routes.get(self.path, (404, b""))
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def fake_app() -> Iterator[tuple[str, type[FakeApp]]]:
    handler = type("Handler", (FakeApp,), {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/", handler
    finally:
        server.shutdown()
        server.server_close()


def test_smoke_checks_health_ui_contract_and_api(fake_app: tuple[str, type[FakeApp]]) -> None:
    url, _ = fake_app
    checks = deploy.smoke(url)
    # /api/me (401, protected route) counts as answered; /api/planning (required parameter) is not called.
    assert [c.name for c in checks] == ["Health GET /health", "Interface GET /", "Contract GET /openapi.json", "API GET /api/items", "API GET /api/me"]
    assert all(c.ok for c in checks)
    assert deploy.wait_healthy(url, timeout=5)


def test_smoke_reports_failing_route(fake_app: tuple[str, type[FakeApp]]) -> None:
    url, handler = fake_app
    handler.broken = True
    failing = [c for c in deploy.smoke(url) if not c.ok]
    assert [(c.name, c.status) for c in failing] == [("API GET /api/items", 500)]


def test_deploy_without_compose_file_fails_cleanly(tmp_path: Path) -> None:
    report = deploy.deploy(tmp_path)
    assert report.ok is False
    assert "docker-compose" in report.error


def test_free_port_skips_busy_port(fake_app: tuple[str, type[FakeApp]]) -> None:
    busy = int(fake_app[0].rsplit(":", 1)[1].strip("/"))
    assert deploy.free_port(busy) != busy


def test_free_port_skips_port_published_on_all_interfaces() -> None:
    """Docker publishes on 0.0.0.0: on Windows a 127.0.0.1 bind alone would still succeed."""
    with socket.socket() as server:
        server.bind(("0.0.0.0", 0))  # noqa: S104 - test listener
        server.listen()
        busy = server.getsockname()[1]
        assert deploy._port_is_free(busy) is False
        assert deploy.free_port(busy) != busy


def test_previous_port_requires_matching_project(tmp_path: Path) -> None:
    harness = tmp_path / ".harness"
    harness.mkdir()
    assert deploy.previous_port(tmp_path) is None  # no deployment
    (harness / "last_deploy.json").write_text('{"url": "http://127.0.0.1:8123/", "project": "other"}', encoding="utf-8")
    assert deploy.previous_port(tmp_path) is None  # another project
    (harness / "last_deploy.json").write_text("not json", encoding="utf-8")
    assert deploy.previous_port(tmp_path) is None
