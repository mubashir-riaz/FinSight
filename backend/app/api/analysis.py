"""HTTP routes for running individual AI research agents."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request

from app.agents.financial_analyst import run_financial_analyst
from app.api.companies import FMPClientDep
from app.llm.base import LLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.research.context import build_research_context
from app.research.evidence import resolve_cited_evidence
from app.schemas.agents import FinancialAnalysisResponse
from app.schemas.financials import TICKER_PATTERN

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


async def get_llm_provider(request: Request) -> AsyncIterator[LLMProvider]:
    """One LLM provider per request; raises MissingApiKeyError (HTTP 503) if unset."""
    provider = GeminiLLMProvider.from_settings(request.app.state.settings)
    try:
        yield provider
    finally:
        await provider.aclose()


LLMProviderDep = Annotated[LLMProvider, Depends(get_llm_provider)]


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
