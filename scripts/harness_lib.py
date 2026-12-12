"""Shared library of the app-harness harness (stdlib only).

Provides: project location, dev cycle state, stack detection
and the definition of the quality gates.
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
    None: "/app-harness:spec <feature description>",
    "spec": "get the spec approved, then /app-harness:plan",
    "plan": "get the plan approved, then /app-harness:implement",
    "implement": "/app-harness:review",
    "review": "fix the blocking points, then /app-harness:ship",
    "ship": "/app-harness:ship (finalise the commit)",
    "done": "/app-harness:spec <next feature>",
}

DEFAULT_CONFIG = {"stop_gate": True, "stop_gate_level": "standard", "secret_guard": True, "gates": []}

IGNORED_DIRS = {
    ".git", ".harness", ".venv", "venv", "node_modules", "__pycache__",
    ".mypy_cache", ".ruff_cache", ".pytest_cache", "dist", "build", ".tox",
    "bin", "obj", "target", ".idea", ".vscode", "htmlcov",
}


# --------------------------------------------------------------------------- #
# Project and state files
# --------------------------------------------------------------------------- #
def project_root(start: str | os.PathLike | None = None) -> Path:
    """Walks up from `start` to the folder containing .harness or .git."""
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
    """Prefix of Docker names (Compose project, containers, image): empty or 1 to 20 characters a-z, 0-9, hyphen."""
    value = (prefix or "").strip().lower().strip("-")
    if value and not _DOCKER_PREFIX.match(value):
        raise ValueError(
            f"invalid Docker prefix: {prefix!r} (lowercase letters, digits and hyphens, 20 characters at most)"
        )
    return value


def docker_name(slug: str, prefix: str | None) -> str:
    """Docker name of an application: "<prefix>-<slug>", without doubling a prefix already present."""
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
    """Creates .harness/ (config, state, specs/plans/reviews folders) without overwriting what exists."""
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
        raise ValueError(f"unknown phase '{phase}', expected: {', '.join(PHASES)}")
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
# Stack detection
# --------------------------------------------------------------------------- #
def detect_stack(root: Path) -> dict:
    """Returns the technologies present at the project root."""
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
    """Gates defined in .harness/config.json, otherwise automatic detection."""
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
            results.append(GateResult(gate.name, " ".join(gate.cmd), True, 0.0, f"'{gate.cmd[0]}' not found: gate skipped", skipped=True))
            continue
        start = time.time()
        try:
            proc = subprocess.run(
                [exe, *gate.cmd[1:]], cwd=root, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=gate.timeout,
            )
            ok, out = proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except subprocess.TimeoutExpired:
            ok, out = False, f"timeout after {gate.timeout}s"
        skipped = False
        if not ok and gate.cmd[0] == "docker" and any(m in out for m in DOCKER_DOWN_MARKERS):
            ok, skipped, out = True, True, "Docker daemon unavailable: gate skipped (start Docker to check it)"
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
        return "No quality gate detected: define them in .harness/config.json (\"gates\" key)."
    lines = [f"Quality gates ({report.level}): {'OK' if report.ok else 'FAILED'}"]
    for r in report.results:
        mark = "SKIP" if r.skipped else ("OK  " if r.ok else "FAIL")
        lines.append(f"  [{mark}] {r.name:<16} {r.seconds:>6.1f}s  {r.cmd}")
    for r in report.results:
        if not r.ok:
            lines.append(f"\n--- {r.name} ---\n{r.output}")
        elif r.skipped:
            lines.append(f"  (SKIP {r.name}: {r.output})")
    return "\n".join(lines)


def utf8_stdio() -> None:
    """Avoids UnicodeEncodeError on Windows consoles (cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def read_hook_input() -> dict:
    try:
        return json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
