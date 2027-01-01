"""Deterministic financial metrics computed from annual statements.

Plain Python formulas, no LLM. If a metric's inputs are missing, or its denominator is zero
or negative (so the ratio means nothing), it is returned with `value=None` and an
`unavailable_reason`. No number is ever guessed.
Ratios are fractions (0.25 means 25%). Currency amounts are in the statement's reported currency.
"""

import logging
from collections.abc import Sequence
from typing import TypeVar

from app.schemas.financials import (
    BalanceSheet,
    CashFlowStatement,
    CompanyFinancials,
    FinancialStatement,
    IncomeStatement,
    MetricInput,
    MetricUnit,
    MetricValue,
    StatementKind,
)

logger = logging.getLogger(__name__)

METRIC_LABELS: dict[str, str] = {
    "revenue_growth_yoy": "Revenue growth (YoY)",
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
    "net_margin": "Net margin",
    "operating_cash_flow": "Operating cash flow",
    "free_cash_flow": "Free cash flow",
    "fcf_margin": "Free cash flow margin",
    "debt_to_equity": "Debt to equity",
    "current_ratio": "Current ratio",
    "interest_coverage": "Interest coverage",
    "return_on_equity": "Return on equity",
}

StatementT = TypeVar("StatementT", bound=FinancialStatement)


def index_by_fiscal_year(statements: Sequence[StatementT]) -> dict[str, StatementT]:
    """Map fiscal year to statement. Skips rows without a fiscal year; keeps the first duplicate."""
    indexed: dict[str, StatementT] = {}
    for statement in statements:
        kind = type(statement).__name__
        if statement.fiscal_year is None:
            logger.warning("Skipping %s without a fiscal year (date=%s)", kind, statement.date)
        elif statement.fiscal_year in indexed:
            logger.warning("Duplicate %s for FY%s; keeping the first", kind, statement.fiscal_year)
        else:
            indexed[statement.fiscal_year] = statement
    return indexed


def fiscal_year_sort_key(fiscal_year: str) -> tuple[int, str]:
    return (int(fiscal_year) if fiscal_year.isdigit() else -1, fiscal_year)


def prior_fiscal_year(fiscal_year: str) -> str | None:
    return str(int(fiscal_year) - 1) if fiscal_year.isdigit() else None


def _input(
    statement: StatementKind,
    fiscal_year: str,
    row: FinancialStatement | None,
    field_name: str,
) -> MetricInput:
    value = getattr(row, field_name) if row is not None else None
    return MetricInput(
        statement=statement, field_name=field_name, fiscal_year=fiscal_year, value=value
    )


def _label(item: MetricInput) -> str:
    return f"{item.statement}.{item.field_name} (FY{item.fiscal_year})"


def _missing_reason(inputs: list[MetricInput]) -> str | None:
    missing = [_label(item) for item in inputs if item.value is None]
    return f"missing input: {', '.join(missing)}" if missing else None


def _divide(
    numerator: float, denominator: MetricInput, *, absolute: bool = False
) -> tuple[float | None, str | None]:
    """Divide by a denominator that must be positive for the ratio to mean anything."""
    assert denominator.value is not None
    value = abs(denominator.value) if absolute else denominator.value
    if value == 0:
        return None, f"{_label(denominator)} is zero"
    if value < 0:
        return None, f"{_label(denominator)} is negative; ratio not meaningful"
    return numerator / value, None


def _metric(
    name: str,
    fiscal_year: str,
    unit: MetricUnit,
    formula: str,
    inputs: list[MetricInput],
    value: float | None,
    reason: str | None,
) -> MetricValue:
    return MetricValue(
        name=name,
        fiscal_year=fiscal_year,
        value=value,
        unit=unit,
        formula=formula,
        inputs=inputs,
        unavailable_reason=reason,
    )


def _ratio(
    name: str,
    fiscal_year: str,
    formula: str,
    numerator: MetricInput,
    denominator: MetricInput,
    *,
    unit: MetricUnit = "fraction",
    absolute: bool = False,
) -> MetricValue:
    inputs = [numerator, denominator]
    value, reason = None, _missing_reason(inputs)
    if reason is None:
        assert numerator.value is not None
        value, reason = _divide(numerator.value, denominator, absolute=absolute)
    return _metric(name, fiscal_year, unit, formula, inputs, value, reason)


def revenue_growth(
    fiscal_year: str, income: IncomeStatement | None, prior_income: IncomeStatement | None
) -> MetricValue:
    name, unit = "revenue_growth_yoy", "fraction"
    formula = "(revenue - prior_year_revenue) / prior_year_revenue"
    current = _input("income", fiscal_year, income, "revenue")
    prior_year = prior_fiscal_year(fiscal_year)
    if prior_year is None or prior_income is None:
        reason = "prior-year income statement unavailable"
        return _metric(name, fiscal_year, unit, formula, [current], None, reason)

    prior = _input("income", prior_year, prior_income, "revenue")
    inputs = [current, prior]
    value, reason = None, _missing_reason(inputs)
    if reason is None:
        assert current.value is not None and prior.value is not None
        value, reason = _divide(current.value - prior.value, prior)
    return _metric(name, fiscal_year, unit, formula, inputs, value, reason)


def gross_margin(fiscal_year: str, income: IncomeStatement | None) -> MetricValue:
    return _ratio(
        "gross_margin",
        fiscal_year,
        "gross_profit / revenue",
        _input("income", fiscal_year, income, "gross_profit"),
        _input("income", fiscal_year, income, "revenue"),
    )


