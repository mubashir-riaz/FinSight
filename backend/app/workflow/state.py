"""Shared LangGraph state definition for a multi-agent research run."""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from app.research.context import ResearchContext
from app.schemas.agents import FinancialAnalysis, MarketIntelligence, RiskAnalysis
from app.schemas.report import (
    AgentEvent,
    DebateCase,
    DebateConclusion,
    FinalReport,
    VerificationSummary,
    WorkflowError,
)


class ResearchState(TypedDict, total=False):
    """State passed across LangGraph nodes during one company research run."""

    ticker: str
    context: ResearchContext | None
    financial_analysis: FinancialAnalysis | None
    market_intelligence: MarketIntelligence | None
    risk_analysis: RiskAnalysis | None
    bull_case: DebateCase | None
    bear_case: DebateCase | None
    verification_summary: VerificationSummary | None
    debate_conclusion: DebateConclusion | None
    report: FinalReport | None
    events: Annotated[list[AgentEvent], operator.add]
    errors: Annotated[list[WorkflowError], operator.add]
