"""HTTP routes for running individual AI research agents."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request

from app.agents.financial_analyst import run_financial_analyst
from app.agents.market_intelligence import run_market_intelligence
from app.agents.risk_analyst import run_risk_analyst
from app.api.companies import FMPClientDep
from app.data.finnhub_client import FinnhubClient
from app.llm.base import LLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.research.context import build_research_context
from app.research.evidence import resolve_cited_evidence, resolve_evidence_ids
from app.schemas.agents import (
    FinancialAnalysisResponse,
    MarketIntelligenceResponse,
    RiskAnalysisResponse,
)
from app.schemas.financials import TICKER_PATTERN

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


async def get_llm_provider(request: Request) -> AsyncIterator[LLMProvider]:
    """One LLM provider per request; raises MissingApiKeyError (HTTP 503) if unset."""
    provider = GeminiLLMProvider.from_settings(request.app.state.settings)
    try:
        yield provider
    finally:
        await provider.aclose()


async def get_finnhub_client(request: Request) -> AsyncIterator[FinnhubClient]:
    """One Finnhub client per request; raises MissingApiKeyError (HTTP 503) if unset."""
    client = FinnhubClient.from_settings(request.app.state.settings)
    try:
        yield client
    finally:
        await client.aclose()


LLMProviderDep = Annotated[LLMProvider, Depends(get_llm_provider)]
FinnhubClientDep = Annotated[FinnhubClient, Depends(get_finnhub_client)]


@router.post("/financial/{ticker}", response_model=FinancialAnalysisResponse)
async def analyze_company_financials(
    request: Request,
    fmp_client: FMPClientDep,
    llm_provider: LLMProviderDep,
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN, description="e.g. AAPL")],
) -> FinancialAnalysisResponse:
    years = request.app.state.settings.fmp_statement_years
    financials = await fmp_client.get_company_financials(ticker, years=years)
    context = build_research_context(financials)
    analysis, evidence_check = await run_financial_analyst(context, llm_provider)
    cited = resolve_cited_evidence(analysis.claims, context)
    return FinancialAnalysisResponse(
        ticker=context.ticker,
        company_name=context.company_name,
        reported_currency=context.reported_currency,
        analysis=analysis,
        evidence_check=evidence_check,
        cited_evidence=cited,
    )


@router.post("/market/{ticker}", response_model=MarketIntelligenceResponse)
async def analyze_company_market(
    request: Request,
    fmp_client: FMPClientDep,
    finnhub_client: FinnhubClientDep,
    llm_provider: LLMProviderDep,
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN, description="e.g. AAPL")],
) -> MarketIntelligenceResponse:
    settings = request.app.state.settings
    financials = await fmp_client.get_company_financials(ticker, years=settings.fmp_statement_years)
    news = await finnhub_client.get_company_news(
        financials.profile.symbol,
        days=settings.finnhub_news_days,
        limit=settings.finnhub_news_limit,
    )
    context = build_research_context(financials, news=news)
    analysis, evidence_check = await run_market_intelligence(context, llm_provider)
    cited = resolve_evidence_ids(
        [
            *(d.evidence_ids for d in analysis.developments),
            *(c.evidence_ids for c in analysis.claims),
        ],
        context,
    )
    return MarketIntelligenceResponse(
        ticker=context.ticker,
        company_name=context.company_name,
        news_count=len(context.news),
        analysis=analysis,
        evidence_check=evidence_check,
        cited_evidence=cited,
    )


@router.post("/risk/{ticker}", response_model=RiskAnalysisResponse)
async def analyze_company_risk(
    request: Request,
    fmp_client: FMPClientDep,
    finnhub_client: FinnhubClientDep,
    llm_provider: LLMProviderDep,
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN, description="e.g. AAPL")],
) -> RiskAnalysisResponse:
    settings = request.app.state.settings
    financials = await fmp_client.get_company_financials(ticker, years=settings.fmp_statement_years)
    news = await finnhub_client.get_company_news(
        financials.profile.symbol,
        days=settings.finnhub_news_days,
        limit=settings.finnhub_news_limit,
    )
    context = build_research_context(financials, news=news)
    analysis, evidence_check = await run_risk_analyst(context, llm_provider)
    cited = resolve_evidence_ids(
        [*(r.evidence_ids for r in analysis.risks), *(c.evidence_ids for c in analysis.claims)],
        context,
    )
    return RiskAnalysisResponse(
        ticker=context.ticker,
        company_name=context.company_name,
        risk_flags=context.risk_flags,
        analysis=analysis,
        evidence_check=evidence_check,
        cited_evidence=cited,
    )
