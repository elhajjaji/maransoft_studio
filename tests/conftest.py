"""Garde-fou commun : aucun test ne lance le vrai Claude Code (coût, durée, réseau)."""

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
        raise AssertionError("Le vrai Claude Code ne doit pas être lancé dans les tests : remplacez developer.run.")

    monkeypatch.setattr(developer, "run", refuse)
    monkeypatch.setattr(developer, "assist", refuse)


@pytest.fixture(autouse=True)
def no_git_trigram(monkeypatch: pytest.MonkeyPatch) -> None:
    """Le trigramme ne vient pas de la configuration Git du poste : noms techniques prévisibles."""
    import server

    monkeypatch.setattr(server, "_git_user_name", lambda: "")
