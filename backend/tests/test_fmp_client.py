import logging

import httpx
import pytest
from pydantic.alias_generators import to_camel

from app.analysis.metrics import free_cash_flow
from app.config import MissingApiKeyError, Settings
from app.data.errors import RateLimitError, TickerNotFoundError, UpstreamError
from app.data.fmp_client import (
    BALANCE_ENDPOINT,
    CASH_FLOW_ENDPOINT,
    INCOME_ENDPOINT,
    PROFILE_ENDPOINT,
    SEARCH_ENDPOINT,
    FMPClient,
    normalize_ticker,
)
from app.schemas.financials import (
    BalanceSheet,
    CashFlowStatement,
    CompanyProfile,
    IncomeStatement,
    SymbolSearchResult,
)
from tests.conftest import TEST_API_KEY, load_fmp_fixture, mock_fmp

PROFILE = load_fmp_fixture("profile")


@pytest.mark.anyio
async def test_fmp_client_parses_fixture(make_fmp_client, synthetic_fmp_routes):
    async with make_fmp_client() as client:
        financials = await client.get_company_financials("tstc", years=5)

    assert financials.profile.symbol == "TSTC"
    assert financials.profile.market_cap == 5_000_000_000
    assert [s.fiscal_year for s in financials.income_statements] == ["2024", "2023", "2022"]
    assert financials.income_statements[0].revenue == 1_200_000_000
    assert financials.balance_sheets[0].total_debt == 400_000_000
    assert financials.cash_flows[0].capital_expenditure == -90_000_000

    params = synthetic_fmp_routes[INCOME_ENDPOINT].calls.last.request.url.params
    assert params["symbol"] == "TSTC"
    assert params["period"] == "annual"
    assert params["limit"] == "5"
    assert params["apikey"] == TEST_API_KEY


@pytest.mark.anyio
async def test_fmp_client_unknown_ticker(make_fmp_client, fmp_mock):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, [])
    income = mock_fmp(fmp_mock, INCOME_ENDPOINT, [])
    async with make_fmp_client() as client:
        with pytest.raises(TickerNotFoundError, match="ZZZZ"):
            await client.get_company_financials("ZZZZ")
    assert income.call_count == 0  # fails fast after the profile call


@pytest.mark.anyio
async def test_fmp_client_retries_on_429(make_fmp_client, fmp_mock, sleep_calls):
    route = fmp_mock.get(host="financialmodelingprep.com", path="/stable/profile").mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json=PROFILE)]
    )
    async with make_fmp_client() as client:
        profile = await client.get_profile("TSTC")
    assert profile.symbol == "TSTC"
    assert route.call_count == 2
    assert sleep_calls == [0.5]


@pytest.mark.anyio
async def test_fmp_client_rate_limit_after_retries(make_fmp_client, fmp_mock, sleep_calls):
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, status=429)
    async with make_fmp_client(max_retries=2) as client:
        with pytest.raises(RateLimitError):
            await client.get_profile("TSTC")
    assert route.call_count == 3
    assert sleep_calls == [0.5, 1.0]


@pytest.mark.anyio
async def test_fmp_client_server_error_becomes_upstream_error(make_fmp_client, fmp_mock):
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, status=503)
    async with make_fmp_client(max_retries=1) as client:
        with pytest.raises(UpstreamError, match="HTTP 503"):
            await client.get_profile("TSTC")
    assert route.call_count == 2


@pytest.mark.anyio
async def test_fmp_client_retries_on_timeout(make_fmp_client, fmp_mock):
    route = fmp_mock.get(host="financialmodelingprep.com", path="/stable/profile").mock(
        side_effect=[httpx.ConnectTimeout("timed out"), httpx.Response(200, json=PROFILE)]
    )
    async with make_fmp_client() as client:
        assert (await client.get_profile("TSTC")).symbol == "TSTC"
    assert route.call_count == 2


@pytest.mark.anyio
async def test_fmp_client_auth_error_not_retried(make_fmp_client, fmp_mock):
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, {"Error Message": "Invalid API KEY"}, status=401)
    async with make_fmp_client() as client:
        with pytest.raises(UpstreamError) as exc_info:
            await client.get_profile("TSTC")
    assert route.call_count == 1
    assert "FMP_API_KEY" in str(exc_info.value)
    assert TEST_API_KEY not in str(exc_info.value)


@pytest.mark.anyio
async def test_fmp_client_error_payload_is_redacted(make_fmp_client, fmp_mock):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, {"Error Message": f"Invalid key {TEST_API_KEY}"})
    async with make_fmp_client() as client:
        with pytest.raises(UpstreamError) as exc_info:
            await client.get_profile("TSTC")
    assert "Invalid key ***" in str(exc_info.value)
    assert TEST_API_KEY not in str(exc_info.value)


