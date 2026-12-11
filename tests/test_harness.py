"""Tests des scripts du harnais : python -m pytest unfabric-studio/tests (ou uv run --with pytest pytest ...)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
HOOKS = SCRIPTS / "hooks"
sys.path.insert(0, str(SCRIPTS))

import harness_lib  # noqa: E402
import scaffold  # noqa: E402

# Valeurs « secrètes » construites à l'exécution pour ne pas en laisser dans le source.
FAKE_AWS = "AKIA" + "Q7RZ" * 4
FAKE_GH = "ghp_" + "aB3dE5fG7h" * 4


def run_hook(name: str, payload: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOOKS / name)], input=json.dumps(payload), capture_output=True,
        text=True, encoding="utf-8", timeout=120,
    )


# --------------------------------------------------------------------------- #
# guard_secrets
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("filename", [".env", ".env.local", ".env.production"])
def test_guard_blocks_env_files(tmp_path: Path, filename: str) -> None:
    res = run_hook("guard_secrets.py", {"cwd": str(tmp_path), "tool_name": "Write",
                                        "tool_input": {"file_path": str(tmp_path / filename), "content": "A=1"}})
    assert res.returncode == 2
    assert ".env" in res.stderr


def test_guard_allows_env_example(tmp_path: Path) -> None:
    res = run_hook("guard_secrets.py", {"cwd": str(tmp_path), "tool_name": "Write",
                                        "tool_input": {"file_path": str(tmp_path / ".env.example"), "content": "A=changeme"}})
    assert res.returncode == 0


@pytest.mark.parametrize("content", [
    f"key = '{FAKE_AWS}'",
    f"token: {FAKE_GH}",
    'DB = "postgresql://app:' + "S3cr3tPa55" + '@db:5432/app"',
    'password = "' + "Vr4iM0tDeP4sse" + '"',
])
def test_guard_blocks_real_looking_secrets(tmp_path: Path, content: str) -> None:
    res = run_hook("guard_secrets.py", {"cwd": str(tmp_path), "tool_name": "Write",
                                        "tool_input": {"file_path": str(tmp_path / "app.py"), "content": content}})
    assert res.returncode == 2, res.stderr


@pytest.mark.parametrize("content", [
    'password = "changeme"',
    'api_key = os.environ["API_KEY"]',
    'DB = "postgresql://app:${DB_PASSWORD}@db:5432/app"',
    'password = "<votre-mot-de-passe>"',
    "def secret_santa(): ...",
])
def test_guard_allows_placeholders(tmp_path: Path, content: str) -> None:
    res = run_hook("guard_secrets.py", {"cwd": str(tmp_path), "tool_name": "Edit",
                                        "tool_input": {"file_path": str(tmp_path / "app.py"), "new_string": content}})
    assert res.returncode == 0, res.stderr


def test_guard_can_be_disabled_per_project(tmp_path: Path) -> None:
    harness_lib.init_harness(tmp_path, {"secret_guard": False})
    res = run_hook("guard_secrets.py", {"cwd": str(tmp_path), "tool_name": "Write",
                                        "tool_input": {"file_path": str(tmp_path / "a.py"), "content": f"k='{FAKE_AWS}'"}})
    assert res.returncode == 0


# --------------------------------------------------------------------------- #
# état, détection, gates
# --------------------------------------------------------------------------- #
def test_state_transitions_are_recorded(tmp_path: Path) -> None:
    harness_lib.init_harness(tmp_path)
    harness_lib.set_phase(tmp_path, "spec", feature="export-csv")
    state = harness_lib.set_phase(tmp_path, "plan")
    assert state["feature"] == "export-csv"
    assert [h["phase"] for h in state["history"]] == ["spec", "plan"]
    with pytest.raises(ValueError, match="phase inconnue"):
        harness_lib.set_phase(tmp_path, "deploy")


def test_detect_stack_python_and_docker(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n[tool.mypy]\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    info = harness_lib.detect_stack(tmp_path)
    assert info["stacks"] == ["python"]
    assert info["docker"]["dockerfile"] is True
    names = [g.name for g in harness_lib.default_gates(tmp_path)]
    assert {"ruff-lint", "mypy", "docker-build"} <= set(names)


def test_run_gates_reports_failure_and_level_filter(tmp_path: Path) -> None:
    py = sys.executable
    harness_lib.init_harness(tmp_path, {"gates": [
        {"name": "ok", "cmd": [py, "-c", "pass"], "level": "fast"},
        {"name": "ko", "cmd": [py, "-c", "import sys; print('boom'); sys.exit(3)"], "level": "standard"},
    ]})
    assert harness_lib.run_gates(tmp_path, "fast").ok is True
    report = harness_lib.run_gates(tmp_path, "standard")
    assert report.ok is False
    assert "boom" in harness_lib.format_report(report)
    assert harness_lib.last_gates(tmp_path)["ok"] is False


def test_missing_tool_is_skipped_not_failed(tmp_path: Path) -> None:
    harness_lib.init_harness(tmp_path, {"gates": [{"name": "x", "cmd": ["outil-inexistant-xyz"], "level": "fast"}]})
    report = harness_lib.run_gates(tmp_path, "fast")
    assert report.ok is True
    assert report.results[0].skipped is True


# --------------------------------------------------------------------------- #
# stop_gate
# --------------------------------------------------------------------------- #
def test_stop_gate_blocks_on_failure_then_gives_up(tmp_path: Path) -> None:
    harness_lib.init_harness(tmp_path, {"stop_gate": True, "stop_gate_level": "fast",
                                        "gates": [{"name": "ko", "cmd": [sys.executable, "-c", "raise SystemExit(1)"], "level": "fast"}]})
    src = tmp_path / "app.py"
    src.write_text("x = 1\n", encoding="utf-8")
    first = run_hook("stop_gate.py", {"cwd": str(tmp_path), "stop_hook_active": False})
    assert first.returncode == 2
    assert "ko" in first.stderr
    # Aucune modification depuis : on laisse s'arrêter.
    assert run_hook("stop_gate.py", {"cwd": str(tmp_path), "stop_hook_active": True}).returncode == 0


def test_stop_gate_inactive_without_harness(tmp_path: Path) -> None:
    assert run_hook("stop_gate.py", {"cwd": str(tmp_path)}).returncode == 0


# --------------------------------------------------------------------------- #
# scaffold
# --------------------------------------------------------------------------- #
def test_slugify_handles_accents() -> None:
    assert scaffold.slugify("Suivi Démo") == "suivi-demo"
    assert scaffold.variables("2048 Jeux")["package_name"] == "app_2048_jeux"


def test_scaffold_renders_template(tmp_path: Path) -> None:
    dest = tmp_path / "app"
    created = scaffold.scaffold("Suivi Démo", "python-api", dest)
    assert (dest / "src" / "suivi_demo" / "main.py").exists()
    static = dest / "src" / "suivi_demo" / "web" / "static"
    for asset in ("index.html", "css/tokens.css", "css/app.css", "js/app.js", "js/theme.js", "img/logo.svg"):
        assert (static / asset).exists(), asset
    page = (static / "index.html").read_text(encoding="utf-8")
    assert "<h1>Suivi Démo</h1>" in page
    assert 'id="theme"' in page
    assert (dest / ".harness" / "state.json").exists()
    leftovers = [p for p in created if "{{" in p.read_text(encoding="utf-8")]
    assert leftovers == []
    cfg = json.loads((dest / ".harness" / "config.json").read_text(encoding="utf-8"))
    assert cfg["template"] == "python-api"


@pytest.mark.parametrize(
    ("slug", "prefix", "expected"),
    [
        ("suivi-rh", "hgs", "hgs-suivi-rh"),
        ("suivi-rh", " HGS- ", "hgs-suivi-rh"),
        ("suivi-rh", "", "suivi-rh"),
        ("suivi-rh", None, "suivi-rh"),
        ("hgs-suivi-rh", "hgs", "hgs-suivi-rh"),
    ],
)
def test_docker_name_applies_prefix_once(slug: str, prefix: str | None, expected: str) -> None:
    assert harness_lib.docker_name(slug, prefix) == expected


@pytest.mark.parametrize("prefix", ["hg s", "hgs_", "é", "a" * 21, "hgs/../x"])
def test_docker_prefix_rejects_invalid_values(prefix: str) -> None:
    with pytest.raises(ValueError, match="préfixe Docker"):
        harness_lib.normalize_docker_prefix(prefix)


def test_scaffold_prefixes_docker_names(tmp_path: Path) -> None:
    import deploy

    dest = tmp_path / "suivi-rh"
    scaffold.scaffold("Suivi RH", "python-api", dest, docker_prefix="hgs")
    compose = (dest / "docker-compose.yml").read_text(encoding="utf-8")
    assert compose.startswith("name: hgs-suivi-rh\n")
    assert "image: hgs-suivi-rh:dev" in compose
    cfg = json.loads((dest / ".harness" / "config.json").read_text(encoding="utf-8"))
    assert cfg["docker_prefix"] == "hgs"
    assert "hgs-suivi-rh:harness-check" in next(g["cmd"] for g in cfg["gates"] if g["name"] == "docker-build")
    assert deploy.project_name(dest) == "hgs-suivi-rh"


def test_scaffold_without_prefix_keeps_plain_names(tmp_path: Path) -> None:
    import deploy

    dest = tmp_path / "suivi-rh"
    scaffold.scaffold("Suivi RH", "python-api", dest)
    assert "image: suivi-rh:dev" in (dest / "docker-compose.yml").read_text(encoding="utf-8")
    assert deploy.project_name(dest) == "suivi-rh"


def test_deploy_reports_invalid_prefix(tmp_path: Path) -> None:
    import deploy

    harness_lib.init_harness(tmp_path, {"docker_prefix": "Pas valide!"})
    report = deploy.deploy(tmp_path, log=lambda _line: None)
    assert not report.ok
    assert "docker_prefix" in report.error


def test_scaffold_escapes_project_name_in_html(tmp_path: Path) -> None:
    scaffold.scaffold("R&D <Suivi>", "python-api", tmp_path / "app")
    page = (tmp_path / "app" / "src" / "r_d_suivi" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert "<h1>R&amp;D &lt;Suivi&gt;</h1>" in page


def test_scaffold_long_name_stays_within_line_length(tmp_path: Path) -> None:
    scaffold.scaffold("Suivi des interventions prestataires externes", "python-api", tmp_path / "app")
    for py in (tmp_path / "app").rglob("*.py"):
        for number, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            assert len(line) <= 100, f"{py.name}:{number} ({len(line)} caractères)"


def test_scaffold_applies_description_and_accent(tmp_path: Path) -> None:
    scaffold.scaffold("Demo", "python-api", tmp_path / "app", description="Suivi des congés.", accent="prune")
    page = (tmp_path / "app" / "src" / "demo" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'data-default-accent="prune"' in page
    assert "Suivi des congés." in page
    with pytest.raises(ValueError, match="couleur"):
        scaffold.variables("Demo", accent="fuchsia")


def test_scaffold_refuses_non_empty_destination(tmp_path: Path) -> None:
    (tmp_path / "existing.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileExistsError):
        scaffold.scaffold("demo", "python-api", tmp_path)


def test_scaffold_signs_the_app_with_the_organization(tmp_path: Path) -> None:
    scaffold.scaffold("Suivi RH", "python-api", tmp_path / "a", organization="Ville de Démo")
    scaffold.scaffold("Suivi RH", "python-api", tmp_path / "b")
    page_a = next((tmp_path / "a").rglob("static/index.html")).read_text(encoding="utf-8")
    page_b = next((tmp_path / "b").rglob("static/index.html")).read_text(encoding="utf-8")
    assert "<b>Ville de Démo</b>" in page_a and "<b>Mon organisation</b>" in page_b
    assert "DirSIN" not in page_a + page_b
