import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.config import Settings
from app.data.cache import JsonFileCache
from app.data.fmp_client import (
    BALANCE_ENDPOINT,
    CASH_FLOW_ENDPOINT,
    INCOME_ENDPOINT,
    PROFILE_ENDPOINT,
    SEARCH_ENDPOINT,
    FMPClient,
)
from app.schemas.financials import CompanyFinancials

API_KEY_ENV_VARS = ("FMP_API_KEY", "FINNHUB_API_KEY", "GEMINI_API_KEY")

# Synthetic FMP-shaped responses for the made-up ticker TSTC. Every number is invented and
# chosen to be easy to check by hand; none of it is real company data.
SYNTHETIC_FMP_DIR = Path(__file__).parent / "fixtures" / "fmp_synthetic"
FMP_HOST = "financialmodelingprep.com"
TEST_API_KEY = "test-key-123"


def load_fmp_fixture(name: str) -> list[dict[str, Any]]:
    return json.loads((SYNTHETIC_FMP_DIR / f"{name}.json").read_text(encoding="utf-8"))


def mock_fmp(
    router: respx.MockRouter, endpoint: str, payload: Any = None, status: int = 200
) -> respx.Route:
    return router.get(host=FMP_HOST, path=f"/stable/{endpoint}").mock(
        return_value=httpx.Response(status, json=payload)
    )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove API key env vars so tests never depend on a developer's real keys."""
    for var in (*API_KEY_ENV_VARS, "DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


@pytest.fixture
def make_settings(clean_env: pytest.MonkeyPatch):
    """Build Settings from env vars only, ignoring any local `.env` file."""

    def _make(**env: str) -> Settings:
        for key, value in env.items():
            clean_env.setenv(key, value)
        return Settings(_env_file=None)

    return _make


@pytest.fixture
def fmp_mock():
    """Intercepts all outgoing httpx calls; any unmocked request fails the test."""
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as router:
        yield router


@pytest.fixture
def synthetic_fmp_routes(fmp_mock: respx.MockRouter) -> dict[str, respx.Route]:
    return {
        PROFILE_ENDPOINT: mock_fmp(fmp_mock, PROFILE_ENDPOINT, load_fmp_fixture("profile")),
        SEARCH_ENDPOINT: mock_fmp(fmp_mock, SEARCH_ENDPOINT, load_fmp_fixture("search_symbol")),
        INCOME_ENDPOINT: mock_fmp(fmp_mock, INCOME_ENDPOINT, load_fmp_fixture("income_statement")),
        BALANCE_ENDPOINT: mock_fmp(
            fmp_mock, BALANCE_ENDPOINT, load_fmp_fixture("balance_sheet_statement")
        ),
        CASH_FLOW_ENDPOINT: mock_fmp(
            fmp_mock, CASH_FLOW_ENDPOINT, load_fmp_fixture("cash_flow_statement")
        ),
    }


@pytest.fixture
def synthetic_financials() -> CompanyFinancials:
    return CompanyFinancials.model_validate(
        {
            "profile": load_fmp_fixture("profile")[0],
            "income_statements": load_fmp_fixture("income_statement"),
            "balance_sheets": load_fmp_fixture("balance_sheet_statement"),
            "cash_flows": load_fmp_fixture("cash_flow_statement"),
        }
    )


@pytest.fixture
def sleep_calls() -> list[float]:
    return []


@pytest.fixture
def make_fmp_client(sleep_calls: list[float]):
    """Factory for an FMPClient with a test key and a no-op sleep that records delays."""

    async def _record_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    def _make(cache_dir: Path | None = None, api_key: str = TEST_API_KEY, **kwargs) -> FMPClient:
        cache = JsonFileCache(cache_dir, ttl_seconds=3600) if cache_dir is not None else None
        return FMPClient(api_key, cache=cache, sleep=_record_sleep, **kwargs)

    return _make
