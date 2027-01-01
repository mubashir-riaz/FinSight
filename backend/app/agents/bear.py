"""Bear agent: builds an evidence-cited cautious/negative case from ResearchContext."""

from __future__ import annotations

from pathlib import Path

from app.agents.bull import run_debate_agent
from app.llm.base import LLMProvider
from app.research.context import ResearchContext
from app.schemas.agents import (
    EvidenceCheckResult,
    FinancialAnalysis,
    MarketIntelligence,
    RiskAnalysis,
)
from app.schemas.report import DebateCase

AGENT_NAME = "bear"
PROMPT_PATH = Path(__file__).parent / "prompts" / "bear.md"


async def run_bear_agent(
    context: ResearchContext,
    llm: LLMProvider,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    max_validation_retries: int = 1,
) -> tuple[DebateCase, EvidenceCheckResult]:
    """Run the Bear debate agent."""
    return await run_debate_agent(
        "bear",
        PROMPT_PATH,
        context,
        llm,
        financial=financial,
        market=market,
        risk=risk,
        max_validation_retries=max_validation_retries,
    )
