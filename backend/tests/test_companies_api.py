import logging

import pytest
from fastapi.testclient import TestClient

from app.api.companies import get_fmp_client
from app.data.fmp_client import INCOME_ENDPOINT, PROFILE_ENDPOINT
from app.main import create_app
from tests.conftest import mock_fmp


@pytest.fixture
def api(make_settings, make_fmp_client, tmp_path):
    """App with an FMP client that uses a test key and a temporary cache directory."""
    app = create_app(make_settings())

    async def _client():
        client = make_fmp_client(cache_dir=tmp_path / "cache")
        try:
            yield client
        finally:
            await client.aclose()

    app.dependency_overrides[get_fmp_client] = _client
    with TestClient(app) as client:
        yield client


def test_financials_endpoint_returns_metrics(api, synthetic_fmp_routes):
    response = api.get("/api/companies/tstc/financials")
    assert response.status_code == 200
    body = response.json()

    assert body["ticker"] == "TSTC"
    assert len(body["financials"]["income_statements"]) == 3
    assert body["financials"]["income_statements"][0]["gross_profit"] == 480_000_000
    gross_margin = next(
        m for m in body["metrics"] if m["name"] == "gross_margin" and m["fiscal_year"] == "2024"
    )
    assert gross_margin["value"] == pytest.approx(0.40)
    evidence_ids = {e["id"] for e in body["evidence"]}
    assert {"fmp:income:2024:revenue", "metric:gross_margin:2024"} <= evidence_ids


def test_financials_second_request_served_from_cache(api, synthetic_fmp_routes, caplog):
    caplog.set_level(logging.INFO, logger="app.data.fmp_client")
    assert api.get("/api/companies/TSTC/financials").status_code == 200
    assert api.get("/api/companies/TSTC/financials").status_code == 200
    assert synthetic_fmp_routes[PROFILE_ENDPOINT].call_count == 1
    assert synthetic_fmp_routes[INCOME_ENDPOINT].call_count == 1
    assert "FMP cache hit" in caplog.text


def test_financials_unknown_ticker_404(api, fmp_mock):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, [])
    response = api.get("/api/companies/ZZZZ/financials")
    assert response.status_code == 404
    assert response.json() == {"detail": "No company found for ticker 'ZZZZ' (FMP)."}


def test_financials_rate_limited_429(api, fmp_mock):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, status=429)
    response = api.get("/api/companies/TSTC/financials")
    assert response.status_code == 429
    assert "rate limit" in response.json()["detail"]


def test_financials_invalid_ticker_422(api):
    assert api.get("/api/companies/TOOLONGTICKER1/financials").status_code == 422


def test_financials_missing_api_key_503(make_settings):
    client = TestClient(create_app(make_settings()))
    response = client.get("/api/companies/AAPL/financials")
    assert response.status_code == 503
    assert "FMP_API_KEY" in response.json()["detail"]


def test_search_endpoint(api, synthetic_fmp_routes):
    response = api.get("/api/companies/search", params={"q": "synthetic", "limit": 5})
    assert response.status_code == 200
    assert response.json()[0]["symbol"] == "TSTC"


def test_search_requires_query(api):
    assert api.get("/api/companies/search").status_code == 422