def operating_margin(fiscal_year: str, income: IncomeStatement | None) -> MetricValue:
    return _ratio(
        "operating_margin",
        fiscal_year,
        "operating_income / revenue",
        _input("income", fiscal_year, income, "operating_income"),
        _input("income", fiscal_year, income, "revenue"),
    )


def net_margin(fiscal_year: str, income: IncomeStatement | None) -> MetricValue:
    return _ratio(
        "net_margin",
        fiscal_year,
        "net_income / revenue",
        _input("income", fiscal_year, income, "net_income"),
        _input("income", fiscal_year, income, "revenue"),
    )


def operating_cash_flow(fiscal_year: str, cash_flow: CashFlowStatement | None) -> MetricValue:
    ocf = _input("cashflow", fiscal_year, cash_flow, "operating_cash_flow")
    return _metric(
        "operating_cash_flow",
        fiscal_year,
        "currency",
        "operating_cash_flow",
        [ocf],
        ocf.value,
        _missing_reason([ocf]),
    )


def _free_cash_flow_parts(
    fiscal_year: str, cash_flow: CashFlowStatement | None
) -> tuple[list[MetricInput], float | None, str | None]:
    ocf = _input("cashflow", fiscal_year, cash_flow, "operating_cash_flow")
    capex = _input("cashflow", fiscal_year, cash_flow, "capital_expenditure")
    inputs = [ocf, capex]
    reason = _missing_reason(inputs)
    if reason is not None:
        return inputs, None, reason
    assert ocf.value is not None and capex.value is not None
    # Capex is an outflow; FMP reports it as negative. abs() keeps the formula sign-safe.
    return inputs, ocf.value - abs(capex.value), None


FREE_CASH_FLOW_FORMULA = "operating_cash_flow - |capital_expenditure|"


def free_cash_flow(fiscal_year: str, cash_flow: CashFlowStatement | None) -> MetricValue:
    inputs, value, reason = _free_cash_flow_parts(fiscal_year, cash_flow)
    return _metric(
        "free_cash_flow", fiscal_year, "currency", FREE_CASH_FLOW_FORMULA, inputs, value, reason
    )


def fcf_margin(
    fiscal_year: str, cash_flow: CashFlowStatement | None, income: IncomeStatement | None
) -> MetricValue:
    fcf_inputs, fcf, fcf_reason = _free_cash_flow_parts(fiscal_year, cash_flow)
    revenue = _input("income", fiscal_year, income, "revenue")
    inputs = [*fcf_inputs, revenue]
    value, reason = None, fcf_reason or _missing_reason([revenue])
    if reason is None:
        assert fcf is not None
        value, reason = _divide(fcf, revenue)
    formula = f"({FREE_CASH_FLOW_FORMULA}) / revenue"
    return _metric("fcf_margin", fiscal_year, "fraction", formula, inputs, value, reason)


def debt_to_equity(fiscal_year: str, balance: BalanceSheet | None) -> MetricValue:
    return _ratio(
        "debt_to_equity",
        fiscal_year,
        "total_debt / total_stockholders_equity",
        _input("balance", fiscal_year, balance, "total_debt"),
        _input("balance", fiscal_year, balance, "total_stockholders_equity"),
        unit="multiple",
    )


def current_ratio(fiscal_year: str, balance: BalanceSheet | None) -> MetricValue:
    return _ratio(
        "current_ratio",
        fiscal_year,
        "total_current_assets / total_current_liabilities",
        _input("balance", fiscal_year, balance, "total_current_assets"),
        _input("balance", fiscal_year, balance, "total_current_liabilities"),
        unit="multiple",
    )


def interest_coverage(fiscal_year: str, income: IncomeStatement | None) -> MetricValue:
    return _ratio(
        "interest_coverage",
        fiscal_year,
        "operating_income / |interest_expense|",
        _input("income", fiscal_year, income, "operating_income"),
        _input("income", fiscal_year, income, "interest_expense"),
        unit="multiple",
        absolute=True,
    )


def return_on_equity(
    fiscal_year: str, income: IncomeStatement | None, balance: BalanceSheet | None
) -> MetricValue:
    return _ratio(
        "return_on_equity",
        fiscal_year,
        "net_income / total_stockholders_equity (end of year)",
        _input("income", fiscal_year, income, "net_income"),
        _input("balance", fiscal_year, balance, "total_stockholders_equity"),
    )


def compute_metrics(financials: CompanyFinancials) -> list[MetricValue]:
    """All metrics for every fiscal year present, newest year first, in METRIC_LABELS order."""
    income = index_by_fiscal_year(financials.income_statements)
    balance = index_by_fiscal_year(financials.balance_sheets)
    cash = index_by_fiscal_year(financials.cash_flows)
    years = sorted(set(income) | set(balance) | set(cash), key=fiscal_year_sort_key, reverse=True)

    results: list[MetricValue] = []
    for fy in years:
        inc, bal, cf = income.get(fy), balance.get(fy), cash.get(fy)
        prior_year = prior_fiscal_year(fy)
        prior_inc = income.get(prior_year) if prior_year is not None else None
        results.extend(
            [
                revenue_growth(fy, inc, prior_inc),
                gross_margin(fy, inc),
                operating_margin(fy, inc),
                net_margin(fy, inc),
                operating_cash_flow(fy, cf),
                free_cash_flow(fy, cf),
                fcf_margin(fy, cf, inc),
                debt_to_equity(fy, bal),
                current_ratio(fy, bal),
                interest_coverage(fy, inc),
                return_on_equity(fy, inc, bal),
            ]
        )
    return results
