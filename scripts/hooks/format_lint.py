#!/usr/bin/env python3
"""Hook PostToolUse (Write|Edit|MultiEdit) : formate et lint le fichier modifié.

Actif seulement dans un projet harnaché (dossier .harness/).
- .py   : ruff format + ruff check --fix ; les erreurs restantes sont renvoyées à Claude (exit 2) ;
- .json : vérifie que le JSON est valide ;
- .js/.ts/.tsx/.jsx/.css/.md : prettier si installé localement dans node_modules.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from _bootstrap import SCRIPTS_DIR  # noqa: F401
from harness_lib import harness_enabled, project_root, read_hook_input, utf8_stdio

PRETTIER_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".css", ".scss", ".vue"}


def ruff_cmd(root: Path) -> list[str] | None:
    for candidate in (root / ".venv" / "Scripts" / "ruff.exe", root / ".venv" / "bin" / "ruff"):
        if candidate.exists():
            return [str(candidate)]
    if exe := shutil.which("ruff"):
        return [exe]
    if exe := shutil.which("uvx"):
        return [exe, "ruff"]
    return None


def run(cmd: list[str], cwd: Path, timeout: int = 45) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def handle_python(path: Path, root: Path) -> str | None:
    ruff = ruff_cmd(root)
    if ruff is None:
        return None
    run([*ruff, "format", "--quiet", str(path)], root)
    run([*ruff, "check", "--fix", "--quiet", str(path)], root)
    proc = run([*ruff, "check", "--output-format", "concise", str(path)], root)
    if proc.returncode != 0:
        return f"ruff signale des problèmes dans {path.name} (corrige-les) :\n{(proc.stdout + proc.stderr).strip()[-3000:]}"
    return None


def handle_json(path: Path) -> str | None:
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return f"JSON invalide dans {path.name} : {exc}"
    return None


def handle_prettier(path: Path, root: Path) -> None:
    bin_dir = root / "node_modules" / ".bin"
    prettier = next((p for p in (bin_dir / "prettier.cmd", bin_dir / "prettier") if p.exists()), None)
    if prettier:
        run([str(prettier), "--write", "--log-level", "warn", str(path)], root)


def main() -> int:
    utf8_stdio()
    data = read_hook_input()
    file_path = (data.get("tool_input") or {}).get("file_path")
    if not file_path:
        return 0
    path = Path(file_path)
    root = project_root(data.get("cwd") or path.parent)
    if not harness_enabled(root) or not path.exists():
        return 0
    try:
        suffix = path.suffix.lower()
        problem = None
        if suffix in {".py", ".pyi"}:
            problem = handle_python(path, root)
        elif suffix == ".json":
            problem = handle_json(path)
        elif suffix in PRETTIER_SUFFIXES:
            handle_prettier(path, root)
    except (subprocess.TimeoutExpired, OSError):
        return 0  # ne jamais bloquer le flux pour une erreur d'outillage
    if problem:
        print(f"[app-harness] {problem}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
