"""Async client for Finnhub company news (`/api/v1/company-news`).

Verified live (2026-12-28):
- Endpoint: `GET https://finnhub.io/api/v1/company-news?symbol=AAPL&from=YYYY-MM-DD&to=YYYY-MM-DD`
- Auth header: `X-Finnhub-Token: <api_key>` (keeps the key out of query strings and logs)
- Unknown or no-news tickers return HTTP 200 with an empty JSON array `[]`
- Rate limits return HTTP 429
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from types import TracebackType
from typing import Any

import httpx

from app.config import Settings
from app.data.cache import JsonFileCache
from app.data.errors import RateLimitError, UpstreamError
from app.data.fmp_client import normalize_ticker
from app.schemas.news import NewsItem, normalize_and_dedupe_news

logger = logging.getLogger(__name__)

SOURCE = "Finnhub"
DEFAULT_BASE_URL = "https://finnhub.io/api/v1"
COMPANY_NEWS_ENDPOINT = "company-news"

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
AUTH_STATUS = frozenset({401, 403})


class FinnhubClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        cache: JsonFileCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._cache = cache
        self._sleep = sleep
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    @classmethod
    def from_settings(cls, settings: Settings) -> FinnhubClient:
        """Build a client from settings; raises MissingApiKeyError if FINNHUB_API_KEY is unset."""
        api_key = settings.require_key("finnhub_api_key")
        cache = (
            JsonFileCache(settings.cache_dir / "finnhub", settings.cache_ttl_seconds)
            if settings.cache_ttl_seconds > 0
            else None
        )
        return cls(
            api_key,
            base_url=settings.finnhub_base_url,
            timeout_seconds=settings.finnhub_timeout_seconds,
            max_retries=settings.finnhub_max_retries,
            cache=cache,
        )

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> FinnhubClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def get_company_news(
        self,
        ticker: str,
        *,
        days: int = 30,
        limit: int = 20,
        as_of: date | None = None,
    ) -> list[NewsItem]:
        """Fetch recent company news over trailing `days`, deduplicated and capped at `limit`."""
        symbol = normalize_ticker(ticker)
        to_date = as_of or date.today()
        from_date = to_date - timedelta(days=days)
        params = {
            "symbol": symbol,
            "from": from_date.isoformat(),
            "to": to_date.isoformat(),
        }
        rows = await self.fetch_raw(COMPANY_NEWS_ENDPOINT, params)
        return normalize_and_dedupe_news(rows, limit=limit)

    async def fetch_raw(self, endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Return raw Finnhub JSON rows for an endpoint, using the disk cache when possible."""
        cache_key = JsonFileCache.make_key(SOURCE, endpoint, params)
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if cached is not None:
                logger.info("Finnhub cache hit: %s %s", endpoint, params)
                return cached

        rows = await self._request(endpoint, params)
        if self._cache is not None and rows:
            try:
                self._cache.set(cache_key, rows)
            except OSError as exc:
                logger.warning("Could not write Finnhub cache for %s: %s", endpoint, exc)
        return rows

    async def _request(self, endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        url = f"{self._base_url}/{endpoint}"
        headers = {"X-Finnhub-Token": self._api_key}
        attempt = 0
        while True:
            try:
                response = await self._http.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                if attempt < self._max_retries:
                    await self._wait_before_retry(endpoint, type(exc).__name__, attempt)
                    attempt += 1
                    continue
                message = f"Finnhub request to '{endpoint}' failed: {type(exc).__name__}."
                raise UpstreamError(SOURCE, message) from None

            status = response.status_code
            if status in RETRYABLE_STATUS and attempt < self._max_retries:
                await self._wait_before_retry(endpoint, f"HTTP {status}", attempt)
                attempt += 1
                continue
            if status == 429:
                raise RateLimitError(
                    SOURCE, "Finnhub rate limit reached (HTTP 429). Try again later."
                )
            if status in AUTH_STATUS:
                raise UpstreamError(
                    SOURCE,
                    f"Finnhub rejected the request to '{endpoint}' (HTTP {status}). "
                    "Check FINNHUB_API_KEY.",
                )
            if status >= 400:
                raise UpstreamError(SOURCE, f"Finnhub returned HTTP {status} for '{endpoint}'.")
            return self._decode(response, endpoint)

    async def _wait_before_retry(self, endpoint: str, cause: str, attempt: int) -> None:
        delay = self._backoff_seconds * (2**attempt)
        logger.warning(
            "Finnhub %s: %s; retrying in %.1fs (retry %d of %d)",
            endpoint,
            cause,
            delay,
            attempt + 1,
            self._max_retries,
        )
        await self._sleep(delay)

    def _decode(self, response: httpx.Response, endpoint: str) -> list[dict[str, Any]]:
        try:
            payload = response.json()
        except ValueError:
            raise UpstreamError(
                SOURCE, f"Finnhub returned non-JSON data for '{endpoint}'."
            ) from None

        if isinstance(payload, list) and all(isinstance(row, dict) for row in payload):
            return payload
        if isinstance(payload, dict) and payload.get("error"):
            detail = self._redact(payload["error"])
            raise UpstreamError(SOURCE, f"Finnhub error for '{endpoint}': {detail}")
        raise UpstreamError(SOURCE, f"Unexpected Finnhub response shape for '{endpoint}'.")

    def _redact(self, text: object) -> str:
        return str(text).replace(self._api_key, "***") if self._api_key else str(text)