@pytest.mark.anyio
async def test_fmp_client_unexpected_shape(make_fmp_client, fmp_mock):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, {"unexpected": True})
    async with make_fmp_client() as client:
        with pytest.raises(UpstreamError, match="Unexpected FMP response shape"):
            await client.get_profile("TSTC")


@pytest.mark.anyio
async def test_fmp_client_uses_cache(make_fmp_client, fmp_mock, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="app.data.fmp_client")
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, PROFILE)
    async with make_fmp_client(cache_dir=tmp_path) as client:
        await client.get_profile("TSTC")
        await client.get_profile("tstc")
    assert route.call_count == 1
    assert "FMP cache hit" in caplog.text


@pytest.mark.anyio
async def test_cache_key_excludes_api_key(make_fmp_client, fmp_mock, tmp_path):
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, PROFILE)
    async with make_fmp_client(cache_dir=tmp_path, api_key="key-one") as client:
        await client.get_profile("TSTC")
    async with make_fmp_client(cache_dir=tmp_path, api_key="key-two") as client:
        await client.get_profile("TSTC")
    assert route.call_count == 1
    assert all("key-one" not in p.read_text() for p in tmp_path.iterdir())


@pytest.mark.anyio
async def test_empty_results_not_cached(make_fmp_client, fmp_mock, tmp_path):
    route = mock_fmp(fmp_mock, PROFILE_ENDPOINT, [])
    async with make_fmp_client(cache_dir=tmp_path) as client:
        for _ in range(2):
            with pytest.raises(TickerNotFoundError):
                await client.get_profile("ZZZZ")
    assert route.call_count == 2


@pytest.mark.anyio
async def test_search_symbols(make_fmp_client, synthetic_fmp_routes):
    async with make_fmp_client() as client:
        results = await client.search_symbols(" synthetic ", limit=3)
    assert results[0].symbol == "TSTC"
    params = synthetic_fmp_routes[SEARCH_ENDPOINT].calls.last.request.url.params
    assert params["query"] == "synthetic"
    assert params["limit"] == "3"


def test_invalid_ticker_rejected():
    assert normalize_ticker(" brk.b ") == "BRK.B"
    with pytest.raises(ValueError):
        normalize_ticker("BAD TICKER")


def test_from_settings_requires_key(make_settings):
    with pytest.raises(MissingApiKeyError, match="FMP_API_KEY"):
        FMPClient.from_settings(make_settings())


# Live checks against the real FMP API (run with `pytest -m live`; needs FMP_API_KEY).

LIVE_ENDPOINTS = [
    (PROFILE_ENDPOINT, CompanyProfile, {"symbol": "AAPL"}),
    (SEARCH_ENDPOINT, SymbolSearchResult, {"query": "AAPL", "limit": 5}),
    (INCOME_ENDPOINT, IncomeStatement, {"symbol": "AAPL", "period": "annual", "limit": 5}),
    (BALANCE_ENDPOINT, BalanceSheet, {"symbol": "AAPL", "period": "annual", "limit": 5}),
    (CASH_FLOW_ENDPOINT, CashFlowStatement, {"symbol": "AAPL", "period": "annual", "limit": 5}),
]


def _live_client() -> FMPClient:
    settings = Settings()
    if not settings.fmp_api_key or not settings.fmp_api_key.get_secret_value().strip():
        pytest.skip("FMP_API_KEY not set")
    return FMPClient(settings.require_key("fmp_api_key"), base_url=settings.fmp_base_url)


@pytest.mark.live
@pytest.mark.anyio
async def test_live_fmp_fields_match_models():
    """Every modeled field must exist in the real response (guards against invented fields)."""
    async with _live_client() as client:
        for endpoint, model, params in LIVE_ENDPOINTS:
            rows = await client.fetch_raw(endpoint, params)
            assert rows, f"{endpoint}: empty response"
            keys = set(rows[0])
            missing = []
            for name in model.model_fields:
                if name == "fiscal_year":
                    if not keys & {"fiscalYear", "calendarYear"}:
                        missing.append("fiscalYear/calendarYear")
                elif to_camel(name) not in keys:
                    missing.append(to_camel(name))
            assert not missing, f"{endpoint}: fields not in live response: {missing}"


@pytest.mark.live
@pytest.mark.anyio
async def test_live_free_cash_flow_matches_fmp():
    """Confirms the capex sign convention: our FCF must equal FMP's reported freeCashFlow."""
    async with _live_client() as client:
        statements = await client.get_cash_flows("AAPL", years=5)
    assert statements
    for statement in statements:
        if statement.free_cash_flow is None:
            continue
        computed = free_cash_flow(statement.fiscal_year or "?", statement).value
        assert computed == pytest.approx(statement.free_cash_flow, abs=1.0)
