"""deploy/maransoft.py: the Studio container's Claude Code is signed in in the browser during `up`."""

from __future__ import annotations

import importlib.util
import io
import subprocess
from pathlib import Path
from typing import Any

import pytest

SPEC = importlib.util.spec_from_file_location("maransoft_deploy", Path(__file__).resolve().parent.parent / "deploy" / "maransoft.py")
assert SPEC and SPEC.loader
maransoft = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(maransoft)

URL = "https://claude.com/cai/oauth/authorize?code=true&state=s"


class FakeLogin:
    """`docker compose exec -T studio claude auth login`: gives the address, then reads the code."""

    def __init__(self, args: list[str], **_kwargs: Any) -> None:
        self.args = args
        self.stdout = io.StringIO(f"Opening browser to sign in...\nIf the browser didn't open, visit: {URL}\n")
        self.stdin = io.StringIO()
        self.killed = False

    def poll(self) -> int | None:
        return None

    def wait(self, _timeout: float) -> int:
        return 0

    def kill(self) -> None:
        self.killed = True


@pytest.fixture
def login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    seen: dict[str, Any] = {"opened": [], "procs": []}

    def popen(args: list[str], **kwargs: Any) -> FakeLogin:
        proc = FakeLogin(args, **kwargs)
        seen["procs"].append(proc)
        return proc

    monkeypatch.setattr(maransoft.subprocess, "Popen", popen)
    monkeypatch.setattr(maransoft.webbrowser, "open", lambda url: seen["opened"].append(url))
    monkeypatch.setattr(maransoft, "ANTHROPIC_FILE", tmp_path / "anthropic-api-key")
    (tmp_path / "anthropic-api-key").write_text("", encoding="utf-8")
    return seen


def test_login_opens_the_browser_and_passes_the_code(login: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: " code#123 ")
    monkeypatch.setattr(maransoft, "claude_status", lambda: {"loggedIn": True, "authMethod": "claude.ai"})
    assert maransoft.claude_login() is True
    proc = login["procs"][0]
    assert proc.args[-3:] == ["auth", "login", "--claudeai"]
    assert proc.args[proc.args.index("exec") + 1 : proc.args.index("exec") + 3] == ["-T", "studio"]
    assert login["opened"] == [URL]  # the Anthropic page opens in the administrator's browser
    assert proc.stdin.getvalue() == "code#123\n"


def test_login_can_be_postponed(login: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    assert maransoft.claude_login(console=True) is False
    proc = login["procs"][0]
    assert proc.args[-1] == "--console" and proc.killed and proc.stdin.getvalue() == ""


def test_up_asks_for_the_sign_in_only_when_needed(login: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(maransoft, "claude_login", lambda console=False: calls.append(console) or True)
    monkeypatch.setattr(maransoft.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(maransoft, "claude_status", lambda: {"loggedIn": True, "authMethod": "claude.ai"})
    maransoft.ensure_claude()
    assert calls == []  # already signed in (sign-in kept in the studio-data volume)
    monkeypatch.setattr(maransoft, "claude_status", lambda: {"loggedIn": False, "authMethod": "none"})
    maransoft.ensure_claude()
    assert calls == [False]  # not signed in: the browser sign-in is asked
    maransoft.ANTHROPIC_FILE.write_text("sk-test", encoding="utf-8")
    maransoft.ensure_claude()
    assert calls == [False]  # API key provided: nothing asked
    maransoft.ANTHROPIC_FILE.write_text("", encoding="utf-8")
    monkeypatch.setattr(maransoft.sys.stdin, "isatty", lambda: False, raising=False)
    maransoft.ensure_claude()
    assert calls == [False]  # no terminal (CI): the command to run later is shown instead


def test_claude_status_reads_the_container(monkeypatch: pytest.MonkeyPatch) -> None:
    def compose(*args: str, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess[str]:
        assert args == ("exec", "-T", "studio", "claude", "auth", "status", "--json")
        return subprocess.CompletedProcess(list(args), 1, '{"loggedIn": false, "authMethod": "none"}', "")

    monkeypatch.setattr(maransoft, "compose", compose)
    assert maransoft.claude_status() == {"loggedIn": False, "authMethod": "none"}
    monkeypatch.setattr(maransoft, "compose", lambda *a, **k: subprocess.CompletedProcess(list(a), 1, "no such service", ""))
    assert maransoft.claude_status() is None
