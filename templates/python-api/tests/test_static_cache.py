"""The web interface is revalidated by the browser: an update shows without a forced reload."""

from fastapi.testclient import TestClient


def test_static_files_are_revalidated(client: TestClient) -> None:
    for path in ("/", "/index.html"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers.get("etag")
