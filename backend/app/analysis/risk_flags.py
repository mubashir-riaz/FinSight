"""Deterministic financial risk flags computed in Python from statements and metrics.

All thresholds below are general educational heuristics, NOT investment advice. Normal
ranges vary substantially across sectors (for example, utilities, banks, and capital-heavy
manufacturers carry higher leverage than software firms). Any flag whose required metric
or statement value is missing (`None`) is skipped — never guessed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field

from app.analysis.metrics import fiscal_year_sort_key, index_by_fiscal_year, prior_fiscal_year
from app.schemas.financials import CompanyFinancials, MetricValue

RiskFlagSeverity = Literal["low", "medium", "high"]

SECTOR_LIMITATION_NOTE = (
    "Heuristic threshold for educational screening only; acceptable ranges vary by industry."
)

# Documented heuristic thresholds
DEBT_TO_EQUITY_HIGH = 2.0
DEBT_TO_EQUITY_MEDIUM = 1.5
CURRENT_RATIO_HIGH = 1.0
CURRENT_RATIO_MEDIUM = 1.2
INTEREST_COVERAGE_HIGH = 2.0
INTEREST_COVERAGE_MEDIUM = 4.0
REVENUE_DECLINE_HIGH = -0.10
REVENUE_DECLINE_MEDIUM = 0.0
MARGIN_DROP_HIGH = 0.05
MARGIN_DROP_MEDIUM = 0.02


def risk_flag_evidence_id(code: str, fiscal_year: str) -> str:
    return f"risk_flag:{code}:{fiscal_year}"


class RiskFlag(BaseModel):
    """One deterministic financial risk signal derived from Python-computed metrics."""

    code: str
    title: str
    severity: RiskFlagSeverity
    fiscal_year: str
    summary: str
    threshold_note: str
    evidence_ids: list[str] = Field(min_length=1)

    @property
    def evidence_id(self) -> str:
        return risk_flag_evidence_id(self.code, self.fiscal_year)


def _metric_lookup(metrics: Sequence[MetricValue]) -> dict[tuple[str, str], MetricValue]:
    return {(m.name, m.fiscal_year): m for m in metrics}


def _metric_val(
    lookup: dict[tuple[str, str], MetricValue], name: str, fiscal_year: str
) -> float | None:
    metric = lookup.get((name, fiscal_year))
    return metric.value if metric is not None else None


def compute_risk_flags(
    financials: CompanyFinancials, metrics: Sequence[MetricValue]
) -> list[RiskFlag]:
    """Evaluate documented heuristic risk rules on the latest available fiscal year."""
    balance_by_year = index_by_fiscal_year(financials.balance_sheets)
    years = sorted(
        {m.fiscal_year for m in metrics} | set(balance_by_year),
        key=fiscal_year_sort_key,
        reverse=True,
    )
    if not years:
        return []

    latest_fy = years[0]
    prior_fy = prior_fiscal_year(latest_fy)
    lookup = _metric_lookup(metrics)
    flags: list[RiskFlag] = []

    # 1. Negative stockholders' equity
    latest_balance = balance_by_year.get(latest_fy)
    if (
        latest_balance is not None
        and latest_balance.total_stockholders_equity is not None
        and latest_balance.total_stockholders_equity < 0
    ):
        eq = latest_balance.total_stockholders_equity
        flags.append(
            RiskFlag(
                code="negative_equity",
                title="Negative stockholders' equity",
                severity="high",
                fiscal_year=latest_fy,
                summary=(
                    f"FY{latest_fy} total stockholders' equity is negative ({eq:,.0f}), "
                    "indicating accumulated deficits or buybacks exceeding book equity."
                ),
                threshold_note=f"Triggered when stockholders' equity < 0. {SECTOR_LIMITATION_NOTE}",
                evidence_ids=[f"fmp:balance:{latest_fy}:total_stockholders_equity"],
            )
        )

    # 2. High leverage (Debt-to-Equity)
    dte = _metric_val(lookup, "debt_to_equity", latest_fy)
    if dte is not None:
        if dte >= DEBT_TO_EQUITY_HIGH:
            flags.append(
                RiskFlag(
                    code="high_leverage",
                    title="High debt-to-equity ratio",
                    severity="high",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} debt-to-equity is {dte:.2f}x, at or above the "
                        f"{DEBT_TO_EQUITY_HIGH:.1f}x high-leverage heuristic."
                    ),
                    threshold_note=(
                        f"High >= {DEBT_TO_EQUITY_HIGH:.1f}x, "
                        f"medium >= {DEBT_TO_EQUITY_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:debt_to_equity:{latest_fy}"],
                )
            )
        elif dte >= DEBT_TO_EQUITY_MEDIUM:
            flags.append(
                RiskFlag(
                    code="high_leverage",
                    title="Elevated debt-to-equity ratio",
                    severity="medium",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} debt-to-equity is {dte:.2f}x, at or above the "
                        f"{DEBT_TO_EQUITY_MEDIUM:.1f}x elevated-leverage heuristic."
                    ),
                    threshold_note=(
                        f"High >= {DEBT_TO_EQUITY_HIGH:.1f}x, "
                        f"medium >= {DEBT_TO_EQUITY_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:debt_to_equity:{latest_fy}"],
                )
            )

    # 3. Low current ratio (short-term liquidity)
    cr = _metric_val(lookup, "current_ratio", latest_fy)
    if cr is not None:
        if cr < CURRENT_RATIO_HIGH:
            flags.append(
                RiskFlag(
                    code="low_current_ratio",
                    title="Current ratio below 1.0x",
                    severity="high",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} current ratio is {cr:.2f}x, below "
                        f"{CURRENT_RATIO_HIGH:.1f}x (current liabilities exceed current assets)."
                    ),
                    threshold_note=(
                        f"High < {CURRENT_RATIO_HIGH:.1f}x, "
                        f"medium < {CURRENT_RATIO_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:current_ratio:{latest_fy}"],
                )
            )
        elif cr < CURRENT_RATIO_MEDIUM:
            flags.append(
                RiskFlag(
                    code="low_current_ratio",
                    title="Tight short-term liquidity",
                    severity="medium",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} current ratio is {cr:.2f}x, below the "
                        f"{CURRENT_RATIO_MEDIUM:.1f}x liquidity buffer heuristic."
                    ),
                    threshold_note=(
                        f"High < {CURRENT_RATIO_HIGH:.1f}x, "
                        f"medium < {CURRENT_RATIO_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:current_ratio:{latest_fy}"],
                )
            )

    # 4. Negative free cash flow
    fcf = _metric_val(lookup, "free_cash_flow", latest_fy)
    if fcf is not None and fcf < 0:
        flags.append(
            RiskFlag(
                code="negative_free_cash_flow",
                title="Negative free cash flow",
                severity="high",
                fiscal_year=latest_fy,
                summary=(
                    f"FY{latest_fy} free cash flow is negative ({fcf:,.0f}), meaning operating "
                    "cash flow did not cover capital expenditures."
                ),
                threshold_note=f"Triggered when free cash flow < 0. {SECTOR_LIMITATION_NOTE}",
                evidence_ids=[f"metric:free_cash_flow:{latest_fy}"],
            )
        )

    # 5. Weak interest coverage
    ic = _metric_val(lookup, "interest_coverage", latest_fy)
    if ic is not None:
        if ic < INTEREST_COVERAGE_HIGH:
            flags.append(
                RiskFlag(
                    code="weak_interest_coverage",
                    title="Weak interest coverage",
                    severity="high",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} interest coverage is {ic:.2f}x, below the "
                        f"{INTEREST_COVERAGE_HIGH:.1f}x high-risk heuristic."
                    ),
                    threshold_note=(
                        f"High < {INTEREST_COVERAGE_HIGH:.1f}x, "
                        f"medium < {INTEREST_COVERAGE_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:interest_coverage:{latest_fy}"],
                )
            )
        elif ic < INTEREST_COVERAGE_MEDIUM:
            flags.append(
                RiskFlag(
                    code="weak_interest_coverage",
                    title="Moderate interest coverage cushion",
                    severity="medium",
                    fiscal_year=latest_fy,
                    summary=(
                        f"FY{latest_fy} interest coverage is {ic:.2f}x, below the "
                        f"{INTEREST_COVERAGE_MEDIUM:.1f}x comfort heuristic."
                    ),
                    threshold_note=(
                        f"High < {INTEREST_COVERAGE_HIGH:.1f}x, "
                        f"medium < {INTEREST_COVERAGE_MEDIUM:.1f}x. {SECTOR_LIMITATION_NOTE}"
                    ),
                    evidence_ids=[f"metric:interest_coverage:{latest_fy}"],
                )
            )

    # 6. Negative net margin (unprofitable)
    nm = _metric_val(lookup, "net_margin", latest_fy)
    if nm is not None and nm < 0:
        flags.append(
            RiskFlag(
                code="negative_net_margin",
                title="Negative net profit margin",
                severity="high",
                fiscal_year=latest_fy,
                summary=f"FY{latest_fy} net margin is {nm * 100:.2f}%, indicating a net loss.",
                threshold_note=f"Triggered when net margin < 0%. {SECTOR_LIMITATION_NOTE}",
                evidence_ids=[f"metric:net_margin:{latest_fy}"],
            )
        )

    # 7. Declining revenue
    rev_growth = _metric_val(lookup, "revenue_growth_yoy", latest_fy)
    if rev_growth is not None and rev_growth < REVENUE_DECLINE_MEDIUM:
        severity: RiskFlagSeverity = "high" if rev_growth <= REVENUE_DECLINE_HIGH else "medium"
        flags.append(
            RiskFlag(
                code="declining_revenue",
                title="Year-over-year revenue contraction",
                severity=severity,
                fiscal_year=latest_fy,
                summary=f"FY{latest_fy} revenue declined {abs(rev_growth) * 100:.2f}% YoY.",
                threshold_note=(
                    f"High <= {REVENUE_DECLINE_HIGH * 100:.0f}%, medium < 0%. "
                    f"{SECTOR_LIMITATION_NOTE}"
                ),
                evidence_ids=[f"metric:revenue_growth_yoy:{latest_fy}"],
            )
        )

    # 8. Operating margin compression (YoY)
    if prior_fy is not None:
        cur_om = _metric_val(lookup, "operating_margin", latest_fy)
        prev_om = _metric_val(lookup, "operating_margin", prior_fy)
        if cur_om is not None and prev_om is not None:
            drop = prev_om - cur_om
            if drop >= MARGIN_DROP_MEDIUM:
                sev: RiskFlagSeverity = "high" if drop >= MARGIN_DROP_HIGH else "medium"
                flags.append(
                    RiskFlag(
                        code="margin_compression",
                        title="Operating margin compression",
                        severity=sev,
                        fiscal_year=latest_fy,
                        summary=(
                            f"Operating margin narrowed by {drop * 100:.2f} percentage points "
                            f"from {prev_om * 100:.2f}% (FY{prior_fy}) to "
                            f"{cur_om * 100:.2f}% (FY{latest_fy})."
                        ),
                        threshold_note=(
                            f"High >= {MARGIN_DROP_HIGH * 100:.0f}pp drop, "
                            f"medium >= {MARGIN_DROP_MEDIUM * 100:.0f}pp drop. "
                            f"{SECTOR_LIMITATION_NOTE}"
                        ),
                        evidence_ids=[
                            f"metric:operating_margin:{latest_fy}",
                            f"metric:operating_margin:{prior_fy}",
                        ],
                    )
                )

    return flags
