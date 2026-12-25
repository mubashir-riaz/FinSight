from fastapi.testclient import TestClient

from app.main import create_app


def test_health_returns_ok(make_settings):
    client = TestClient(create_app(make_settings(FMP_API_KEY="x")))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_works_without_api_keys(make_settings):
    settings = make_settings()
    assert settings.fmp_api_key is None
    client = TestClient(create_app(settings))
    assert client.get("/health").status_code == 200
