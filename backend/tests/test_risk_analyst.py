import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.errors import AgentError
from app.agents.risk_analyst import find_unbacked_high_financial_risks, run_risk_analyst
from app.api.analysis import get_finnhub_client, get_llm_provider
from app.api.companies import get_fmp_client
from app.config import Settings
from app.data.finnhub_client import COMPANY_NEWS_ENDPOINT, FinnhubClient
from app.data.fmp_client import FMPClient
from app.llm.fake import FakeLLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.main import create_app
from app.research.context import ResearchContext, build_research_context
from app.schemas.agents import Claim, RiskAnalysis, RiskItem
from app.schemas.financials import (
    BalanceSheet,
    CashFlowStatement,
    CompanyFinancials,
    CompanyProfile,
    IncomeStatement,
)
from app.schemas.news import normalize_and_dedupe_news

NEWS_FIXTURE = Path(__file__).parent / "fixtures" / "finnhub" / "company_news.json"


def _flagged_context() -> ResearchContext:
    financials = CompanyFinancials(
        profile=CompanyProfile(
            symbol="TSTC", company_name="Synthetic Test Co", sector="Technology", country="US"
        ),
        income_statements=[
            IncomeStatement(
                fiscal_year="2024",
                reported_currency="USD",
                revenue=1000.0,
                operating_income=50.0,
                interest_expense=40.0,
                net_income=5.0,
            )
        ],
        balance_sheets=[
            BalanceSheet(
                fiscal_year="2024",
                reported_currency="USD",
                total_debt=250.0,
                total_stockholders_equity=100.0,
                total_current_assets=90.0,
                total_current_liabilities=100.0,
            )
        ],
        cash_flows=[
            CashFlowStatement(
                fiscal_year="2024",
                reported_currency="USD",
                operating_cash_flow=20.0,
                capital_expenditure=-50.0,
            )
        ],
    )
    news = normalize_and_dedupe_news(json.loads(NEWS_FIXTURE.read_text(encoding="utf-8")))
    return build_research_context(financials, news=news)


def _valid_risk_analysis() -> RiskAnalysis:
    return RiskAnalysis(
        summary="Elevated leverage, negative FCF, and regulatory inquiry pose notable risks.",
        overall_risk_level="high",
        risks=[
            RiskItem(
                category="financial",
                severity="high",
                title="High leverage",
                description="FY2024 debt-to-equity reached 2.50x.",
                backed_by_flag="high_leverage",
                evidence_ids=["risk_flag:high_leverage:2024", "metric:debt_to_equity:2024"],
            ),
            RiskItem(
                category="business",
                severity="medium",
                title="Regulatory pricing inquiry",
                description="Industry regulators opened an informational pricing review.",
                evidence_ids=["news:900004"],
            ),
        ],
        claims=[
            Claim(
                text="FY2024 debt-to-equity was 2.50x.",
                claim_type="numeric",
                value=2.5,
                metric="debt_to_equity",
                fiscal_year="2024",
                evidence_ids=["metric:debt_to_equity:2024"],
            )
        ],
        methodology_note=(
            "Financial risk flags use general heuristic thresholds that vary by sector and "
            "are for educational screening only."
        ),
    )


def _unbacked_high_financial_risk() -> RiskAnalysis:
    return RiskAnalysis(
        summary="Invented high financial risk.",
        overall_risk_level="high",
        risks=[
            RiskItem(
                category="financial",
                severity="high",
                title="Unbacked balance sheet concern",
                description="Claimed high financial risk without any Python risk flag.",
                evidence_ids=["metric:debt_to_equity:2024"],
            )
        ],
        claims=[],
        methodology_note="Heuristic thresholds vary by sector.",
    )


@pytest.mark.anyio
async def test_risk_agent_valid_schema_with_fake_llm():
    ctx = _flagged_context()
    llm = FakeLLMProvider([_valid_risk_analysis()])
    analysis, evidence_check = await run_risk_analyst(ctx, llm)

    assert isinstance(analysis, RiskAnalysis)
    assert len(analysis.risks) == 2
    assert evidence_check.all_resolved is True
    assert find_unbacked_high_financial_risks(analysis.risks, ctx) == []
    assert "[risk_flag:high_leverage:2024]" in llm.calls[0].prompt
    assert "[news:900004]" in llm.calls[0].prompt


@pytest.mark.anyio
async def test_risk_agent_retries_unbacked_high_financial_risk_and_recovers():
    ctx = _flagged_context()
    llm = FakeLLMProvider([_unbacked_high_financial_risk(), _valid_risk_analysis()])
    analysis, evidence_check = await run_risk_analyst(ctx, llm, max_validation_retries=1)

    assert isinstance(analysis, RiskAnalysis)
    assert evidence_check.all_resolved is True
    assert len(llm.calls) == 2
    assert "CORRECTION:" in llm.calls[1].prompt


