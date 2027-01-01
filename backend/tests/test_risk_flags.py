from datetime import UTC, datetime

from app.analysis.metrics import compute_metrics
from app.analysis.risk_flags import compute_risk_flags
from app.research.context import build_research_context
from app.schemas.financials import (
    BalanceSheet,
    CashFlowStatement,
    CompanyFinancials,
    CompanyProfile,
    IncomeStatement,
)
from app.schemas.news import NewsItem


def _financials(
    *,
    income: list[IncomeStatement] | None = None,
    balance: list[BalanceSheet] | None = None,
    cash: list[CashFlowStatement] | None = None,
) -> CompanyFinancials:
    return CompanyFinancials(
        profile=CompanyProfile(symbol="RISK", company_name="Risk Co"),
        income_statements=income or [],
        balance_sheets=balance or [],
        cash_flows=cash or [],
    )


def test_risk_flag_high_leverage():
    high = _financials(
        balance=[
            BalanceSheet(fiscal_year="2024", total_debt=250.0, total_stockholders_equity=100.0)
        ]
    )
    flags = compute_risk_flags(high, compute_metrics(high))
    flag = next(f for f in flags if f.code == "high_leverage")
    assert flag.severity == "high"
    assert flag.evidence_id == "risk_flag:high_leverage:2024"
    assert flag.evidence_ids == ["metric:debt_to_equity:2024"]

    medium = _financials(
        balance=[
            BalanceSheet(fiscal_year="2024", total_debt=160.0, total_stockholders_equity=100.0)
        ]
    )
    med_flags = compute_risk_flags(medium, compute_metrics(medium))
    assert next(f for f in med_flags if f.code == "high_leverage").severity == "medium"


def test_risk_flag_negative_fcf():
    fin = _financials(
        cash=[
            CashFlowStatement(
                fiscal_year="2024", operating_cash_flow=50.0, capital_expenditure=-80.0
            )
        ]
    )
    flags = compute_risk_flags(fin, compute_metrics(fin))
    flag = next(f for f in flags if f.code == "negative_free_cash_flow")
    assert flag.severity == "high"
    assert flag.evidence_ids == ["metric:free_cash_flow:2024"]


def test_risk_flag_low_current_ratio_and_weak_interest_coverage():
    fin = _financials(
        income=[IncomeStatement(fiscal_year="2024", operating_income=15.0, interest_expense=10.0)],
        balance=[
            BalanceSheet(
                fiscal_year="2024", total_current_assets=80.0, total_current_liabilities=100.0
            )
        ],
    )
    flags = {f.code: f for f in compute_risk_flags(fin, compute_metrics(fin))}
    assert flags["low_current_ratio"].severity == "high"
    assert flags["weak_interest_coverage"].severity == "high"


def test_risk_flag_negative_equity():
    fin = _financials(
        balance=[
            BalanceSheet(fiscal_year="2024", total_debt=100.0, total_stockholders_equity=-40.0)
        ]
    )
    flags = {f.code: f for f in compute_risk_flags(fin, compute_metrics(fin))}
    assert flags["negative_equity"].severity == "high"
    assert "high_leverage" not in flags  # D/E is unavailable when equity is negative


def test_risk_flag_declining_revenue_and_margin_compression_and_loss():
    fin = _financials(
        income=[
            IncomeStatement(
                fiscal_year="2024", revenue=800.0, operating_income=40.0, net_income=-20.0
            ),
            IncomeStatement(
                fiscal_year="2023", revenue=1000.0, operating_income=150.0, net_income=100.0
            ),
        ]
    )
    flags = {f.code: f for f in compute_risk_flags(fin, compute_metrics(fin))}
    assert flags["declining_revenue"].severity == "high"  # -20%
    assert flags["margin_compression"].severity == "high"  # 15% -> 5% (-10pp)
    assert flags["negative_net_margin"].severity == "high"


def test_risk_flags_skip_missing_metrics():
    # Minimal statement with None values across every numeric field -> zero flags, no crash.
    fin = _financials(
        income=[IncomeStatement(fiscal_year="2024")],
        balance=[BalanceSheet(fiscal_year="2024")],
        cash=[CashFlowStatement(fiscal_year="2024")],
    )
    assert compute_risk_flags(fin, compute_metrics(fin)) == []
    assert compute_risk_flags(_financials(), []) == []


def test_healthy_synthetic_company_triggers_no_flags(synthetic_financials):
    metrics = compute_metrics(synthetic_financials)
    assert compute_risk_flags(synthetic_financials, metrics) == []


def test_context_includes_news_and_risk_flag_evidence_ids():
    fin = _financials(
        balance=[
            BalanceSheet(fiscal_year="2024", total_debt=250.0, total_stockholders_equity=100.0)
        ]
    )
    news = [
        NewsItem(
            evidence_id="news:900001",
            article_id=900001,
            headline="Headline",
            source="Wire",
            url="https://example.com/1",
            published_at=datetime(2024, 12, 15, tzinfo=UTC),
            summary="Summary",
        )
    ]
    ctx = build_research_context(fin, news=news)
    ev = ctx.evidence_by_id()
    assert "news:900001" in ev
    assert ev["news:900001"].url == "https://example.com/1"
    assert "risk_flag:high_leverage:2024" in ev
    assert ev["risk_flag:high_leverage:2024"].derived_from == ["metric:debt_to_equity:2024"]
