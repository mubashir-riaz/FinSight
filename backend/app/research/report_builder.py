"""Deterministic assembly of a FinalReport from workflow outputs and shared evidence."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from app.analysis.claim_checks import build_verification_summary
from app.research.context import EvidenceItem, ResearchContext
from app.research.evidence import resolve_evidence_ids
from app.schemas.agents import (
    EDUCATIONAL_DISCLAIMER,
    FinancialAnalysis,
    MarketIntelligence,
    RiskAnalysis,
)
from app.schemas.report import (
    DebateCase,
    DebateConclusion,
    FinalReport,
    ResearchFindings,
    VerificationSummary,
    WorkflowError,
)


def collect_report_sources(
    context: ResearchContext | None,
    *,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    bull: DebateCase | None = None,
    bear: DebateCase | None = None,
) -> list[EvidenceItem]:
    """Resolve every unique EvidenceItem cited anywhere in the report, preserving order."""
    if context is None:
        return []

    id_groups: list[Sequence[str]] = []
    if financial is not None:
        id_groups.extend(c.evidence_ids for c in financial.claims)
    if market is not None:
        id_groups.extend(d.evidence_ids for d in market.developments)
        id_groups.extend(c.evidence_ids for c in market.claims)
    if risk is not None:
        id_groups.extend(r.evidence_ids for r in risk.risks)
        id_groups.extend(c.evidence_ids for c in risk.claims)
    if bull is not None:
        id_groups.extend(a.evidence_ids for a in bull.arguments)
        id_groups.extend(c.evidence_ids for c in bull.claims)
    if bear is not None:
        id_groups.extend(a.evidence_ids for a in bear.arguments)
        id_groups.extend(c.evidence_ids for c in bear.claims)

    return resolve_evidence_ids(id_groups, context)


def build_final_report(
    ticker: str,
    *,
    context: ResearchContext | None = None,
    financial: FinancialAnalysis | None = None,
    market: MarketIntelligence | None = None,
    risk: RiskAnalysis | None = None,
    bull: DebateCase | None = None,
    bear: DebateCase | None = None,
    debate_conclusion: DebateConclusion | None = None,
    verification_summary: VerificationSummary | None = None,
    errors: Sequence[WorkflowError] = (),
    generated_at: datetime | None = None,
) -> FinalReport:
    """Deterministically build a FinalReport, including when some workflow nodes failed."""
    sources = collect_report_sources(
        context, financial=financial, market=market, risk=risk, bull=bull, bear=bear
    )
    summary = verification_summary or build_verification_summary([], [])
    error_list = list(errors)
    missing_core = any(
        part is None for part in (context, financial, market, risk, bull, bear, debate_conclusion)
    )

    return FinalReport(
        company=context.financials.profile if context is not None else None,
        ticker=context.ticker if context is not None else ticker.strip().upper(),
        reported_currency=context.reported_currency if context is not None else None,
        generated_at=generated_at or datetime.now(UTC),
        findings=ResearchFindings(
            financial=financial,
            market=market,
            risk_summary=risk.summary if risk is not None else None,
            overall_risk_level=risk.overall_risk_level if risk is not None else None,
            risk_methodology_note=risk.methodology_note if risk is not None else None,
        ),
        risk_flags=list(context.risk_flags) if context is not None else [],
        risks=list(risk.risks) if risk is not None else [],
        bull_case=bull,
        bear_case=bear,
        debate_conclusion=debate_conclusion,
        verification_summary=summary,
        sources=sources,
        errors=error_list,
        partial=bool(error_list) or missing_core,
        disclaimer=EDUCATIONAL_DISCLAIMER,
    )
