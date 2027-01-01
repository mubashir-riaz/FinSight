from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.data.fmp_client import FMPClient
from app.research.context import ResearchContext, build_research_context
from app.schemas.financials import TICKER_PATTERN, SymbolSearchResult

router = APIRouter(prefix="/api/companies", tags=["companies"])


async def get_fmp_client(request: Request) -> AsyncIterator[FMPClient]:
    """One client per request; raises MissingApiKeyError (HTTP 503) if FMP_API_KEY is unset."""
    client = FMPClient.from_settings(request.app.state.settings)
    try:
        yield client
    finally:
        await client.aclose()


FMPClientDep = Annotated[FMPClient, Depends(get_fmp_client)]


@router.get("/search", response_model=list[SymbolSearchResult])
async def search_companies(
    client: FMPClientDep,
    q: Annotated[str, Query(min_length=1, max_length=50, description="Ticker or company name")],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[SymbolSearchResult]:
    return await client.search_symbols(q, limit=limit)


@router.get("/{ticker}/financials", response_model=ResearchContext)
async def get_company_financials(
    request: Request,
    client: FMPClientDep,
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN, description="e.g. AAPL")],
) -> ResearchContext:
    years = request.app.state.settings.fmp_statement_years
    financials = await client.get_company_financials(ticker, years=years)
    return build_research_context(financials)
