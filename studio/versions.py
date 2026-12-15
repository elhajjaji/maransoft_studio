"""Versions of an application: what was asked, what was released, what can still be restored.

A *version* is one release of the application: the change requests integrated together, the commit that holds
them, the image published under that number and, on the server, a copy of the data taken just before the update.
The list is read from the application's Git history (commit subjects written by the Studio), so it needs no
second bookkeeping; only what Git cannot say (purged, data copies) is kept in the registry (`version_meta`).

Purging a version removes its image and its data copy; the line stays in the history (request, date, commit) but
the version can no longer be restored.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Log = Callable[[str], None]

INITIAL = re.compile(r"^(?:Initial commit of |.* as built \()")
INTEGRATED = re.compile(r"^Change requests integrated, description version (\d+)")
VERSION = re.compile(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)
SAFE_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")


def _git(dest: Path, *args: str) -> str:
    exe = shutil.which("git") or "git"
    try:
        out = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
            [exe, *args], cwd=dest, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, check=False, creationflags=NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split(".") if p.isdigit())


def _version_at(dest: Path, commit: str) -> str:
    text = _git(dest, "show", f"{commit}:pyproject.toml")
    start = text.find("[project]")
    match = VERSION.search(text, max(start, 0))
    return match.group(1) if match else ""


def _read_version(dest: Path) -> str:
    try:
        text = (dest / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return ""
    match = VERSION.search(text, max(text.find("[project]"), 0))
    return match.group(1) if match else ""


def git_releases(dest: Path) -> list[dict[str, Any]]:
    """Releases found in the Git history, oldest first: {version, commit, at, author, built}. `built` is the last
    description version (request number) the release includes."""
    out = _git(dest, "log", "--reverse", "--format=%H%x1f%aI%x1f%an%x1f%s")
    releases: list[dict[str, Any]] = []
    for line in out.splitlines():
        commit, _, rest = line.partition("\x1f")
        at, _, rest = rest.partition("\x1f")
        author, _, subject = rest.partition("\x1f")
        built = 1 if INITIAL.match(subject) else None
        if (m := INTEGRATED.match(subject)) is not None:
            built = int(m.group(1))
        if built is None:
            continue
        version = _version_at(dest, commit)
        if version:
            releases.append({"version": version, "commit": commit, "at": at, "author": author, "built": built})
    return releases


def image_version(image: str) -> str:
    """Tag of an image reference (registry:port/org/name:1.2.3 → 1.2.3)."""
    tail = image.rsplit("/", 1)[-1]
    return tail.partition(":")[2]


def backup_folder(home: Path, slug: str, version: str) -> Path:
    if not (SAFE_NAME.match(slug) and SAFE_VERSION.match(version)):
        raise ValueError("Invalid application or version.")
    return home / "backups" / slug / version


def valid_tag(name: str) -> bool:
    return bool(TAG.match(name)) and not name.endswith((".lock", ".")) and not SAFE_VERSION.match(name)


def git_tag(dest: Path, name: str, commit: str, delete: bool = False) -> bool:
    """Creates (or deletes) a Git tag on the release's commit. False if it fails (e.g. the tag already exists)."""
    exe = shutil.which("git") or "git"
    cmd = [exe, "tag", "-d", name] if delete else [exe, "tag", name, commit]
    try:
        return subprocess.run(cmd, cwd=dest, capture_output=True, timeout=60, check=False, creationflags=NO_WINDOW).returncode == 0  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return False


def folder_size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.glob("*.tgz")) if folder.is_dir() else 0


def version_list(app: dict[str, Any], home: Path, server: bool) -> list[dict[str, Any]]:
    """The versions of the application, newest first, with what can be done with each."""
    dest = Path(app.get("path", ""))
    releases = git_releases(dest) if dest.is_dir() else []
    if not releases and dest.is_dir() and (current := _read_version(dest)):
        # Never committed (workstation): the application as built is its first and only version.
        releases = [{"version": current, "commit": "", "at": str(app.get("created") or ""), "author": str(app.get("owner_name") or ""), "built": 1}]
    history = app.get("brief_history") or []
    meta = app.get("version_meta") or {}
    live = image_version(str(app.get("image") or "")) if server else ""
    if not live and releases:
        live = max((r["version"] for r in releases), key=version_key)
    out: list[dict[str, Any]] = []
    previous = 0
    for release in releases:
        asked = [e for e in history if previous < e.get("version", 0) <= release["built"]]
        previous = max(previous, release["built"])
        version = release["version"]
        info = meta.get(version) or {}
        folder = backup_folder(home, str(app.get("slug") or dest.name), version) if server else None
        data = folder_size(folder) if folder else 0
        purged = bool(info.get("purged"))
        out.append(
            {
                "version": version,
                "commit": release["commit"][:10],
                "at": release["at"],
                "author": release["author"],
                "requests": [
                    {"version": e["version"], "kind": e.get("kind", ""), "text": e["text"], "dropped": bool(e.get("dropped"))}
                    for e in asked
                ],
                "tag": str(info.get("tag") or ""),
                "initial": release["built"] == 1 and not out,
                "live": version == live,
                "purged": purged,
                "data": data,
                "can_restore": server and not purged and version != live,
            }
        )
    out.reverse()
    return out


