"""Shared research context: company data, Python-computed metrics, and citable evidence.

Every fact an agent may cite has a stable evidence ID:
    fmp:profile:<field>                           company profile field
    fmp:<income|balance|cashflow>:<fy>:<field>    annual statement value
    metric:<name>:<fy>                            metric computed in Python
    news:<id-or-hash>                             company news article (Finnhub)
    risk_flag:<code>:<fy>                         deterministic risk flag computed in Python
Field names are the snake_case names used by the API responses (e.g. `gross_profit`).
"""

from collections import Counter
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.analysis.metrics import METRIC_LABELS, compute_metrics, index_by_fiscal_year
from app.analysis.risk_flags import RiskFlag, compute_risk_flags, risk_flag_evidence_id
from app.data.fmp_client import (
    BALANCE_ENDPOINT,
    CASH_FLOW_ENDPOINT,
    INCOME_ENDPOINT,
    PROFILE_ENDPOINT,
)
from app.schemas.financials import (
    CompanyFinancials,
    CompanyProfile,
    FinancialStatement,
    MetricValue,
    StatementKind,
)
from app.schemas.news import NewsItem

PROFILE_EVIDENCE_FIELDS = (
    "company_name",
    "sector",
    "industry",
    "exchange",
    "country",
    "currency",
    "ceo",
    "website",
    "market_cap",
)
STATEMENT_SOURCES: dict[StatementKind, str] = {
    "income": f"FMP /stable/{INCOME_ENDPOINT}",
    "balance": f"FMP /stable/{BALANCE_ENDPOINT}",
    "cashflow": f"FMP /stable/{CASH_FLOW_ENDPOINT}",
}
STATEMENT_NAMES: dict[StatementKind, str] = {
    "income": "income statement",
    "balance": "balance sheet",
    "cashflow": "cash flow statement",
}
PER_SHARE_FIELDS = frozenset({"eps", "eps_diluted"})


def profile_evidence_id(field_name: str) -> str:
    return f"fmp:profile:{field_name}"


def statement_evidence_id(statement: StatementKind, fiscal_year: str, field_name: str) -> str:
    return f"fmp:{statement}:{fiscal_year}:{field_name}"


def metric_evidence_id(name: str, fiscal_year: str) -> str:
    return f"metric:{name}:{fiscal_year}"


class EvidenceItem(BaseModel):
    id: str
    kind: Literal["profile", "statement", "metric", "news", "risk_flag"]
    label: str
    value: float | str | None
    unit: str | None = None
    fiscal_year: str | None = None
    source: str
    url: str | None = None
    published_at: datetime | None = None
    derived_from: list[str] = Field(default_factory=list)
    unavailable_reason: str | None = None


class ResearchContext(BaseModel):
    """Structured data shared by all agents. Agents cite facts by evidence ID."""

    ticker: str
    company_name: str | None
    reported_currency: str | None
    generated_at: datetime
    financials: CompanyFinancials
    metrics: list[MetricValue]
    news: list[NewsItem] = Field(default_factory=list)
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    evidence: list[EvidenceItem]

    @model_validator(mode="after")
    def check_unique_evidence_ids(self) -> "ResearchContext":
        duplicates = sorted(i for i, n in Counter(e.id for e in self.evidence).items() if n > 1)
        if duplicates:
            raise ValueError(f"duplicate evidence IDs: {duplicates}")
        return self

    def evidence_by_id(self) -> dict[str, EvidenceItem]:
        return {item.id: item for item in self.evidence}


def _humanize(field_name: str) -> str:
    return field_name.replace("_", " ").capitalize()


def _profile_evidence(profile: CompanyProfile) -> list[EvidenceItem]:
    items = []
    for field_name in PROFILE_EVIDENCE_FIELDS:
        value = getattr(profile, field_name)
        if value is None:
            continue
        items.append(
            EvidenceItem(
                id=profile_evidence_id(field_name),
                kind="profile",
                label=_humanize(field_name),
                value=value,
                unit=profile.currency if field_name == "market_cap" else None,
                source=f"FMP /stable/{PROFILE_ENDPOINT}",
            )
        )
    return items


def _statement_evidence(
    statement: StatementKind, rows: list[FinancialStatement]
) -> list[EvidenceItem]:
    items = []
    for fiscal_year, row in index_by_fiscal_year(rows).items():
        value_fields = [
            f for f in type(row).model_fields if f not in FinancialStatement.model_fields
        ]
        for field_name in value_fields:
            value = getattr(row, field_name)
            if value is None:
                continue
            unit = row.reported_currency
            if unit and field_name in PER_SHARE_FIELDS:
                unit = f"{unit} per share"
            items.append(
                EvidenceItem(
                    id=statement_evidence_id(statement, fiscal_year, field_name),
                    kind="statement",
                    label=f"{_humanize(field_name)} ({STATEMENT_NAMES[statement]})",
                    value=value,
                    unit=unit,
                    fiscal_year=fiscal_year,
                    source=STATEMENT_SOURCES[statement],
                )
            )
    return items


def _metric_evidence(metrics: list[MetricValue], currency: str | None) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            id=metric_evidence_id(m.name, m.fiscal_year),
            kind="metric",
            label=METRIC_LABELS.get(m.name, _humanize(m.name)),
            value=m.value,
            unit=currency if m.unit == "currency" else m.unit,
            fiscal_year=m.fiscal_year,
            source=f"Computed in Python: {m.formula}",
            derived_from=[
                statement_evidence_id(i.statement, i.fiscal_year, i.field_name)
                for i in m.inputs
                if i.value is not None
            ],
            unavailable_reason=m.unavailable_reason,
        )
        for m in metrics
    ]


def _news_evidence(news: list[NewsItem]) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            id=item.evidence_id,
            kind="news",
            label=item.headline,
            value=item.summary or item.headline,
            source=f"Finnhub ({item.source})",
            url=item.url or None,
            published_at=item.published_at,
        )
        for item in news
    ]


def _risk_flag_evidence(risk_flags: list[RiskFlag]) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            id=risk_flag_evidence_id(flag.code, flag.fiscal_year),
            kind="risk_flag",
            label=flag.title,
            value=flag.summary,
            fiscal_year=flag.fiscal_year,
            source=f"Computed in Python ({flag.severity} risk flag)",
            derived_from=list(flag.evidence_ids),
        )
        for flag in risk_flags
    ]


def build_research_context(
    financials: CompanyFinancials,
    *,
    news: list[NewsItem] | None = None,
    generated_at: datetime | None = None,
) -> ResearchContext:
    news_items = list(news) if news is not None else []
    metrics = compute_metrics(financials)
    risk_flags = compute_risk_flags(financials, metrics)
    latest_income = financials.income_statements[0] if financials.income_statements else None
    currency = latest_income.reported_currency if latest_income else None

    evidence = [
        *_profile_evidence(financials.profile),
        *_statement_evidence("income", financials.income_statements),
        *_statement_evidence("balance", financials.balance_sheets),
        *_statement_evidence("cashflow", financials.cash_flows),
        *_metric_evidence(metrics, currency),
        *_news_evidence(news_items),
        *_risk_flag_evidence(risk_flags),
    ]
    return ResearchContext(
        ticker=financials.profile.symbol,
        company_name=financials.profile.company_name,
        reported_currency=currency,
        generated_at=generated_at or datetime.now(UTC),
        financials=financials,
        metrics=metrics,
        news=news_items,
        risk_flags=risk_flags,
        evidence=evidence,
    )
