import pytest

from app.analysis.metrics import (
    compute_metrics,
    debt_to_equity,
    fcf_margin,
    free_cash_flow,
    gross_margin,
    interest_coverage,
    revenue_growth,
)
from app.schemas.financials import (
    BalanceSheet,
    CashFlowStatement,
    CompanyFinancials,
    CompanyProfile,
    IncomeStatement,
    MetricValue,
)


def find(metrics: list[MetricValue], name: str, fiscal_year: str) -> MetricValue:
    return next(m for m in metrics if m.name == name and m.fiscal_year == fiscal_year)


def test_gross_margin_basic():
    income = IncomeStatement(fiscal_year="2024", revenue=200.0, gross_profit=50.0)
    metric = gross_margin("2024", income)
    assert metric.value == pytest.approx(0.25)
    assert metric.unit == "fraction"
    assert metric.unavailable_reason is None
    assert [i.field_name for i in metric.inputs] == ["gross_profit", "revenue"]


def test_ratio_zero_denominator_returns_none():
    income = IncomeStatement(fiscal_year="2024", revenue=0.0, gross_profit=10.0)
    metric = gross_margin("2024", income)
    assert metric.value is None
    assert "is zero" in metric.unavailable_reason


def test_missing_field_marked_unavailable():
    income = IncomeStatement(fiscal_year="2024", revenue=100.0)  # gross_profit missing
    metric = gross_margin("2024", income)
    assert metric.value is None
    assert metric.unavailable_reason == "missing input: income.gross_profit (FY2024)"


def test_missing_statement_marked_unavailable():
    metric = debt_to_equity("2024", None)
    assert metric.value is None
    assert "balance.total_debt (FY2024)" in metric.unavailable_reason


def test_revenue_growth_needs_prior_year():
    current = IncomeStatement(fiscal_year="2024", revenue=120.0)
    assert revenue_growth("2024", current, None).value is None
    assert "prior-year" in revenue_growth("2024", current, None).unavailable_reason

    prior = IncomeStatement(fiscal_year="2023", revenue=100.0)
    assert revenue_growth("2024", current, prior).value == pytest.approx(0.20)


def test_revenue_growth_negative_prior_revenue_unavailable():
    current = IncomeStatement(fiscal_year="2024", revenue=120.0)
    prior = IncomeStatement(fiscal_year="2023", revenue=-5.0)
    metric = revenue_growth("2024", current, prior)
    assert metric.value is None
    assert "negative" in metric.unavailable_reason


def test_free_cash_flow_capex_sign():
    # FMP reports capex as negative; the result must not depend on the sign convention.
    negative = CashFlowStatement(
        fiscal_year="2024", operating_cash_flow=100.0, capital_expenditure=-30.0
    )
    positive = CashFlowStatement(
        fiscal_year="2024", operating_cash_flow=100.0, capital_expenditure=30.0
    )
    assert free_cash_flow("2024", negative).value == pytest.approx(70.0)
    assert free_cash_flow("2024", positive).value == pytest.approx(70.0)
    assert free_cash_flow("2024", negative).unit == "currency"


def test_fcf_margin_requires_revenue():
    cash = CashFlowStatement(fiscal_year="2024", operating_cash_flow=100.0, capital_expenditure=-30)
    metric = fcf_margin("2024", cash, IncomeStatement(fiscal_year="2024"))
    assert metric.value is None
    assert "income.revenue" in metric.unavailable_reason


def test_debt_to_equity_negative_equity_unavailable():
    balance = BalanceSheet(fiscal_year="2024", total_debt=100.0, total_stockholders_equity=-50.0)
    metric = debt_to_equity("2024", balance)
    assert metric.value is None
    assert "negative" in metric.unavailable_reason


def test_interest_coverage_zero_interest_unavailable():
    income = IncomeStatement(fiscal_year="2024", operating_income=100.0, interest_expense=0.0)
    assert interest_coverage("2024", income).value is None


def test_interest_coverage_uses_absolute_interest():
    income = IncomeStatement(fiscal_year="2024", operating_income=100.0, interest_expense=-20.0)
    assert interest_coverage("2024", income).value == pytest.approx(5.0)


def test_fiscal_year_int_coerced_to_text():
    assert IncomeStatement.model_validate({"fiscalYear": 2024}).fiscal_year == "2024"
    assert IncomeStatement.model_validate({"calendarYear": "2023"}).fiscal_year == "2023"


def test_metrics_match_hand_calculated_fixture(synthetic_financials):
    metrics = compute_metrics(synthetic_financials)
    expected_2024 = {
        "revenue_growth_yoy": 0.20,  # (1200 - 1000) / 1000
        "gross_margin": 0.40,  # 480 / 1200
        "operating_margin": 0.20,  # 240 / 1200
        "net_margin": 176 / 1200,
        "operating_cash_flow": 300_000_000,
        "free_cash_flow": 210_000_000,  # 300 - 90
        "fcf_margin": 0.175,  # 210 / 1200
        "debt_to_equity": 0.5,  # 400 / 800
        "current_ratio": 2.0,  # 600 / 300
        "interest_coverage": 12.0,  # 240 / 20
        "return_on_equity": 0.22,  # 176 / 800
    }
    for name, value in expected_2024.items():
        assert find(metrics, name, "2024").value == pytest.approx(value), name

    assert find(metrics, "revenue_growth_yoy", "2023").value == pytest.approx(0.25)
    assert find(metrics, "debt_to_equity", "2023").value == pytest.approx(500 / 650)
    assert find(metrics, "interest_coverage", "2023").value == pytest.approx(6.0)
    assert find(metrics, "current_ratio", "2022").value == pytest.approx(1.0)
    # Oldest year has no prior year; FY2022 reports zero interest expense.
    assert find(metrics, "revenue_growth_yoy", "2022").value is None
    assert find(metrics, "interest_coverage", "2022").value is None


def test_compute_metrics_order_and_count(synthetic_financials):
    metrics = compute_metrics(synthetic_financials)
    assert len(metrics) == 3 * 11
    assert [m.fiscal_year for m in metrics[::11]] == ["2024", "2023", "2022"]


def test_compute_metrics_handles_empty_statements():
    financials = CompanyFinancials(profile=CompanyProfile(symbol="ETF1"))
    assert compute_metrics(financials) == []