# -- data copies (server: the application's Compose volumes)


def _run(cmd: list[str], log: Log, stdin: Any = None, stdout: Any = None, timeout: int = 900) -> int:
    log("$ " + " ".join(cmd[:6]) + (" …" if len(cmd) > 6 else ""))
    try:
        proc = subprocess.run(  # noqa: S603 - fixed arguments
            cmd, stdin=stdin, stdout=stdout if stdout is not None else subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=timeout, check=False, creationflags=NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"  {exc}")
        return 1
    if proc.returncode != 0 and proc.stderr:
        log("  " + proc.stderr.decode("utf-8", "replace").strip()[-300:])
    return proc.returncode


def project_volumes(project: str) -> list[str]:
    docker = shutil.which("docker") or "docker"
    try:
        out = subprocess.run(  # noqa: S603 - fixed arguments
            [docker, "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"],
            capture_output=True, text=True, timeout=60, check=False, creationflags=NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return []
    return [v.strip() for v in out.stdout.splitlines() if SAFE_NAME.match(v.strip())]


def backup_data(project: str, image: str, folder: Path, log: Log) -> bool:
    """Copies each volume of the project to <folder>/<volume>.tgz (the application must be stopped: consistent
    SQLite file). Run through the application's own image (it has tar)."""
    volumes = project_volumes(project)
    if not volumes:
        log("No data volume to copy")
        return False
    if folder.is_dir():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    docker = shutil.which("docker") or "docker"
    for volume in volumes:
        with (folder / f"{volume}.tgz").open("wb") as target:
            code = _run(
                [docker, "run", "--rm", "--user", "0", "-v", f"{volume}:/v:ro", "--entrypoint", "tar", image, "cz", "-C", "/v", "."],
                log, stdout=target,
            )  # fmt: skip
        if code != 0:
            shutil.rmtree(folder, ignore_errors=True)
            return False
    log(f"Data copied: {len(volumes)} volume(s), {folder_size(folder) // 1024} KB")
    return True


def restore_data(project: str, image: str, folder: Path, log: Log) -> bool:
    """Puts the copied data back in the project's volumes (replaces their content)."""
    docker = shutil.which("docker") or "docker"
    files = sorted(folder.glob("*.tgz"))
    if not files:
        log("No data copy for this version")
        return False
    existing = set(project_volumes(project))
    for file in files:
        volume = file.name.removesuffix(".tgz")
        if volume not in existing:
            log(f"Volume {volume} no longer exists: skipped")
            continue
        with file.open("rb") as source:
            code = _run(
                [docker, "run", "--rm", "-i", "--user", "0", "-v", f"{volume}:/v", "--entrypoint", "sh", image,
                 "-c", "find /v -mindepth 1 -delete && tar xz -C /v"],
                log, stdin=source,
            )  # fmt: skip
        if code != 0:
            return False
    log("Data restored")
    return True


def remove_backup(home: Path, slug: str, version: str) -> bool:
    folder = backup_folder(home, slug, version)
    existed = folder.is_dir()
    shutil.rmtree(folder, ignore_errors=True)
    return existed


def set_pyproject_version(dest: Path, version: str) -> bool:
    """Puts `version` in the [project] section of pyproject.toml (the next update starts above every release)."""
    path = dest / "pyproject.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    start = text.find("[project]")
    match = re.compile(r'^(version\s*=\s*")\d+\.\d+\.\d+(")', re.MULTILINE).search(text, max(start, 0))
    if not match or not SAFE_VERSION.match(version):
        return False
    path.write_text(text[: match.start()] + f"{match.group(1)}{version}{match.group(2)}" + text[match.end() :], encoding="utf-8", newline="\n")
    return True
