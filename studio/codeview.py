"""Read-only view of an application's code from the Studio: files, content, Git history and remote repository.

For people who have neither Git nor Forgejo at hand: the Studio shows what the agents generated. Nothing is ever
written; only the application's own folder can be read (paths are resolved and checked), and Git runs with fixed
arguments.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

MAX_FILES = 3000
MAX_SIZE = 512 * 1024  # larger files: shown as "too large"
LOG_SIZE = 60
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SSH_REMOTE = re.compile(r"^(?:ssh://)?git@([^:/]+)[:/](.+?)(?:\.git)?/?$")


def _git(folder: Path, *args: str, timeout: float = 20) -> str | None:
    git = shutil.which("git")
    if not git or not (folder / ".git").exists():
        return None
    try:
        out = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
            [git, "-c", "core.quotepath=off", "-C", str(folder), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
            creationflags=NO_WINDOW, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def tree(folder: Path) -> dict[str, Any]:
    """Files of the application: those tracked by Git, otherwise the folder without caches and environments."""
    # tracked files and new files not yet committed (those ignored by .gitignore excluded)
    listed = _git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listed:
        names = sorted(n for n in listed.split("\0") if n)
        source = "git"
    else:
        names = []
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            rel = Path(root).relative_to(folder)
            names += [(rel / f).as_posix() for f in sorted(files)]
            if len(names) > MAX_FILES:
                break
        source = "folder"
    files = []
    for name in names[:MAX_FILES]:
        try:
            size = (folder / name).stat().st_size
        except OSError:
            continue
        files.append({"path": name, "size": size})
    return {"files": files, "truncated": len(names) > MAX_FILES, "source": source}


def _inside(folder: Path, rel: str) -> Path:
    if not rel or "\0" in rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        raise ValueError("Invalid file path.")
    target = (folder / rel).resolve()
    if not target.is_relative_to(folder.resolve()) or ".git" in target.relative_to(folder.resolve()).parts:
        raise ValueError("Invalid file path.")
    return target


def read(folder: Path, rel: str) -> dict[str, Any]:
    """Text content of a file of the application (binary and very large files are only described)."""
    target = _inside(folder, rel)
    if not target.is_file():
        raise FileNotFoundError(rel)
    size = target.stat().st_size
    out: dict[str, Any] = {"path": rel, "size": size, "text": None, "reason": ""}
    if size > MAX_SIZE:
        out["reason"] = "too_large"
        return out
    data = target.read_bytes()
    if b"\0" in data[:8192]:
        out["reason"] = "binary"
        return out
    try:
        out["text"] = data.decode("utf-8")
    except UnicodeDecodeError:
        out["text"] = data.decode("latin-1")
    return out


def web_url(remote: str) -> str:
    """Browser address of a Git remote (credentials removed); empty if it has none (local path…)."""
    remote = remote.strip()
    if m := SSH_REMOTE.match(remote):
        return f"https://{m.group(1)}/{m.group(2)}"
    m = re.match(r"^(https?)://(?:[^@/]*@)?([^/]+)(/.*?)(?:\.git)?/?$", remote)
    return f"{m.group(1)}://{m.group(2)}{m.group(3)}" if m else ""


def history(folder: Path) -> dict[str, Any]:
    """Last commits, current branch and remote repository of the application."""
    if _git(folder, "rev-parse", "--git-dir") is None:
        return {"git": False, "commits": [], "branch": "", "remote": ""}
    raw = "" if _git(folder, "rev-parse", "--verify", "-q", "HEAD") is None else _git(folder, "log", f"-n{LOG_SIZE}", "--date=iso-strict", "--pretty=format:%H%x1f%an%x1f%ad%x1f%s%x1e") or ""
    commits = []
    for entry in raw.split("\x1e"):
        parts = entry.strip("\n").split("\x1f")
        if len(parts) == 4:
            commits.append({"hash": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
    branch = (_git(folder, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    remote = web_url(_git(folder, "remote", "get-url", "origin") or "")
    return {"git": True, "commits": commits, "branch": branch, "remote": remote}


def show(folder: Path, commit: str) -> dict[str, Any]:
    """Files changed by a commit, with the diff (cut at MAX_SIZE)."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        raise ValueError("Invalid commit.")
    diff = _git(folder, "show", "--stat", "--patch", "--format=%H%n%an%n%ad%n%s%n%n%b", "--date=iso-strict", commit, timeout=30)
    if diff is None:
        raise FileNotFoundError(commit)
    return {"hash": commit, "text": diff[:MAX_SIZE], "truncated": len(diff) > MAX_SIZE}
