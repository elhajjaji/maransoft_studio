"""Claude Code on the workstation: sign-in state, sign-in driven from the Studio, installation, server refusal."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_studio import Client, server, studio  # noqa: F401

claude_account = server.claude_account
developer = server.developer
REAL_AUTH_STATUS = claude_account.auth_status  # taken before the conftest safeguard

# Stands in for `claude auth login`: prints the sign-in address, then waits for the code on its standard input.
FAKE_LOGIN = """
import sys
print("Opening browser to sign in...", flush=True)
print("If the browser didn't open, visit: https://claude.com/cai/oauth/authorize?code=true&state=abc", flush=True)
code = sys.stdin.readline().strip()
print("Login successful." if code == "good#code" else "Invalid code", flush=True)
sys.exit(0 if code == "good#code" else 1)
"""


def _status(data: dict[str, Any], rc: int = 0) -> Any:
    return lambda args, timeout: subprocess.CompletedProcess(["claude", *args], rc, json.dumps(data), "")


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`claude` is the Python interpreter running a script named "auth" in the current folder."""
    (tmp_path / "auth").write_text(FAKE_LOGIN, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(claude_account, "exe", lambda: sys.executable)
    return tmp_path


def test_auth_status_reads_claude_code_and_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_account, "auth_status", REAL_AUTH_STATUS)
    calls: list[list[str]] = []

    def run(args: list[str], timeout: float) -> Any:
        calls.append(args)
        return _status({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "email": "a@b.c"})(args, timeout)

    monkeypatch.setattr(claude_account, "_run", run)
    claude_account.forget()
    first = claude_account.auth_status()
    assert first == {"logged_in": True, "method": "claude.ai", "plan": "max", "email": "a@b.c"}
    assert claude_account.auth_status() == first and len(calls) == 1  # cached
    claude_account.forget()
    claude_account.auth_status()
    assert calls == [["auth", "status", "--json"]] * 2
    monkeypatch.setattr(claude_account, "_run", lambda args, timeout: subprocess.CompletedProcess(args, 1, "Unknown command", ""))
    assert claude_account.auth_status(fresh=True) is None  # older Claude Code: state unknown


def test_workstation_status_follows_the_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_account, "exe", lambda: "/usr/bin/claude")
    monkeypatch.setattr(claude_account, "auth_status", lambda fresh=False: {"logged_in": False, "method": "none", "plan": "", "email": ""})
    out = developer.status(server=False, env={})
    assert out["ready"] is False and "not signed in" in out["why"] and out["claude"]["signed_in"] is False
    monkeypatch.setattr(claude_account, "auth_status", lambda fresh=False: {"logged_in": True, "method": "claude.ai", "plan": "pro", "email": ""})
    out = developer.status(server=False, env={})
    assert out["ready"] is True and out["claude"] == {"installed": True, "signed_in": True, "method": "claude.ai", "plan": "pro"}
    assert developer.status(server=False, env={"ANTHROPIC_API_KEY": "sk"})["claude"]["method"] == "api-key"
    assert developer.status(server=True, env={"ANTHROPIC_API_KEY": "sk"})["claude"]["method"] == "api-key"
    # server: the Studio's Claude Code signed in in the browser is enough, without an API key
    assert developer.status(server=True, env={})["ready"] is True
    monkeypatch.setattr(claude_account, "auth_status", lambda fresh=False: {"logged_in": False, "method": "none", "plan": "", "email": ""})
    expired = developer.status(server=True, env={})
    assert expired["ready"] is False and "administrator signs in again" in expired["why"] and expired["claude"]["signed_in"] is False
    monkeypatch.setattr(claude_account, "exe", lambda: None)
    assert "Workstation card" in developer.status(server=False, env={})["why"]


def test_installer_location_is_found_without_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_account.shutil, "which", lambda _name: None)
    monkeypatch.setattr(claude_account, "FALLBACK_DIRS", (tmp_path,))
    assert claude_account.exe() is None
    (tmp_path / "claude.exe").write_bytes(b"")
    assert claude_account.exe() == str(tmp_path / "claude.exe")


def test_sign_in_gives_the_address_and_passes_the_code(fake_claude: Path) -> None:
    login = claude_account.Login()
    snap = login.start("claudeai")
    assert snap["running"] is True and snap["method"] == "claudeai"
    assert snap["url"].startswith("https://claude.com/cai/oauth/authorize?")
    assert all("https://" not in line for line in snap["output"])  # the address is given once, not in the log
    with pytest.raises(claude_account.AccountError):
        login.send_code("two words")  # never sent to Claude Code
    done = login.send_code("good#code")
    assert done["running"] is False and done["exit"] == 0 and done["output"][-1] == "Login successful."


def test_wrong_code_and_cancel(fake_claude: Path) -> None:
    login = claude_account.Login()
    login.start("console")
    assert login.send_code("bad#code")["exit"] == 1
    with pytest.raises(claude_account.AccountError, match="No sign-in in progress"):
        login.send_code("good#code")
    login.start("claudeai")
    login.cancel()
    for _ in range(50):
        if not login.running():
            break
        time.sleep(0.1)
    assert login.running() is False
    with pytest.raises(claude_account.AccountError, match="Unknown sign-in method"):
        login.start("password")


def test_claude_routes_on_the_workstation(studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _ = studio
    monkeypatch.setattr(claude_account, "exe", lambda: None)
    status, data, _ = client.request("GET", "/api/claude")
    assert status == 200 and data["installed"] is False and data["install"]["command"]
    status, data, _ = client.request("POST", "/api/claude/login", {"method": "claudeai"})
    assert status == 409 and data["detail"] == "Claude Code is not installed."
    status, data, _ = client.request("GET", "/api/claude", token=None)
    assert status == 403  # the Studio token is required, as for every route


def test_claude_routes_on_the_server_are_for_administrators(
    studio: tuple[Client, Path, server.Studio], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, st = studio
    monkeypatch.setattr(st, "platform", object())  # server mode, without an administrator session
    assert client.request("GET", "/api/claude")[0] == 403
    status, data, _ = client.request("POST", "/api/claude/login", {"method": "claudeai"})
    assert status == 403 and "administrators" in data["detail"]
    # an administrator signs the Studio's Claude Code in; installing is not offered (it is in the image)
    monkeypatch.setattr(server.Handler, "_claude_allowed", lambda self: True)
    monkeypatch.setattr(claude_account, "exe", lambda: "/usr/local/bin/claude")
    status, data, _ = client.request("POST", "/api/claude/install", {})
    assert status == 409 and data["detail"] == "Claude Code is part of the Studio image."
