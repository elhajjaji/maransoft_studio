"""Bibliothèque partagée du harnais app-harness (stdlib uniquement).

Fournit : localisation du projet, état du cycle de dev, détection de stack
et définition des « quality gates ».
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

HARNESS_DIR = ".harness"
STATE_FILE = "state.json"
CONFIG_FILE = "config.json"
LAST_GATES_FILE = "last_gates.json"

PHASES = ["spec", "plan", "implement", "review", "ship", "done"]

NEXT_STEP = {
    None: "/app-harness:spec <description de la fonctionnalité>",
    "spec": "faire valider la spec, puis /app-harness:plan",
    "plan": "faire valider le plan, puis /app-harness:implement",
    "implement": "/app-harness:review",
    "review": "corriger les points bloquants, puis /app-harness:ship",
    "ship": "/app-harness:ship (finaliser le commit)",
    "done": "/app-harness:spec <prochaine fonctionnalité>",
}

DEFAULT_CONFIG = {"stop_gate": True, "stop_gate_level": "standard", "secret_guard": True, "gates": []}

IGNORED_DIRS = {
    ".git", ".harness", ".venv", "venv", "node_modules", "__pycache__",
    ".mypy_cache", ".ruff_cache", ".pytest_cache", "dist", "build", ".tox",
    "bin", "obj", "target", ".idea", ".vscode", "htmlcov",
}


# --------------------------------------------------------------------------- #
# Projet et fichiers d'état
# --------------------------------------------------------------------------- #
def project_root(start: str | os.PathLike | None = None) -> Path:
    """Remonte depuis `start` jusqu'au dossier contenant .harness ou .git."""
    here = Path(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / HARNESS_DIR).is_dir() or (candidate / ".git").exists():
            return candidate
    return here


def harness_enabled(root: Path) -> bool:
    return (root / HARNESS_DIR).is_dir()


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_config(root: Path) -> dict:
    return _read_json(root / HARNESS_DIR / CONFIG_FILE, {})


DOCKER_PREFIX_ENV = "APP_HARNESS_DOCKER_PREFIX"
_DOCKER_PREFIX = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,18}[a-z0-9])?$")


def normalize_docker_prefix(prefix: str | None) -> str:
    """Préfixe des noms Docker (projet Compose, conteneurs, image) : vide ou 1 à 20 caractères a-z, 0-9, tiret."""
    value = (prefix or "").strip().lower().strip("-")
    if value and not _DOCKER_PREFIX.match(value):
        raise ValueError(
            f"préfixe Docker invalide : {prefix!r} (lettres minuscules, chiffres et tirets, 20 caractères au maximum)"
        )
    return value


def docker_name(slug: str, prefix: str | None) -> str:
    """Nom Docker d'une application : « <préfixe>-<slug> », sans doubler un préfixe déjà présent."""
    value = normalize_docker_prefix(prefix)
    if not value or slug == value or slug.startswith(value + "-"):
        return slug
    return f"{value}-{slug}"


def load_state(root: Path) -> dict:
    return _read_json(root / HARNESS_DIR / STATE_FILE, {"feature": None, "phase": None, "history": []})


def save_state(root: Path, state: dict) -> None:
    state["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _write_json(root / HARNESS_DIR / STATE_FILE, state)


def init_harness(root: Path, config: dict | None = None) -> Path:
    """Crée .harness/ (config, état, dossiers specs/plans/reviews) sans écraser l'existant."""
    hdir = root / HARNESS_DIR
    for sub in ("specs", "plans", "reviews"):
        (hdir / sub).mkdir(parents=True, exist_ok=True)
        keep = hdir / sub / ".gitkeep"
        if not keep.exists():
            keep.touch()
    if not (hdir / CONFIG_FILE).exists():
        _write_json(hdir / CONFIG_FILE, config or DEFAULT_CONFIG)
    if not (hdir / STATE_FILE).exists():
        save_state(root, {"feature": None, "phase": None, "history": []})
    gi = hdir / ".gitignore"
    if not gi.exists():
        gi.write_text(f"{LAST_GATES_FILE}\nstop_gate.json\nstudio-run.log\n*.tmp\n", encoding="utf-8")
    return hdir


def set_phase(root: Path, phase: str, feature: str | None = None, note: str | None = None) -> dict:
    if phase not in PHASES:
        raise ValueError(f"phase inconnue '{phase}', attendu : {', '.join(PHASES)}")
    state = load_state(root)
    if feature:
        state["feature"] = feature
    state["phase"] = phase
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "feature": state.get("feature"), "phase": phase}
    if note:
        entry["note"] = note
    state.setdefault("history", []).append(entry)
    state["history"] = state["history"][-50:]
    save_state(root, state)
    return state


