"""Pydantic schemas for structured AI agent outputs and evidence verification."""

from typing import Literal

from pydantic import BaseModel, Field

from app.analysis.risk_flags import RiskFlag
from app.research.context import EvidenceItem

ClaimType = Literal["numeric", "qualitative"]
NewsSentiment = Literal["positive", "neutral", "negative", "mixed"]
RiskCategory = Literal["financial", "business", "market"]
RiskSeverity = Literal["low", "medium", "high"]

EDUCATIONAL_DISCLAIMER = (
    "Educational research analysis only. Not financial advice, a stock-price prediction, "
    "or a recommendation to buy or sell any security."
)


class Claim(BaseModel):
    """A single factual claim backed by evidence IDs from the shared ResearchContext."""

    text: str = Field(
        min_length=1,
        description="Concise factual claim supported strictly by the cited evidence IDs.",
    )
    claim_type: ClaimType = Field(
        description="'numeric' if the claim cites a specific number/ratio, else 'qualitative'."
    )
    value: float | None = Field(
        default=None,
        description=(
            "Numeric value stated in the claim, matching the unit of the cited evidence item "
            "(for example, 0.40 for a 40% fraction metric, or raw currency amount). "
            "Null for qualitative claims."
        ),
    )
    metric: str | None = Field(
        default=None,
        description="Metric or statement field name referenced (e.g. 'gross_margin', 'revenue').",
    )
    fiscal_year: str | None = Field(
        default=None,
        description="Fiscal year the claim refers to (e.g. '2024'), if applicable.",
    )
    evidence_ids: list[str] = Field(
        min_length=1,
        description="Exact evidence IDs from the provided Research Context backing this claim.",
    )


class FinancialAnalysis(BaseModel):
    """Structured output produced by the Financial Analyst agent."""

    summary: str = Field(
        min_length=1,
        description="Balanced, objective summary of the company's financial profile.",
    )
    revenue: str = Field(
        min_length=1,
        description="Assessment of revenue scale and year-over-year growth trends.",
    )
    profitability: str = Field(
        min_length=1,
        description="Assessment of gross, operating, and net margins and return on equity.",
    )
    cash_flow: str = Field(
        min_length=1,
        description="Assessment of operating cash flow, free cash flow, and FCF margin.",
    )
    debt: str = Field(
        min_length=1,
        description=(
            "Assessment of leverage (debt-to-equity), liquidity (current ratio), "
            "and interest coverage."
        ),
    )
    claims: list[Claim] = Field(
        min_length=1,
        description=(
            "Key factual claims backing the analysis; every claim must cite valid evidence IDs."
        ),
    )


class EvidenceCheckResult(BaseModel):
    """Deterministic verification that agent claims reference valid evidence in ResearchContext."""

    total_claims: int
    claims_with_valid_evidence: int
    unknown_evidence_ids: list[str] = Field(default_factory=list)
    unavailable_evidence_ids: list[str] = Field(default_factory=list)
    claims_missing_evidence: list[int] = Field(default_factory=list)
    all_resolved: bool


class FinancialAnalysisResponse(BaseModel):
    """HTTP response returned by the financial analysis endpoint."""

    ticker: str
    company_name: str | None
    reported_currency: str | None
    analysis: FinancialAnalysis
    evidence_check: EvidenceCheckResult
    cited_evidence: list[EvidenceItem]
    disclaimer: str = EDUCATIONAL_DISCLAIMER


class MarketDevelopment(BaseModel):
    """A concrete recent company development grounded in news evidence."""

    title: str = Field(min_length=1, description="Short title of the development.")
    summary: str = Field(
        min_length=1,
        description="Objective description grounded strictly in the cited news items.",
    )
    sentiment: NewsSentiment = Field(
        description="Tone of the news coverage: positive, neutral, negative, or mixed."
    )
    evidence_ids: list[str] = Field(
        min_length=1,
        description="Exact news evidence IDs (e.g. 'news:12345') backing this development.",
    )


class MarketIntelligence(BaseModel):
    """Structured output produced by the Market Intelligence agent."""

    summary: str = Field(
        min_length=1,
        description="Balanced overview of recent news and company developments.",
    )
    themes: list[str] = Field(
        default_factory=list,
        description="Key recurring themes across recent coverage (empty if no news).",
    )
    developments: list[MarketDevelopment] = Field(
        default_factory=list,
        description="Key recent developments citing news evidence IDs (empty if no news).",
    )
    claims: list[Claim] = Field(
        default_factory=list,
        description="Factual claims grounded in the provided news evidence IDs.",
    )
    news_coverage_note: str | None = Field(
        default=None,
        description="Note on news volume, recency, or lack of recent articles.",
    )


class MarketIntelligenceResponse(BaseModel):
    """HTTP response returned by the market intelligence endpoint."""

    ticker: str
    company_name: str | None
    news_count: int
    analysis: MarketIntelligence
    evidence_check: EvidenceCheckResult
    cited_evidence: list[EvidenceItem]
    disclaimer: str = EDUCATIONAL_DISCLAIMER


class RiskItem(BaseModel):
    """One categorized, evidence-cited company risk identified by the Risk Analyst."""

    category: RiskCategory = Field(
        description="Risk category: 'financial', 'business', or 'market'."
    )
    severity: RiskSeverity = Field(
        description=(
            "Risk severity: 'low', 'medium', or 'high'. A 'financial' risk with 'high' severity "
            "MUST be backed by a Python-computed risk flag in the provided context."
        )
    )
    title: str = Field(min_length=1, description="Short title describing the risk.")
    description: str = Field(
        min_length=1,
        description="Factual explanation of the risk and why it matters.",
    )
    backed_by_flag: str | None = Field(
        default=None,
        description="Exact Python risk flag code (e.g. 'high_leverage') if backed by a flag.",
    )
    evidence_ids: list[str] = Field(
        min_length=1,
        description=(
            "Exact evidence IDs (risk_flag:*, metric:*, fmp:*, or news:*) backing this risk."
        ),
    )


class RiskAnalysis(BaseModel):
    """Structured output produced by the Risk Analyst agent."""

    summary: str = Field(
        min_length=1,
        description="Balanced overview of the company's key financial, business, and market risks.",
    )
    overall_risk_level: RiskSeverity = Field(
        description="Overall risk assessment grounded in the identified risks and flags."
    )
    risks: list[RiskItem] = Field(
        default_factory=list,
        description="Specific risks categorized into financial, business, or market.",
    )
    claims: list[Claim] = Field(
        default_factory=list,
        description="Key factual claims backing the risk assessment, citing valid evidence IDs.",
    )
    methodology_note: str = Field(
        min_length=1,
        description=(
            "Brief note stating that automated financial risk flags use general heuristic "
            "thresholds that vary by sector and are not investment advice."
        ),
    )


class RiskAnalysisResponse(BaseModel):
    """HTTP response returned by the risk analysis endpoint."""

    ticker: str
    company_name: str | None
    risk_flags: list[RiskFlag]
    analysis: RiskAnalysis
    evidence_check: EvidenceCheckResult
    cited_evidence: list[EvidenceItem]
    disclaimer: str = EDUCATIONAL_DISCLAIMER
