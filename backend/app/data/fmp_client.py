"""Async client for the Financial Modeling Prep (FMP) `/stable` API.

Checked against FMP documentation (2026-12-26):
- endpoints: `profile`, `search-symbol`, `income-statement`, `balance-sheet-statement`,
  `cash-flow-statement`
- the API key goes in the `apikey` query parameter
- statements take `symbol`, `period` (`annual` | `quarter` | ...) and `limit`
- an unknown symbol returns an empty JSON array
TODO verify with live responses: the error body format for auth, plan, and quota errors, and
whether `limit` is restricted on the free plan.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.data.cache import JsonFileCache
from app.data.errors import RateLimitError, TickerNotFoundError, UpstreamError
from app.schemas.financials import (
    TICKER_PATTERN,
    BalanceSheet,
    CashFlowStatement,
    CompanyFinancials,
    CompanyProfile,
    FinancialStatement,
    IncomeStatement,
    SymbolSearchResult,
)

logger = logging.getLogger(__name__)

SOURCE = "FMP"
DEFAULT_BASE_URL = "https://financialmodelingprep.com/stable"
PROFILE_ENDPOINT = "profile"
SEARCH_ENDPOINT = "search-symbol"
INCOME_ENDPOINT = "income-statement"
BALANCE_ENDPOINT = "balance-sheet-statement"
CASH_FLOW_ENDPOINT = "cash-flow-statement"

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
AUTH_OR_PLAN_STATUS = frozenset({401, 402, 403})

StatementT = TypeVar("StatementT", bound=FinancialStatement)
ModelT = TypeVar("ModelT", bound=BaseModel)

_TICKER_RE = re.compile(TICKER_PATTERN)


def normalize_ticker(ticker: str) -> str:
    symbol = ticker.strip().upper()
    if not _TICKER_RE.fullmatch(symbol):
        raise ValueError(f"Invalid ticker: {ticker!r}")
    return symbol


def sort_newest_first(statements: list[StatementT]) -> list[StatementT]:
    return sorted(statements, key=lambda s: (s.fiscal_year or "", s.date or ""), reverse=True)


class FMPClient:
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
    def from_settings(cls, settings: Settings) -> FMPClient:
        """Build a client from settings; raises MissingApiKeyError if FMP_API_KEY is unset."""
        api_key = settings.require_key("fmp_api_key")
        cache = (
            JsonFileCache(settings.cache_dir / "fmp", settings.cache_ttl_seconds)
            if settings.cache_ttl_seconds > 0
            else None
        )
        return cls(
            api_key,
            base_url=settings.fmp_base_url,
            timeout_seconds=settings.fmp_timeout_seconds,
            max_retries=settings.fmp_max_retries,
            cache=cache,
        )

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> FMPClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # Public API

    async def get_profile(self, ticker: str) -> CompanyProfile:
        symbol = normalize_ticker(ticker)
        rows = await self.fetch_raw(PROFILE_ENDPOINT, {"symbol": symbol})
        if not rows:
            raise TickerNotFoundError(SOURCE, symbol)
        return self._parse(CompanyProfile, rows, PROFILE_ENDPOINT)[0]

    async def search_symbols(self, query: str, limit: int = 10) -> list[SymbolSearchResult]:
        rows = await self.fetch_raw(SEARCH_ENDPOINT, {"query": query.strip(), "limit": limit})
        return self._parse(SymbolSearchResult, rows, SEARCH_ENDPOINT)

    async def get_income_statements(self, ticker: str, years: int) -> list[IncomeStatement]:
        return await self._annual_statements(INCOME_ENDPOINT, IncomeStatement, ticker, years)

    async def get_balance_sheets(self, ticker: str, years: int) -> list[BalanceSheet]:
        return await self._annual_statements(BALANCE_ENDPOINT, BalanceSheet, ticker, years)

    async def get_cash_flows(self, ticker: str, years: int) -> list[CashFlowStatement]:
        return await self._annual_statements(CASH_FLOW_ENDPOINT, CashFlowStatement, ticker, years)

    async def get_company_financials(self, ticker: str, years: int = 5) -> CompanyFinancials:
        # Profile first: an unknown ticker fails after one call instead of four.
        profile = await self.get_profile(ticker)
        income, balance, cash = await asyncio.gather(
            self.get_income_statements(profile.symbol, years),
            self.get_balance_sheets(profile.symbol, years),
            self.get_cash_flows(profile.symbol, years),
        )
        return CompanyFinancials(
            profile=profile, income_statements=income, balance_sheets=balance, cash_flows=cash
        )

    async def fetch_raw(self, endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the raw JSON rows for an endpoint, using the cache when possible."""
        cache_key = JsonFileCache.make_key(SOURCE, endpoint, params)
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if cached is not None:
                logger.info("FMP cache hit: %s %s", endpoint, params)
                return cached

        rows = await self._request(endpoint, params)
        # Empty results are not cached, so a newly listed ticker isn't hidden for a whole TTL.
        if self._cache is not None and rows:
            try:
                self._cache.set(cache_key, rows)
            except OSError as exc:
                logger.warning("Could not write FMP cache for %s: %s", endpoint, exc)
        return rows

    # Internals

    async def _annual_statements(
        self, endpoint: str, model: type[StatementT], ticker: str, years: int
    ) -> list[StatementT]:
        params = {"symbol": normalize_ticker(ticker), "period": "annual", "limit": years}
        rows = await self.fetch_raw(endpoint, params)
        return sort_newest_first(self._parse(model, rows, endpoint))

    async def _request(self, endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        url = f"{self._base_url}/{endpoint}"
        query = {**params, "apikey": self._api_key}
        attempt = 0
        while True:
            try:
                response = await self._http.get(url, params=query)
            except httpx.TransportError as exc:
                if attempt < self._max_retries:
                    await self._wait_before_retry(endpoint, type(exc).__name__, attempt)
                    attempt += 1
                    continue
                message = f"FMP request to '{endpoint}' failed: {type(exc).__name__}."
                raise UpstreamError(SOURCE, message) from None

            status = response.status_code
            if status in RETRYABLE_STATUS and attempt < self._max_retries:
                await self._wait_before_retry(endpoint, f"HTTP {status}", attempt)
                attempt += 1
                continue
            if status == 429:
                raise RateLimitError(
                    SOURCE, "FMP rate limit or daily quota reached (HTTP 429). Try again later."
                )
            if status in AUTH_OR_PLAN_STATUS:
                raise UpstreamError(
                    SOURCE,
                    f"FMP rejected the request to '{endpoint}' (HTTP {status}). "
                    "Check FMP_API_KEY and whether your plan includes this endpoint.",
                )
            if status >= 400:
                raise UpstreamError(SOURCE, f"FMP returned HTTP {status} for '{endpoint}'.")
            return self._decode(response, endpoint)

    async def _wait_before_retry(self, endpoint: str, cause: str, attempt: int) -> None:
        delay = self._backoff_seconds * (2**attempt)
        logger.warning(
            "FMP %s: %s; retrying in %.1fs (retry %d of %d)",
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
            raise UpstreamError(SOURCE, f"FMP returned non-JSON data for '{endpoint}'.") from None

        if isinstance(payload, list) and all(isinstance(row, dict) for row in payload):
            return payload
        if isinstance(payload, dict):
            # TODO verify: FMP error body format. Legacy responses used "Error Message".
            detail = payload.get("Error Message") or payload.get("message")
            if detail:
                raise UpstreamError(SOURCE, f"FMP error for '{endpoint}': {self._redact(detail)}")
        raise UpstreamError(SOURCE, f"Unexpected FMP response shape for '{endpoint}'.")

    def _redact(self, text: object) -> str:
        return str(text).replace(self._api_key, "***") if self._api_key else str(text)

    @staticmethod
    def _parse(model: type[ModelT], rows: list[dict[str, Any]], endpoint: str) -> list[ModelT]:
        try:
            return [model.model_validate(row) for row in rows]
        except ValidationError as exc:
            message = f"Could not parse FMP '{endpoint}' response ({exc.error_count()} errors)."
            raise UpstreamError(SOURCE, message) from None