# --------------------------------------------------------------------------- #
# Détection de stack
# --------------------------------------------------------------------------- #
def detect_stack(root: Path) -> dict:
    """Retourne les technologies présentes à la racine du projet."""
    def has(*names: str) -> bool:
        return any((root / n).exists() for n in names)

    stacks: list[str] = []
    if has("pyproject.toml", "setup.py", "requirements.txt"):
        stacks.append("python")
    if has("package.json"):
        stacks.append("node")
    if any(root.glob("*.sln")) or any(root.glob("*.csproj")):
        stacks.append("dotnet")
    if has("go.mod"):
        stacks.append("go")
    if has("pom.xml", "build.gradle", "build.gradle.kts"):
        stacks.append("java")

    docker = {
        "dockerfile": has("Dockerfile"),
        "compose": has("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"),
    }
    python = {}
    if "python" in stacks:
        pyproject = (root / "pyproject.toml").read_text(encoding="utf-8", errors="ignore") if has("pyproject.toml") else ""
        python = {
            "uv": has("uv.lock") or ("[tool.uv" in pyproject) or shutil.which("uv") is not None,
            "ruff": "ruff" in pyproject,
            "mypy": "mypy" in pyproject,
            "pytest": "pytest" in pyproject or has("pytest.ini", "tests"),
        }
    return {"root": str(root), "stacks": stacks, "docker": docker, "python": python}


# --------------------------------------------------------------------------- #
# Quality gates
# --------------------------------------------------------------------------- #
@dataclass
class Gate:
    name: str
    cmd: list[str]
    level: str = "fast"  # fast | standard | full
    timeout: int = 600


@dataclass
class GateResult:
    name: str
    cmd: str
    ok: bool
    seconds: float
    output: str = ""
    skipped: bool = False


@dataclass
class GatesReport:
    ok: bool
    level: str
    at: float
    results: list[GateResult] = field(default_factory=list)


LEVEL_ORDER = {"fast": 0, "standard": 1, "full": 2}

DOCKER_DOWN_MARKERS = (
    "failed to connect to the docker API",
    "Cannot connect to the Docker daemon",
    "error during connect",
    "docker daemon is not running",
)


def _py(cmd: list[str], uv: bool) -> list[str]:
    return ["uv", "run", *cmd] if uv else cmd


def default_gates(root: Path) -> list[Gate]:
    info = detect_stack(root)
    gates: list[Gate] = []
    if "python" in info["stacks"]:
        p = info["python"]
        uv = bool(p.get("uv"))
        gates.append(Gate("ruff-lint", _py(["ruff", "check", "."], uv) if p.get("ruff") else ["uvx", "ruff", "check", "."]))
        gates.append(Gate("ruff-format", _py(["ruff", "format", "--check", "."], uv) if p.get("ruff") else ["uvx", "ruff", "format", "--check", "."]))
        if p.get("mypy"):
            gates.append(Gate("mypy", _py(["mypy", "."], uv), "standard"))
        if p.get("pytest"):
            gates.append(Gate("pytest", _py(["pytest", "-q"], uv), "standard"))
    if "node" in info["stacks"]:
        scripts = _read_json(root / "package.json", {}).get("scripts", {})
        for name in ("lint", "typecheck", "test"):
            if name in scripts:
                gates.append(Gate(f"npm-{name}", ["npm", "run", name, "--silent"], "fast" if name == "lint" else "standard"))
    if "dotnet" in info["stacks"]:
        gates.append(Gate("dotnet-build", ["dotnet", "build", "--nologo", "-warnaserror"], "standard"))
        gates.append(Gate("dotnet-test", ["dotnet", "test", "--nologo"], "standard"))
    if "go" in info["stacks"]:
        gates.append(Gate("go-vet", ["go", "vet", "./..."]))
        gates.append(Gate("go-test", ["go", "test", "./..."], "standard"))
    if info["docker"]["compose"]:
        gates.append(Gate("compose-config", ["docker", "compose", "config", "--quiet"], "standard", 60))
    if info["docker"]["dockerfile"]:
        gates.append(Gate("docker-build", ["docker", "build", "-q", "-t", f"{root.name.lower()}:harness-check", "."], "full", 1200))
    return gates


