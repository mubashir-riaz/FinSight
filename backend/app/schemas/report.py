"""Pydantic schemas for debate cases, claim verification, final reports, and research runs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.analysis.risk_flags import RiskFlag
from app.research.context import EvidenceItem
from app.schemas.agents import (
    EDUCATIONAL_DISCLAIMER,
    Claim,
    ClaimType,
    FinancialAnalysis,
    MarketIntelligence,
    RiskItem,
    RiskSeverity,
)
from app.schemas.financials import TICKER_PATTERN, CompanyProfile

DebateStance = Literal["bull", "bear"]
ClaimVerdict = Literal["supported", "partially_supported", "unsupported"]
ClaimSourceAgent = Literal[
    "financial_analyst", "market_intelligence", "risk_analyst", "bull", "bear"
]
CheckMethod = Literal["deterministic", "llm_qualitative"]
NodeStatus = Literal["started", "completed", "failed", "skipped"]
RunStatus = Literal["queued", "running", "completed", "failed"]


class DebateArgument(BaseModel):
    """One structured point in the Bull or Bear case, backed by evidence IDs."""

    title: str = Field(min_length=1, description="Concise heading for the argument.")
    rationale: str = Field(
        min_length=1,
        description="Evidence-grounded explanation supporting this stance.",
    )
    evidence_ids: list[str] = Field(
        min_length=1,
        description="Exact evidence IDs from the shared Research Context backing this point.",
    )


class DebateCase(BaseModel):
    """Structured output produced by the Bull or Bear agent."""

    stance: DebateStance = Field(description="Either 'bull' (positive) or 'bear' (negative).")
    thesis: str = Field(min_length=1, description="Core thesis for this stance.")
    arguments: list[DebateArgument] = Field(
        min_length=1,
        description="Key supporting arguments grounded strictly in the shared evidence.",
    )
    key_counter_risks: list[str] = Field(
        default_factory=list,
        description="Factors or conditions that could challenge or invalidate this stance.",
    )
    claims: list[Claim] = Field(
        min_length=1,
        description="Specific factual claims backing this case, each citing valid evidence IDs.",
    )


class DeterministicClaimCheck(BaseModel):
    """Outcome of deterministic Python verification for one claim."""

    claim_index: int
    agent: ClaimSourceAgent
    claim: Claim
    evidence_resolved: bool
    unknown_evidence_ids: list[str] = Field(default_factory=list)
    unavailable_evidence_ids: list[str] = Field(default_factory=list)
    numeric_checked: bool = False
    numeric_match: bool | None = None
    matched_evidence_id: str | None = None
    expected_value: float | None = None
    relative_error: float | None = None
    verdict: ClaimVerdict | None = None
    reason: str


class QualitativeVerdictItem(BaseModel):
    """Critic LLM judgment for one qualitative claim whose evidence IDs already resolved."""

    claim_index: int = Field(description="Exact integer claim_index from the provided list.")
    verdict: ClaimVerdict = Field(description="Whether the cited evidence supports the claim text.")
    reason: str = Field(
        min_length=1,
        description="Concise justification grounded in the cited evidence.",
    )


class DebateConclusion(BaseModel):
    """Balanced synthesis of the Bull vs Bear debate produced by the Critic."""

    summary: str = Field(
        min_length=1,
        description="Balanced synthesis weighing both positive and negative evidence.",
    )
    key_tensions: list[str] = Field(
        default_factory=list,
        description="Main points of disagreement between the Bull and Bear cases.",
    )
    bull_strength: str = Field(
        min_length=1,
        description="Assessment of how strongly evidence supports the Bull case.",
    )
    bear_strength: str = Field(
        min_length=1,
        description="Assessment of how strongly evidence supports the Bear case.",
    )
    evidence_balance_note: str = Field(
        min_length=1,
        description="Objective note on data completeness, limitations, and evidence balance.",
    )


class CriticOutput(BaseModel):
    """Structured output returned by the Critic/Verifier LLM step."""

    qualitative_verdicts: list[QualitativeVerdictItem] = Field(
        default_factory=list,
        description="Qualitative verdicts for each pending claim_index provided in the prompt.",
    )
    debate_conclusion: DebateConclusion = Field(
        description="Balanced synthesis of the Bull and Bear cases."
    )


class ClaimVerification(BaseModel):
    """Final per-claim verification record included in the FinalReport."""

    claim_index: int
    agent: ClaimSourceAgent
    claim_text: str
    claim_type: ClaimType
    claimed_value: float | None = None
    expected_value: float | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    verdict: ClaimVerdict
    check_method: CheckMethod
    reason: str


class VerificationSummary(BaseModel):
    """Aggregate claim verification metrics and per-claim verdicts."""

    total_claims: int
    supported: int
    partially_supported: int
    unsupported: int
    deterministic_checks: int
    llm_checks: int
    citation_validity_rate: float
    numeric_accuracy_rate: float | None = None
    verdicts: list[ClaimVerification] = Field(default_factory=list)


class AgentEvent(BaseModel):
    """Lifecycle event recorded for each workflow node."""

    node: str
    status: NodeStatus
    started_at: datetime
    ended_at: datetime | None = None
    message: str = ""


class WorkflowError(BaseModel):
    """Non-fatal or fatal error recorded during a research run."""

    node: str
    error_type: str
    message: str


class ResearchFindings(BaseModel):
    """Grouped findings from the Financial, Market Intelligence, and Risk agents."""

    financial: FinancialAnalysis | None = None
    market: MarketIntelligence | None = None
    risk_summary: str | None = None
    overall_risk_level: RiskSeverity | None = None
    risk_methodology_note: str | None = None


class FinalReport(BaseModel):
    """Complete evidence-cited research report produced by the multi-agent workflow."""

    company: CompanyProfile | None = None
    ticker: str
    reported_currency: str | None = None
    generated_at: datetime
    findings: ResearchFindings
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    bull_case: DebateCase | None = None
    bear_case: DebateCase | None = None
    debate_conclusion: DebateConclusion | None = None
    verification_summary: VerificationSummary
    sources: list[EvidenceItem] = Field(default_factory=list)
    errors: list[WorkflowError] = Field(default_factory=list)
    partial: bool = False
    disclaimer: str = EDUCATIONAL_DISCLAIMER


class ResearchRunRequest(BaseModel):
    """Request body for starting a new multi-agent research run."""

    ticker: str = Field(pattern=TICKER_PATTERN, description="Stock ticker, e.g. AAPL")


class ResearchRunCreated(BaseModel):
    """Immediate response returned when a research run is queued."""

    run_id: str
    ticker: str
    status: RunStatus
    created_at: datetime


class ResearchRunState(BaseModel):
    """Current status, agent activity timeline, and final report for a research run."""

    run_id: str
    ticker: str
    status: RunStatus
    created_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    events: list[AgentEvent] = Field(default_factory=list)
    report: FinalReport | None = None


class ResearchRunSummary(BaseModel):
    """Compact research run summary returned by the history list endpoint."""

    run_id: str
    ticker: str
    company_name: str | None = None
    status: RunStatus
    created_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    partial: bool | None = None
