"""Common safeguard: no test starts the real Claude Code (cost, duration, network)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "studio"))

import developer  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> developer.Result:
        raise AssertionError("The real Claude Code must not be started in the tests: replace developer.run.")

    monkeypatch.setattr(developer, "run", refuse)
    monkeypatch.setattr(developer, "assist", refuse)


@pytest.fixture(autouse=True)
def no_git_trigram(monkeypatch: pytest.MonkeyPatch) -> None:
    """The trigram does not come from the workstation's Git configuration: predictable technical names."""
    import server

    monkeypatch.setattr(server, "_git_user_name", lambda: "")
