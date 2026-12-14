"""Repositories and images page (server mode, administrators): Forgejo inventory, link to the applications,
deletion of an image version."""

from __future__ import annotations

from typing import Any

import pytest
from test_forge import CHEF, MARIE, Web, forge, login_as, server
from test_forge import platform_studio as platform_studio  # fixture  # noqa: PLC0414

REPO = {
    "name": "suivi",
    "full_name": "di/suivi",
    "owner": {"login": "di"},
    "description": "Suivi des demandes",
    "html_url": "https://git.example.com/di/suivi",
    "clone_url": "https://git.example.com/di/suivi.git",
    "default_branch": "main",
    "private": True,
    "empty": False,
    "size": 120,
    "updated_at": "2026-12-14T13:15:09Z",
    "created_at": "2026-12-10T10:00:00Z",
}
EMPTY = {**REPO, "name": "vide", "full_name": "di/vide", "html_url": "https://git.example.com/di/vide", "empty": True}


def package(pid: int, version: str, created: str) -> dict[str, Any]:
    return {"id": pid, "name": "app-suivi", "version": version, "type": "container", "created_at": created, "html_url": f"https://git.example.com/di/-/packages/container/app-suivi/{version}"}


ANSWERS: dict[str, Any] = {
    "/repos/search?sort=updated&order=desc&limit=50&page=1": {"ok": True, "data": [REPO, EMPTY]},
    "/repos/di/suivi/branches?limit=50&page=1": [{"name": "main", "commit": {"id": "0a8d822037e1", "message": "Version 2\n\ndetail", "timestamp": "2026-12-14T13:15:07Z"}}],
    "/repos/di/suivi/tags?limit=50&page=1": [{"name": "v0.1.0", "commit": {"sha": "5dc2b2e8d950", "created": "2026-12-10T10:00:00Z"}}],
    "/repos/di/suivi/commits?limit=15&stat=false&verification=false&files=false": [
        {"sha": "0a8d822037e1", "html_url": "https://git.example.com/di/suivi/commit/0a8d822037e1", "commit": {"message": "Version 2\n\ndetail", "author": {"name": "Chef DI", "date": "2026-12-14T13:15:07Z"}}}
    ],
    "/packages/di?type=container&limit=50&page=1": [
        package(9, "latest", "2026-12-14T13:10:04Z"),
        package(8, "0.1.10", "2026-12-14T13:10:04Z"),
        package(7, "sha256:6b9f", "2026-12-14T13:10:04Z"),
        package(5, "0.1.9", "2026-12-12T09:00:00Z"),
        package(4, "0.1.0", "2026-12-10T10:00:00Z"),
    ],
}


@pytest.fixture
def fake_forgejo(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> tuple[Web, server.Studio, list[tuple[str, str]]]:
    web, st = request.getfixturevalue("platform_studio")
    assert st.platform is not None
    calls: list[tuple[str, str]] = []

    def fake_api(method: str, path: str, body: Any = None, timeout: float = 20) -> tuple[int, Any]:
        calls.append((method, path))
        if method == "DELETE":
            return 204, None
        return (200, ANSWERS[path]) if path in ANSWERS else (404, {"message": "not found"})

    monkeypatch.setattr(st.platform, "api", fake_api)
    local = {
        "registry.example.com/di/app-suivi:0.1.10": {"size": "237MB", "containers": [{"name": "app-suivi", "state": "running"}]},
        "registry.example.com/di/app-suivi:0.1.9": {"size": "236MB", "containers": []},
    }
    monkeypatch.setattr(st.platform, "local_images", lambda: local)
    st.registry.add(
        {
            "id": "a1b2c3d4e5f6", "name": "Suivi", "path": "/x", "created": "2026-12-10T10:00:00", "owner": "chef",
            "repo": "https://git.example.com/di/suivi", "image": "registry.example.com/di/app-suivi:0.1.10",
        }
    )  # fmt: skip
    return web, st, calls


def test_version_key_sorts_numerically() -> None:
    assert sorted(["0.1.9", "0.1.10", "0.2.0", "latest"], key=forge.version_key) == ["latest", "0.1.9", "0.1.10", "0.2.0"]


def test_inventory_is_for_administrators(fake_forgejo: tuple[Web, server.Studio, list[tuple[str, str]]]) -> None:
    web, st, _ = fake_forgejo
    cookie, csrf = login_as(st, MARIE)
    assert web.request("GET", "/api/admin/forge", cookie=cookie, csrf=csrf)[0] == 403
    status, _, _ = web.request("POST", "/api/admin/forge/delete-image", {"owner": "di", "name": "app-suivi", "version": "0.1.0"}, cookie=cookie, csrf=csrf)
    assert status == 403


def test_inventory_lists_repos_and_image_versions(fake_forgejo: tuple[Web, server.Studio, list[tuple[str, str]]]) -> None:
    web, st, calls = fake_forgejo
    cookie, csrf = login_as(st, CHEF)
    status, data, _ = web.request("GET", "/api/admin/forge", cookie=cookie, csrf=csrf)
    assert status == 200, data
    assert data["forgejo"] == "https://git.example.com"
    suivi, vide = data["repos"]
    assert suivi["full_name"] == "di/suivi" and suivi["app"] == {"id": "a1b2c3d4e5f6", "name": "Suivi"}
    assert suivi["branches"][0]["message"] == "Version 2" and suivi["branches"][0]["url"].endswith("/src/branch/main")
    assert suivi["tags"][0]["name"] == "v0.1.0" and suivi["commits"][0]["author"] == "Chef DI"
    assert vide["empty"] and vide["branches"] == [] and vide["app"] is None
    assert not any("/repos/di/vide/" in path for _, path in calls)  # an empty repository is not queried
    (image,) = data["images"]
    assert image["ref"] == "registry.example.com/di/app-suivi" and image["app"]["name"] == "Suivi"
    assert image["manifests"] == 1  # the sha256 entries are not versions
    assert [v["version"] for v in image["versions"]] == ["0.1.10", "latest", "0.1.9", "0.1.0"]
    current = image["versions"][0]
    assert current["current"] and current["local_size"] == "237MB" and current["containers"][0]["name"] == "app-suivi"
    assert current["pull"] == "registry.example.com/di/app-suivi:0.1.10"
    old = image["versions"][-1]
    assert not old["current"] and old["local_size"] == "" and old["containers"] == []


def test_delete_image_version(fake_forgejo: tuple[Web, server.Studio, list[tuple[str, str]]]) -> None:
    web, st, calls = fake_forgejo
    cookie, csrf = login_as(st, CHEF)
    status, data, _ = web.request("POST", "/api/admin/forge/delete-image", {"owner": "di", "name": "app-suivi", "version": "0.1.0"}, cookie=cookie, csrf=csrf)
    assert status == 200, data
    assert ("DELETE", "/packages/di/container/app-suivi/0.1.0") in calls


@pytest.mark.parametrize("version", ["0.1.10", "../x", "sha256:6b9f"])
def test_delete_refuses_versions_in_use_or_invalid(fake_forgejo: tuple[Web, server.Studio, list[tuple[str, str]]], version: str) -> None:
    web, st, calls = fake_forgejo
    cookie, csrf = login_as(st, CHEF)
    status, data, _ = web.request("POST", "/api/admin/forge/delete-image", {"owner": "di", "name": "app-suivi", "version": version}, cookie=cookie, csrf=csrf)
    assert status == (409 if version == "0.1.10" else 422), data
    assert not any(method == "DELETE" for method, _ in calls)
