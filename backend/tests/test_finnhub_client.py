import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.config import MissingApiKeyError, Settings
from app.data.cache import JsonFileCache
from app.data.errors import RateLimitError, UpstreamError
from app.data.finnhub_client import COMPANY_NEWS_ENDPOINT, FinnhubClient
from app.schemas.news import normalize_and_dedupe_news

FINNHUB_HOST = "finnhub.io"
TEST_FINNHUB_KEY = "finnhub-secret-123"
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "finnhub" / "company_news.json"


def load_news_fixture() -> list[dict[str, Any]]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def mock_finnhub(router: respx.MockRouter, payload: Any = None, status: int = 200) -> respx.Route:
    return router.get(host=FINNHUB_HOST, path=f"/api/v1/{COMPANY_NEWS_ENDPOINT}").mock(
        return_value=httpx.Response(status, json=payload)
    )


@pytest.fixture
def make_finnhub_client(sleep_calls):
    async def _record_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    def _make(
        cache_dir: Path | None = None, api_key: str = TEST_FINNHUB_KEY, **kwargs
    ) -> FinnhubClient:
        cache = JsonFileCache(cache_dir, ttl_seconds=3600) if cache_dir is not None else None
        return FinnhubClient(api_key, cache=cache, sleep=_record_sleep, **kwargs)

    return _make


@pytest.mark.anyio
async def test_finnhub_client_parses_fixture(make_finnhub_client, fmp_mock):
    route = mock_finnhub(fmp_mock, load_news_fixture())
    async with make_finnhub_client() as client:
        items = await client.get_company_news("tstc", days=30, limit=20, as_of=date(2024, 12, 20))

    # 5 raw rows -> 3 unique after deduping syndicated headline (900002) and duplicate URL (900005).
    assert [item.evidence_id for item in items] == ["news:900003", "news:900001", "news:900004"]
    assert items[0].source == "Tech Daily"
    assert items[0].url == "https://example.com/news/900003"
    assert items[0].published_at.tzinfo is not None

    request = route.calls.last.request
    assert request.url.params["symbol"] == "TSTC"
    assert request.url.params["from"] == "2024-11-20"
    assert request.url.params["to"] == "2024-12-20"
    assert "token" not in request.url.params
    assert request.headers["X-Finnhub-Token"] == TEST_FINNHUB_KEY


def test_news_dedup():
    raw = load_news_fixture()
    # Add an exact duplicate ID with older timestamp and a malformed item missing headline.
    raw.append({**raw[0], "datetime": 1733000000})
    raw.append({"id": 900099, "datetime": 1734307200, "headline": "   ", "source": "Bad"})

    items = normalize_and_dedupe_news(raw, limit=20)
    assert len(items) == 3
    assert [i.article_id for i in items] == [900003, 900001, 900004]

    capped = normalize_and_dedupe_news(raw, limit=2)
    assert len(capped) == 2
    assert [i.article_id for i in capped] == [900003, 900001]


def test_news_evidence_id_fallback_hash_when_id_missing():
    raw = [
        {
            "datetime": 1734220800,
            "headline": "Article Without Numeric ID",
            "source": "Wire",
            "summary": "Short summary.",
            "url": "https://example.com/no-id",
        }
    ]
    items = normalize_and_dedupe_news(raw)
    assert len(items) == 1
    assert items[0].article_id is None
    assert items[0].evidence_id.startswith("news:")
    assert len(items[0].evidence_id) == len("news:") + 12


@pytest.mark.anyio
async def test_no_news_returns_empty_list(make_finnhub_client, fmp_mock, tmp_path):
    route = mock_finnhub(fmp_mock, [])
    async with make_finnhub_client(cache_dir=tmp_path) as client:
        first = await client.get_company_news("ZZZZ", as_of=date(2024, 12, 20))
        second = await client.get_company_news("ZZZZ", as_of=date(2024, 12, 20))
    assert first == []
    assert second == []
    assert route.call_count == 2  # empty results are not cached


@pytest.mark.anyio
async def test_finnhub_client_uses_cache_and_hides_key(
    make_finnhub_client, fmp_mock, tmp_path, caplog
):
    caplog.set_level(logging.INFO, logger="app.data.finnhub_client")
    route = mock_finnhub(fmp_mock, load_news_fixture())
    async with make_finnhub_client(cache_dir=tmp_path) as client:
        await client.get_company_news("TSTC", as_of=date(2024, 12, 20))
        await client.get_company_news("tstc", as_of=date(2024, 12, 20))
    assert route.call_count == 1
    assert "Finnhub cache hit" in caplog.text
    assert all(TEST_FINNHUB_KEY not in p.read_text() for p in tmp_path.iterdir())


@pytest.mark.anyio
async def test_finnhub_client_retries_on_429(make_finnhub_client, fmp_mock, sleep_calls):
    route = fmp_mock.get(host=FINNHUB_HOST, path=f"/api/v1/{COMPANY_NEWS_ENDPOINT}").mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json=load_news_fixture())]
    )
    async with make_finnhub_client() as client:
        items = await client.get_company_news("TSTC", as_of=date(2024, 12, 20))
    assert len(items) == 3
    assert route.call_count == 2
    assert sleep_calls == [0.5]


@pytest.mark.anyio
async def test_finnhub_client_maps_errors(make_finnhub_client, fmp_mock):
    mock_finnhub(fmp_mock, status=429)
    async with make_finnhub_client(max_retries=0) as client:
        with pytest.raises(RateLimitError):
            await client.get_company_news("TSTC")

    mock_finnhub(fmp_mock, {"error": f"Invalid key {TEST_FINNHUB_KEY}"}, status=401)
    async with make_finnhub_client(max_retries=0) as client:
        with pytest.raises(UpstreamError) as exc_info:
            await client.get_company_news("TSTC")
    assert "FINNHUB_API_KEY" in str(exc_info.value)
    assert TEST_FINNHUB_KEY not in str(exc_info.value)

    mock_finnhub(fmp_mock, {"error": f"API limit for {TEST_FINNHUB_KEY}"}, status=200)
    async with make_finnhub_client(max_retries=0) as client:
        with pytest.raises(UpstreamError) as exc_info:
            await client.get_company_news("TSTC")
    assert TEST_FINNHUB_KEY not in str(exc_info.value)


def test_finnhub_client_from_settings_requires_key(make_settings):
    with pytest.raises(MissingApiKeyError, match="FINNHUB_API_KEY"):
        FinnhubClient.from_settings(make_settings())


@pytest.mark.live
@pytest.mark.anyio
async def test_live_finnhub_company_news_fields():
    """Verify live Finnhub X-Finnhub-Token auth, normalized AAPL news, and empty unknown ticker."""
    settings = Settings()
    if not settings.finnhub_api_key or not settings.finnhub_api_key.get_secret_value().strip():
        pytest.skip("FINNHUB_API_KEY not set")
    async with FinnhubClient.from_settings(settings) as client:
        aapl_news = await client.get_company_news("AAPL", days=30, limit=10)
        empty_news = await client.get_company_news("ZZZZZZ", days=30, limit=10)
    assert len(aapl_news) > 0
    assert len(aapl_news) <= 10
    assert aapl_news[0].evidence_id.startswith("news:")
    assert aapl_news[0].headline
    assert aapl_news[0].url
    assert empty_news == []