@pytest.mark.anyio
async def test_risk_agent_errors_when_high_financial_risk_stays_unbacked(synthetic_financials):
    # Healthy synthetic company has ZERO Python risk flags -> any high financial risk is unbacked.
    ctx = build_research_context(synthetic_financials, news=[])
    llm = FakeLLMProvider([_unbacked_high_financial_risk(), _unbacked_high_financial_risk()])
    with pytest.raises(AgentError, match="not backed by a Python flag"):
        await run_risk_analyst(ctx, llm, max_validation_retries=1)
    assert len(llm.calls) == 2


@pytest.mark.anyio
async def test_risk_agent_no_news_and_no_flags_still_works(synthetic_financials):
    ctx = build_research_context(synthetic_financials, news=[])
    clean_output = RiskAnalysis(
        summary=(
            "No automated financial risk flags triggered; sector competition remains "
            "a baseline risk."
        ),
        overall_risk_level="low",
        risks=[
            RiskItem(
                category="market",
                severity="low",
                title="Technology sector competition",
                description=(
                    "Operating in the Technology sector entails ongoing product competition."
                ),
                evidence_ids=["fmp:profile:sector"],
            )
        ],
        claims=[],
        methodology_note="Heuristic thresholds vary by sector and are not investment advice.",
    )
    llm = FakeLLMProvider([clean_output])
    analysis, evidence_check = await run_risk_analyst(ctx, llm)
    assert analysis.overall_risk_level == "low"
    assert evidence_check.all_resolved is True
    assert "no recent news articles available" in llm.calls[0].prompt


def test_risk_endpoint_returns_response(
    make_settings, make_fmp_client, tmp_path, synthetic_fmp_routes, fmp_mock
):
    fmp_mock.get(host="finnhub.io", path=f"/api/v1/{COMPANY_NEWS_ENDPOINT}").mock(
        return_value=httpx.Response(200, json=json.loads(NEWS_FIXTURE.read_text(encoding="utf-8")))
    )
    app = create_app(make_settings())

    async def _fmp():
        client = make_fmp_client(cache_dir=tmp_path / "fmp")
        try:
            yield client
        finally:
            await client.aclose()

    async def _finnhub():
        client = FinnhubClient("test-finnhub-key")
        try:
            yield client
        finally:
            await client.aclose()

    low_risk = RiskAnalysis(
        summary="Healthy balance sheet with regulatory monitoring noted in recent news.",
        overall_risk_level="low",
        risks=[
            RiskItem(
                category="business",
                severity="medium",
                title="Regulatory inquiry",
                description="Informational regulatory review of enterprise software pricing.",
                evidence_ids=["news:900004"],
            )
        ],
        claims=[],
        methodology_note="Heuristic thresholds vary by sector.",
    )

    async def _llm():
        yield FakeLLMProvider([low_risk])

    app.dependency_overrides[get_fmp_client] = _fmp
    app.dependency_overrides[get_finnhub_client] = _finnhub
    app.dependency_overrides[get_llm_provider] = _llm

    with TestClient(app) as api:
        response = api.post("/api/analysis/risk/TSTC")

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "TSTC"
    assert body["risk_flags"] == []
    assert body["evidence_check"]["all_resolved"] is True
    assert body["cited_evidence"][0]["id"] == "news:900004"


@pytest.mark.live
@pytest.mark.anyio
async def test_risk_analyst_live_aapl():
    """End-to-end live Risk Analyst check on AAPL."""
    settings = Settings()
    for name in ("fmp_api_key", "finnhub_api_key", "gemini_api_key"):
        val = getattr(settings, name)
        if not val or not val.get_secret_value().strip():
            pytest.skip(f"{name.upper()} not set")

    async with FMPClient.from_settings(settings) as fmp:
        financials = await fmp.get_company_financials("AAPL", years=settings.fmp_statement_years)
    async with FinnhubClient.from_settings(settings) as finnhub:
        news = await finnhub.get_company_news(
            "AAPL", days=settings.finnhub_news_days, limit=settings.finnhub_news_limit
        )
    context = build_research_context(financials, news=news)

    async with GeminiLLMProvider.from_settings(settings) as llm:
        analysis, evidence_check = await run_risk_analyst(context, llm)

    assert isinstance(analysis, RiskAnalysis)
    assert evidence_check.all_resolved is True, evidence_check.unknown_evidence_ids
    assert find_unbacked_high_financial_risks(analysis.risks, context) == []
