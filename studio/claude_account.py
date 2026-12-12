"""Claude Code on the workstation: installed? signed in? Sign-in, sign-out and installation from the Studio.

The agents (Writer, Developer) run Claude Code (`claude -p`). On a workstation they use the person's own
Claude Code sign-in: this module reads it (`claude auth status`) and drives `claude auth login`, which opens
the Anthropic sign-in page in the browser; when that page shows a code instead of returning by itself, the
code is passed to the command on its standard input. On the server the agents use an API key
(deploy/secrets/anthropic-api-key): none of this is offered there.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Where the official installer puts the command: found even before the Studio's PATH knows it.
FALLBACK_DIRS: tuple[Path, ...] = (Path.home() / ".local" / "bin",)
INSTALLER = (
    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://claude.ai/install.ps1 | iex"]
    if sys.platform == "win32"
    else ["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]
)
INSTALL_HINT = "irm https://claude.ai/install.ps1 | iex" if sys.platform == "win32" else "curl -fsSL https://claude.ai/install.sh | bash"
METHODS = {"claudeai": "--claudeai", "console": "--console"}
URL = re.compile(r"https://[^\s\"'<>]+")
CODE = re.compile(r"^[A-Za-z0-9#._~+/=-]{6,2048}$")  # what the sign-in page shows: no spaces, no line breaks
STATUS_TTL = 30.0  # seconds: /api/env and each agent call read the status
LOGIN_TTL = 15 * 60  # an unfinished sign-in is abandoned after this


class AccountError(Exception):
    """Refusal shown to the person (Claude Code missing, invalid code…)."""


def exe() -> str | None:
    """The `claude` command: on the PATH, otherwise where the official installer puts it."""
    found = shutil.which("claude")
    if found:
        return found
    for folder in FALLBACK_DIRS:
        for name in ("claude.exe", "claude"):
            if (folder / name).is_file():
                return str(folder / name)
    return None


def _env() -> dict[str, str]:
    """The person's environment (their Claude Code configuration), without the Studio's virtual environment."""
    return {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}}


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess[str] | None:
    path = exe()
    if not path:
        return None
    try:
        return subprocess.run(
            [path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None


_cache: dict[str, Any] = {"at": 0.0, "value": None}
_cache_lock = threading.Lock()


def forget() -> None:
    """After a sign-in, a sign-out or an installation: the next reading asks Claude Code again."""
    with _cache_lock:
        _cache["at"] = 0.0


def auth_status(fresh: bool = False) -> dict[str, Any] | None:
    """Sign-in state from `claude auth status --json`; None when unknown (not installed, old version, timeout)."""
    with _cache_lock:
        if not fresh and time.monotonic() - _cache["at"] < STATUS_TTL:
            cached: dict[str, Any] | None = _cache["value"]
            return cached
    proc = _run(["auth", "status", "--json"], 20)
    value: dict[str, Any] | None = None
    if proc is not None:
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            data = None
        if isinstance(data, dict) and "loggedIn" in data:
            value = {
                "logged_in": bool(data.get("loggedIn")),
                "method": str(data.get("authMethod") or ""),
                "plan": str(data.get("subscriptionType") or data.get("planTier") or ""),
                "email": str(data.get("email") or ""),
            }
    with _cache_lock:
        _cache.update(at=time.monotonic(), value=value)
    return value


def version() -> str:
    proc = _run(["--version"], 15)
    return proc.stdout.strip().splitlines()[0] if proc and proc.returncode == 0 and proc.stdout.strip() else ""


def logout() -> None:
    proc = _run(["auth", "logout"], 30)
    forget()
    if proc is None or proc.returncode != 0:
        raise AccountError("Claude Code could not sign out.")


class _Process:
    """A long command (sign-in, installation) whose output is kept for the Studio's page."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen[str] | None = None
        self.lines: list[str] = []
        self.started = 0.0

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _launch(self, args: list[str]) -> None:
        self.lines = []
        self.started = time.monotonic()
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", env=_env(), creationflags=NO_WINDOW,
        )  # fmt: skip
        proc = self.proc
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()

    def _read(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                with self.lock:
                    self.lines = [*self.lines[-199:], line]
        proc.wait()
        forget()

    def cancel(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def _wait(self, until: Any, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.running() and not until():
            time.sleep(0.2)

    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()


class Login(_Process):
    """`claude auth login`: the sign-in page opens in the browser; its address is also given to the page."""

    def __init__(self) -> None:
        super().__init__()
        self.method = ""

    def url(self) -> str:
        with self.lock:
            for line in self.lines:
                if m := URL.search(line):
                    return m.group(0)
        return ""

    def start(self, method: str) -> dict[str, Any]:
        if method not in METHODS:
            raise AccountError("Unknown sign-in method.")
        path = exe()
        if not path:
            raise AccountError("Claude Code is not installed.")
        self.cancel()
        self.method = method
        self._launch([path, "auth", "login", METHODS[method]])
        self._wait(lambda: bool(self.url()), 15)
        expiry = threading.Timer(LOGIN_TTL, self._expire, args=(self.proc,))
        expiry.daemon = True  # never keeps the Studio alive when it stops
        expiry.start()
        return self.snapshot()

    def _expire(self, proc: subprocess.Popen[str] | None) -> None:
        if proc is self.proc:
            self.cancel()

    def send_code(self, code: str) -> dict[str, Any]:
        code = code.strip()
        if not CODE.match(code):
            raise AccountError("Paste the code exactly as the sign-in page shows it.")
        proc = self.proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            raise AccountError("No sign-in in progress: start again.")
        try:
            proc.stdin.write(code + "\n")
            proc.stdin.flush()
        except OSError as exc:
            raise AccountError("Claude Code no longer accepts the code: start the sign-in again.") from exc
        self._wait(lambda: False, 30)
        forget()
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            lines = [URL.sub("…", line) for line in self.lines[-6:]]
        return {"running": self.running(), "method": self.method, "url": self.url(), "exit": self.exit_code(), "output": lines}


class Installer(_Process):
    """Anthropic's official installer (native build of Claude Code, in ~/.local/bin)."""

    def start(self) -> dict[str, Any]:
        if self.running():
            return self.snapshot()
        if exe():
            raise AccountError("Claude Code is already installed.")
        try:
            self._launch(INSTALLER)
        except OSError as exc:
            raise AccountError(f"The installer could not start: {exc.strerror or exc}") from exc
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            lines = self.lines[-12:]
        return {"running": self.running(), "exit": self.exit_code(), "output": lines, "command": INSTALL_HINT}


def overview(login: Login, installer: Installer, fresh: bool = False) -> dict[str, Any]:
    """Everything the Claude Code dialog shows (workstation: the person's own account)."""
    path = exe()
    return {
        "installed": path is not None,
        "version": version() if path else "",
        "auth": auth_status(fresh) if path else None,
        "login": login.snapshot(),
        "install": installer.snapshot(),
    }
