"""Pydantic models for company financial data and Python-computed metrics.

Provider models mirror FMP `/stable` responses: camelCase keys in the JSON are read into
snake_case fields here. Only fields shown in FMP's documentation are modeled (checked
2026-12-26). Every field is optional, so a missing value becomes `None` instead of an error.
TODO verify field names against a live response with `pytest -m live`.
"""

from typing import Literal

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

# Letters, digits, dot, and dash (e.g. BRK.B), 1-10 characters.
TICKER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,9}$"

StatementKind = Literal["income", "balance", "cashflow"]
MetricUnit = Literal["fraction", "currency", "multiple"]


class ProviderModel(BaseModel):
    """Reads camelCase provider JSON; also accepts snake_case names (handy in tests)."""

    model_config = ConfigDict(
        alias_generator=AliasGenerator(validation_alias=to_camel),
        validate_by_name=True,
        validate_by_alias=True,
        extra="ignore",
    )


class CompanyProfile(ProviderModel):
    symbol: str
    company_name: str | None = None
    currency: str | None = None
    exchange: str | None = None
    exchange_full_name: str | None = None
    industry: str | None = None
    sector: str | None = None
    country: str | None = None
    description: str | None = None
    website: str | None = None
    ceo: str | None = None
    cik: str | None = None
    market_cap: float | None = None
    is_etf: bool | None = None
    is_actively_trading: bool | None = None


class SymbolSearchResult(ProviderModel):
    symbol: str
    name: str | None = None
    currency: str | None = None
    exchange: str | None = None
    exchange_full_name: str | None = None


class FinancialStatement(ProviderModel):
    """Fields shared by all annual statements."""

    symbol: str | None = None
    date: str | None = None
    # FMP docs show `fiscalYear`; one example showed `calendarYear`. Accept both.
    fiscal_year: str | None = Field(
        default=None,
        validation_alias=AliasChoices("fiscalYear", "calendarYear", "fiscal_year"),
    )
    period: str | None = None
    reported_currency: str | None = None
    filing_date: str | None = None

    @field_validator("fiscal_year", mode="before")
    @classmethod
    def _year_as_text(cls, value: object) -> object:
        return str(value) if isinstance(value, int) else value


class IncomeStatement(FinancialStatement):
    revenue: float | None = None
    cost_of_revenue: float | None = None
    gross_profit: float | None = None
    research_and_development_expenses: float | None = None
    operating_expenses: float | None = None
    operating_income: float | None = None
    interest_expense: float | None = None
    ebitda: float | None = None
    income_before_tax: float | None = None
    income_tax_expense: float | None = None
    net_income: float | None = None
    eps: float | None = None
    eps_diluted: float | None = None


class BalanceSheet(FinancialStatement):
    cash_and_cash_equivalents: float | None = None
    total_current_assets: float | None = None
    total_assets: float | None = None
    total_current_liabilities: float | None = None
    total_liabilities: float | None = None
    short_term_debt: float | None = None
    long_term_debt: float | None = None
    total_debt: float | None = None
    net_debt: float | None = None
    total_stockholders_equity: float | None = None
    total_equity: float | None = None


class CashFlowStatement(FinancialStatement):
    operating_cash_flow: float | None = None
    # FMP reports capital expenditure as a negative number (cash outflow).
    capital_expenditure: float | None = None
    free_cash_flow: float | None = None
    stock_based_compensation: float | None = None
    dividends_paid: float | None = None


class CompanyFinancials(BaseModel):
    """Profile plus annual statements, each list sorted newest fiscal year first."""

    profile: CompanyProfile
    income_statements: list[IncomeStatement] = Field(default_factory=list)
    balance_sheets: list[BalanceSheet] = Field(default_factory=list)
    cash_flows: list[CashFlowStatement] = Field(default_factory=list)


class MetricInput(BaseModel):
    """One statement value used by a metric formula."""

    statement: StatementKind
    field_name: str
    fiscal_year: str
    value: float | None


class MetricValue(BaseModel):
    """A metric computed in Python. `value` is None when it cannot be computed honestly."""

    name: str
    fiscal_year: str
    value: float | None
    unit: MetricUnit
    formula: str
    inputs: list[MetricInput]
    unavailable_reason: str | None = None
