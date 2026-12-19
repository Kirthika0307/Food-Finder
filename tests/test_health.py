from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app


def test_health_without_catalog_or_api_key() -> None:
    client = TestClient(create_app(load_settings({})))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
