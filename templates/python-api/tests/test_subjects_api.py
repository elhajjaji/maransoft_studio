import pytest
from fastapi.testclient import TestClient

NEW = {"title": "New dashboard", "category": "requests", "tags": ["Steering"]}
LIFECYCLE = ["draft", "proposed", "in-review", "approved", "archived"]


def test_meta_lists_categories_and_lifecycle(client: TestClient) -> None:
    body = client.get("/api/meta").json()

    assert body["categories"][0]["slug"] == "projects"
    assert [s["slug"] for s in body["statuses"]] == LIFECYCLE


def test_list_returns_demo_subjects_most_recent_first(client: TestClient) -> None:
    subjects = client.get("/api/subjects").json()

    dates = [s["updated_at"] for s in subjects]
    assert len(subjects) == 6
    assert dates == sorted(dates, reverse=True)


def test_search_ignores_accents_and_case(client: TestClient) -> None:
    found = client.get("/api/subjects", params={"q": "ZURICH"}).json()

    assert [s["title"] for s in found] == ["Data flows catalogue (Zürich site)"]


def test_filter_by_category(client: TestClient) -> None:
    found = client.get("/api/subjects", params={"category": "workshops"}).json()

    assert found
    assert {s["category"] for s in found} == {"workshops"}


def test_create_subject_applies_defaults_and_is_journaled(client: TestClient) -> None:
    response = client.post("/api/subjects", json=NEW)

    assert response.status_code == 201
    created = response.json()
    assert (created["status"], created["version"]) == ("draft", "v0.1")
    last = client.get("/api/journal", params={"limit": 1}).json()[0]
    assert (last["subject_id"], last["message"]) == (created["id"], "Topic created")


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({**NEW, "category": "unknown"}, "category"),
        ({**NEW, "title": "ab"}, "title"),
        ({**NEW, "version": "1.0"}, "version"),
        ({**NEW, "tags": [f"t{i}" for i in range(9)]}, "tags"),
        ({**NEW, "owner": "x"}, "owner"),
    ],
)
def test_create_rejects_invalid_payload(
    client: TestClient, payload: dict[str, object], field: str
) -> None:
    response = client.post("/api/subjects", json=payload)

    assert response.status_code == 422
    assert field in {str(err["loc"][-1]) for err in response.json()["detail"]}


def test_status_change_is_journaled(client: TestClient) -> None:
    subject = client.post("/api/subjects", json=NEW).json()

    response = client.patch(f"/api/subjects/{subject['id']}", json={"status": "proposed"})

    assert response.json()["status"] == "proposed"
    last = client.get("/api/journal", params={"limit": 1}).json()[0]
    assert last["message"] == "Status Draft → Proposed"


def test_noop_update_keeps_subject_unchanged(client: TestClient) -> None:
    subject = client.post("/api/subjects", json=NEW).json()

    again = client.patch(f"/api/subjects/{subject['id']}", json={"title": NEW["title"]}).json()

    assert again["updated_at"] == subject["updated_at"]


def test_unknown_subject_returns_404(client: TestClient) -> None:
    assert client.get("/api/subjects/absent").status_code == 404
    assert client.patch("/api/subjects/absent", json={"status": "approved"}).status_code == 404
    assert client.delete("/api/subjects/absent").status_code == 404


def test_delete_subject(client: TestClient) -> None:
    subject = client.post("/api/subjects", json=NEW).json()

    assert client.delete(f"/api/subjects/{subject['id']}").status_code == 204
    assert client.get(f"/api/subjects/{subject['id']}").status_code == 404


def test_stats_count_subjects(client: TestClient) -> None:
    stats = client.get("/api/stats").json()

    assert stats["total"] == 6
    assert sum(stats["by_category"].values()) == 6
    assert stats["last_update"] is not None