def configured_gates(root: Path) -> list[Gate]:
    """Gates définies dans .harness/config.json, sinon détection automatique."""
    cfg = load_config(root).get("gates")
    if not cfg:
        return default_gates(root)
    gates = []
    for g in cfg:
        cmd = g["cmd"] if isinstance(g["cmd"], list) else g["cmd"].split()
        gates.append(Gate(g["name"], cmd, g.get("level", "standard"), int(g.get("timeout", 600))))
    return gates


def run_gates(root: Path, level: str = "standard", only: list[str] | None = None) -> GatesReport:
    results: list[GateResult] = []
    for gate in configured_gates(root):
        if LEVEL_ORDER.get(gate.level, 1) > LEVEL_ORDER[level]:
            continue
        if only and gate.name not in only:
            continue
        exe = shutil.which(gate.cmd[0])
        if exe is None:
            results.append(GateResult(gate.name, " ".join(gate.cmd), True, 0.0, f"'{gate.cmd[0]}' introuvable : gate ignorée", skipped=True))
            continue
        start = time.time()
        try:
            proc = subprocess.run(
                [exe, *gate.cmd[1:]], cwd=root, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=gate.timeout,
            )
            ok, out = proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except subprocess.TimeoutExpired:
            ok, out = False, f"timeout après {gate.timeout}s"
        skipped = False
        if not ok and gate.cmd[0] == "docker" and any(m in out for m in DOCKER_DOWN_MARKERS):
            ok, skipped, out = True, True, "daemon Docker indisponible : gate ignorée (démarre Docker pour la vérifier)"
        results.append(GateResult(gate.name, " ".join(gate.cmd), ok, round(time.time() - start, 1), out[-4000:], skipped))
    report = GatesReport(all(r.ok for r in results), level, time.time(), results)
    if harness_enabled(root):
        _write_json(root / HARNESS_DIR / LAST_GATES_FILE, asdict(report))
    return report


def last_gates(root: Path) -> dict | None:
    return _read_json(root / HARNESS_DIR / LAST_GATES_FILE, None)


def newest_source_mtime(root: Path) -> float:
    newest = 0.0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
        for f in filenames:
            try:
                newest = max(newest, os.path.getmtime(os.path.join(dirpath, f)))
            except OSError:
                pass
    return newest


def format_report(report: GatesReport) -> str:
    if not report.results:
        return "Aucune quality gate détectée : définis-les dans .harness/config.json (clé \"gates\")."
    lines = [f"Quality gates ({report.level}) : {'OK' if report.ok else 'ÉCHEC'}"]
    for r in report.results:
        mark = "SKIP" if r.skipped else ("OK  " if r.ok else "FAIL")
        lines.append(f"  [{mark}] {r.name:<16} {r.seconds:>6.1f}s  {r.cmd}")
    for r in report.results:
        if not r.ok:
            lines.append(f"\n--- {r.name} ---\n{r.output}")
        elif r.skipped:
            lines.append(f"  (SKIP {r.name} : {r.output})")
    return "\n".join(lines)


def utf8_stdio() -> None:
    """Évite les UnicodeEncodeError sur les consoles Windows (cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def read_hook_input() -> dict:
    try:
        return json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
