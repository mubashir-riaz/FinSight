"""Pydantic schemas for structured AI agent outputs and evidence verification."""

from typing import Literal

from pydantic import BaseModel, Field

from app.research.context import EvidenceItem

ClaimType = Literal["numeric", "qualitative"]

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
