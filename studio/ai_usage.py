"""AI usage: share of the Claude subscription's limits already used (5-hour session, 7-day window).

Claude Code reports these limits in its stream-json output (`rate_limit_event`), at each request. The Studio keeps the
last values seen:
- during each run of the Developer agent (developer.py passes the events on to `record`);
- by a short probe (`probe`): a one-word request to the smallest model, stopped as soon as the limits arrive.
  It runs when the values are older than PROBE_AGE and somebody looks at the indicator, or on request (Refresh),
  never more than once per PROBE_GAP.

With an API key (no subscription) Claude Code sends no session limit: the indicator then says so.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import claude_account

FILE = "ai-usage.json"
PROBE_AGE = 15 * 60  # older values are refreshed in the background when the indicator is displayed
PROBE_GAP = 60  # at most one probe per minute
PROBE_TIMEOUT = 60
WINDOWS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")

_lock = threading.Lock()
_state: dict[str, Any] = {"home": None, "latest": None, "probing": False, "last_probe": 0.0, "error": ""}


def configure(home: Path) -> None:
    """Where the last values are kept (they survive a restart of the Studio)."""
    with _lock:
        _state["home"] = home
        try:
            data = json.loads((home / FILE).read_text(encoding="utf-8"))
            _state["latest"] = data if isinstance(data, dict) and data.get("windows") else None
        except (OSError, ValueError):
            _state["latest"] = None


def parse(event: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
    """Snapshot of a Claude Code `rate_limit_event`; None for any other event."""
    if not isinstance(event, dict) or event.get("type") != "rate_limit_event":
        return None
    info = event.get("rate_limit_info") or {}
    windows: dict[str, dict[str, Any]] = {}
    for name, value in (info.get("unifiedWindows") or {}).items():
        if name in WINDOWS and isinstance(value, dict) and isinstance(value.get("utilization"), int | float):
            windows[name] = {
                "percent": max(0, min(100, round(float(value["utilization"]) * 100))),
                "resets_at": int(value.get("resetsAt") or 0),
                "status": str(value.get("status") or ""),
            }
    if not windows and isinstance(info.get("utilization"), int | float) and info.get("rateLimitType") in WINDOWS:
        windows[info["rateLimitType"]] = {  # older Claude Code: only the window that applies
            "percent": max(0, min(100, round(float(info["utilization"]) * 100))),
            "resets_at": int(info.get("resetsAt") or 0),
            "status": str(info.get("status") or ""),
        }
    if not windows:
        return None
    return {
        "windows": windows,
        "status": str(info.get("status") or ""),
        "observed_at": int(now if now is not None else time.time()),
    }


def record(event: dict[str, Any]) -> bool:
    """Keeps the limits carried by a stream-json event (ignored if it carries none)."""
    snapshot = parse(event)
    if snapshot is None:
        return False
    with _lock:
        _state["latest"] = snapshot
        _state["error"] = ""
        home = _state["home"]
    if home:
        try:
            tmp = home / f".{FILE}.tmp"
            tmp.write_text(json.dumps(snapshot), encoding="utf-8")
            tmp.replace(home / FILE)
        except OSError:
            pass  # the in-memory value is enough
    return True


def view(now: float | None = None) -> dict[str, Any]:
    """What the indicator shows: the last values, their age, and whether a probe is running."""
    now = time.time() if now is None else now
    with _lock:
        latest, probing, error = _state["latest"], _state["probing"], _state["error"]
    if not latest:
        return {"available": False, "probing": probing, "error": error}
    windows = {k: dict(v) for k, v in latest["windows"].items() if not v["resets_at"] or v["resets_at"] > now - 60}
    expired = {k for k, v in latest["windows"].items() if v["resets_at"] and v["resets_at"] <= now - 60}
    for name in expired:  # the window ended since: its counter started again from zero
        windows[name] = {"percent": 0, "resets_at": 0, "status": "allowed"}
    return {
        "available": True,
        "windows": windows,
        "status": latest.get("status", ""),
        "observed_at": latest["observed_at"],
        "age": max(0, int(now - latest["observed_at"])),
        "probing": probing,
        "error": error,
    }


def stale(now: float | None = None) -> bool:
    now = time.time() if now is None else now
    with _lock:
        latest = _state["latest"]
    return not latest or now - latest["observed_at"] > PROBE_AGE


def probe_command() -> list[str]:
    return [
        claude_account.exe() or "claude", "-p",
        "--output-format", "stream-json", "--verbose",
        "--model", "haiku", "--max-turns", "1",
        "--setting-sources", "project,local", "--strict-mcp-config",
        "--disallowedTools", "Bash,Read,Write,Edit,MultiEdit,NotebookEdit,WebFetch,WebSearch,Agent,Task,Glob,Grep",
    ]  # fmt: skip


def probe(env: dict[str, str] | None = None) -> bool:
    """Short request to Claude Code, stopped at the first `rate_limit_event`. True if limits were read."""
    import developer  # here: developer.py imports this module

    if not claude_account.exe():
        _finish("Claude Code is not installed.")
        return False
    found = False
    with tempfile.TemporaryDirectory(prefix="maransoft-usage-") as cwd:
        try:
            proc = subprocess.Popen(  # noqa: S603 - resolved executable, fixed arguments
                probe_command(), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", env=developer.child_env(env),
                creationflags=claude_account.NO_WINDOW,
            )  # fmt: skip
        except OSError as exc:
            _finish(f"Claude Code does not start: {exc}")
            return False
        timer = threading.Timer(PROBE_TIMEOUT, proc.kill)
        timer.start()
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write("Reply with OK only.")
            proc.stdin.close()
            for raw in proc.stdout:
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if record(event):
                    found = True
                    break
                if event.get("type") == "result":
                    break
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
    _finish("" if found else "Claude Code sent no usage limit: API key, or not signed in.")
    return found


def _finish(error: str) -> None:
    with _lock:
        _state["probing"] = False
        _state["error"] = error


def start_probe(force: bool = False, env: dict[str, str] | None = None) -> bool:
    """Runs a probe in the background unless one is running or ran less than PROBE_GAP ago."""
    now = time.monotonic()
    with _lock:
        if _state["probing"] or (now - _state["last_probe"] < PROBE_GAP and _state["last_probe"]):
            return False
        if not force and _state["latest"] and time.time() - _state["latest"]["observed_at"] <= PROBE_AGE:
            return False
        _state["probing"] = True
        _state["last_probe"] = now
    threading.Thread(target=probe, args=(env,), daemon=True, name="ai-usage-probe").start()
    return True
