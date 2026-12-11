from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from {{package_name}}.config import get_settings
from {{package_name}}.main import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP_DEMO_DATA", "true")
    get_settings.cache_clear()
    with TestClient(create_app()) as test_client:
        yield test_client
    get_settings.cache_clear()
