from fastapi.testclient import TestClient


def test_home_page_is_served_with_theme_picker(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'id="theme"' in response.text


def test_static_assets_are_served(client: TestClient) -> None:
    for path in ("/css/tokens.css", "/css/app.css", "/js/app.js", "/js/theme.js", "/img/logo.svg"):
        assert client.get(path).status_code == 200, path


def test_api_routes_take_precedence_over_static_files(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
