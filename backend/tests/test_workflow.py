import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.data.finnhub_client import COMPANY_NEWS_ENDPOINT, FinnhubClient
from app.data.fmp_client import FMPClient
from app.llm.base import LLMUpstreamError
from app.llm.fake import FakeLLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.schemas.agents import (
    Claim,
    FinancialAnalysis,
    MarketDevelopment,
    MarketIntelligence,
    RiskAnalysis,
    RiskItem,
)
from app.schemas.report import (
    CriticOutput,
    DebateArgument,
    DebateCase,
    DebateConclusion,
    QualitativeVerdictItem,
)
from app.workflow.graph import run_research_workflow
from app.workflow.nodes import NODE_ORDER, WorkflowDependencies

NEWS_FIXTURE = Path(__file__).parent / "fixtures" / "finnhub" / "company_news.json"


def _mock_finnhub_ok(fmp_mock):
    return fmp_mock.get(host="finnhub.io", path=f"/api/v1/{COMPANY_NEWS_ENDPOINT}").mock(
        return_value=httpx.Response(200, json=json.loads(NEWS_FIXTURE.read_text(encoding="utf-8")))
    )


def _scripted_outputs(*, wrong_bull_number: bool = False):
    financial = FinancialAnalysis(
        summary="Strong margins and free cash flow.",
        revenue="Revenue reached 1.2B USD (+20% YoY).",
        profitability="Gross margin was 40%.",
        cash_flow="FCF reached 210M USD.",
        debt="Debt-to-equity stood at 0.50x.",
        claims=[
            Claim(
                text="FY2024 gross margin was 40%.",
                claim_type="numeric",
                value=0.40,
                metric="gross_margin",
                fiscal_year="2024",
                evidence_ids=["metric:gross_margin:2024"],
            )
        ],
    )
    market = MarketIntelligence(
        summary="Recent news covers cloud product expansion and regulatory review.",
        themes=["Cloud launch", "European expansion"],
        developments=[
            MarketDevelopment(
                title="Cloud analytics launch",
                summary="Launched enterprise cloud analytics suite.",
                sentiment="positive",
                evidence_ids=["news:900001"],
            )
        ],
        claims=[
            Claim(
                text="Synthetic Test Co launched a cloud analytics suite.",
                claim_type="qualitative",
                evidence_ids=["news:900001"],
            )
        ],
        news_coverage_note="3 deduplicated articles.",
    )
    risk = RiskAnalysis(
        summary="No financial risk flags; regulatory monitoring noted.",
        overall_risk_level="low",
        risks=[
            RiskItem(
                category="business",
                severity="medium",
                title="Regulatory pricing inquiry",
                description="Regulators opened an informational review.",
                evidence_ids=["news:900004"],
            )
        ],
        claims=[
            Claim(
                text="Regulators opened an informational software pricing review.",
                claim_type="qualitative",
                evidence_ids=["news:900004"],
            )
        ],
        methodology_note="Heuristic thresholds vary by sector.",
    )
    bull = DebateCase(
        stance="bull",
        thesis="Strong top-line growth and FCF generation.",
        arguments=[
            DebateArgument(
                title="20% revenue growth",
                rationale="FY2024 revenue grew 20% YoY.",
                evidence_ids=["metric:revenue_growth_yoy:2024"],
            )
        ],
        key_counter_risks=["Regulatory review"],
        claims=[
            Claim(
                text="FY2024 revenue growth was 95%."
                if wrong_bull_number
                else "FY2024 revenue growth was 20%.",
                claim_type="numeric",
                value=0.95 if wrong_bull_number else 0.20,
                metric="revenue_growth_yoy",
                fiscal_year="2024",
                evidence_ids=["metric:revenue_growth_yoy:2024"],
            )
        ],
    )
    bear = DebateCase(
        stance="bear",
        thesis="Leverage and regulatory overhang merit caution.",
        arguments=[
            DebateArgument(
                title="Debt-to-equity at 0.50x",
                rationale="Company carries 400M USD in total debt.",
                evidence_ids=["metric:debt_to_equity:2024", "fmp:balance:2024:total_debt"],
            )
        ],
        key_counter_risks=["High cash conversion"],
        claims=[
            Claim(
                text="FY2024 debt-to-equity was 0.50x.",
                claim_type="numeric",
                value=0.50,
                metric="debt_to_equity",
                fiscal_year="2024",
                evidence_ids=["metric:debt_to_equity:2024"],
            )
        ],
    )
    critic = CriticOutput(
        qualitative_verdicts=[
            QualitativeVerdictItem(
                claim_index=1, verdict="supported", reason="Confirmed by news:900001."
            ),
            QualitativeVerdictItem(
                claim_index=2, verdict="supported", reason="Confirmed by news:900004."
            ),
        ],
        debate_conclusion=DebateConclusion(
            summary=(
                "Growth and margins support the bull case; regulatory review is the main caution."
            ),
            key_tensions=["Growth momentum vs regulatory uncertainty"],
            bull_strength="Backed by 20% growth and 40% gross margin.",
            bear_strength="Grounded in regulatory inquiry and debt balance.",
            evidence_balance_note="Full statements and recent news were available.",
        ),
    )
    return [financial, market, risk, bull, bear, critic]


@pytest.mark.anyio
async def test_graph_runs_end_to_end_with_fake_llm(make_fmp_client, synthetic_fmp_routes, fmp_mock):
    _mock_finnhub_ok(fmp_mock)
    llm = FakeLLMProvider(_scripted_outputs())
    async with make_fmp_client() as fmp, FinnhubClient("test-finnhub-key") as finnhub:
        deps = WorkflowDependencies(fmp_client=fmp, finnhub_client=finnhub, llm_provider=llm)
        state = await run_research_workflow("tstc", deps)

    report = state["report"]
    assert report is not None
    assert report.ticker == "TSTC"
    assert report.partial is False
    assert report.errors == []
    assert report.bull_case is not None and report.bull_case.stance == "bull"
    assert report.bear_case is not None and report.bear_case.stance == "bear"
    assert report.debate_conclusion is not None
    assert report.verification_summary.total_claims == 5
    assert report.verification_summary.supported == 5
    assert report.verification_summary.unsupported == 0
    assert report.verification_summary.citation_validity_rate == pytest.approx(1.0)
    assert report.verification_summary.numeric_accuracy_rate == pytest.approx(1.0)
    assert len(report.sources) >= 5
    assert len(llm.calls) == 6


@pytest.mark.anyio
async def test_graph_node_order_and_events(make_fmp_client, synthetic_fmp_routes, fmp_mock):
    _mock_finnhub_ok(fmp_mock)
    streamed = []
    llm = FakeLLMProvider(_scripted_outputs())
    async with make_fmp_client() as fmp, FinnhubClient("test-finnhub-key") as finnhub:
        deps = WorkflowDependencies(
            fmp_client=fmp,
            finnhub_client=finnhub,
            llm_provider=llm,
            on_event=streamed.append,
        )
        state = await run_research_workflow("TSTC", deps)

    assert tuple(e.node for e in state["events"]) == NODE_ORDER
    assert all(e.status == "completed" and e.ended_at is not None for e in state["events"])
    assert any(e.status == "started" for e in streamed)


@pytest.mark.anyio
async def test_finnhub_failure_yields_partial_report_with_error(
    make_fmp_client, synthetic_fmp_routes, fmp_mock
):
    fmp_mock.get(host="finnhub.io", path=f"/api/v1/{COMPANY_NEWS_ENDPOINT}").mock(
        return_value=httpx.Response(503)
    )
    financial, _market, risk, bull, bear, critic = _scripted_outputs()
    # With no news, market_intelligence returns empty without calling the LLM -> 5 LLM calls.
    risk_no_news = RiskAnalysis(
        summary="No financial risk flags; sector competition baseline.",
        overall_risk_level="low",
        risks=[
            RiskItem(
                category="market",
                severity="low",
                title="Sector competition",
                description="Competitive technology sector.",
                evidence_ids=["fmp:profile:sector"],
            )
        ],
        claims=[],
        methodology_note="Heuristic thresholds vary by sector.",
    )
    llm = FakeLLMProvider([financial, risk_no_news, bull, bear, critic])
    async with make_fmp_client() as fmp, FinnhubClient("test-key", max_retries=0) as finnhub:
        deps = WorkflowDependencies(fmp_client=fmp, finnhub_client=finnhub, llm_provider=llm)
        state = await run_research_workflow("TSTC", deps)

    report = state["report"]
    assert report is not None
    assert report.partial is True
    assert any(e.node == "fetch_data" and "News unavailable" in e.message for e in report.errors)
    assert report.findings.market is not None
    assert report.findings.market.developments == []
    assert report.bull_case is not None and report.bear_case is not None
    assert len(llm.calls) == 5


@pytest.mark.anyio
async def test_node_failure_yields_partial_report(make_fmp_client, synthetic_fmp_routes, fmp_mock):
    _mock_finnhub_ok(fmp_mock)
    financial, market, _risk, bull, bear, critic = _scripted_outputs()
    # Simulate Risk Analyst failing while all other agents succeed.
    llm = FakeLLMProvider(
        [financial, market, LLMUpstreamError("Gemini", "risk timeout"), bull, bear, critic]
    )
    async with make_fmp_client() as fmp, FinnhubClient("test-key") as finnhub:
        deps = WorkflowDependencies(fmp_client=fmp, finnhub_client=finnhub, llm_provider=llm)
        state = await run_research_workflow("TSTC", deps)

    report = state["report"]
    assert report is not None
    assert report.partial is True
    assert any(e.node == "risk_analyst" for e in report.errors)
    assert any(e.node == "risk_analyst" and e.status == "failed" for e in state["events"])
    assert report.findings.financial is not None
    assert report.bull_case is not None and report.bear_case is not None


@pytest.mark.anyio
async def test_injected_wrong_numeric_claim_marked_unsupported_in_workflow(
    make_fmp_client, synthetic_fmp_routes, fmp_mock
):
    _mock_finnhub_ok(fmp_mock)
    llm = FakeLLMProvider(_scripted_outputs(wrong_bull_number=True))
    async with make_fmp_client() as fmp, FinnhubClient("test-key") as finnhub:
        deps = WorkflowDependencies(fmp_client=fmp, finnhub_client=finnhub, llm_provider=llm)
        state = await run_research_workflow("TSTC", deps)

    summary = state["report"].verification_summary
    bull_verdicts = [v for v in summary.verdicts if v.agent == "bull"]
    assert len(bull_verdicts) == 1
    assert bull_verdicts[0].verdict == "unsupported"
    assert bull_verdicts[0].check_method == "deterministic"
    assert summary.unsupported == 1


@pytest.mark.live
@pytest.mark.anyio
async def test_workflow_live_aapl():
    """Full end-to-end live LangGraph workflow test on AAPL."""
    settings = Settings()
    for name in ("fmp_api_key", "gemini_api_key"):
        val = getattr(settings, name)
        if not val or not val.get_secret_value().strip():
            pytest.skip(f"{name.upper()} not set")

    finnhub = (
        FinnhubClient.from_settings(settings)
        if settings.finnhub_api_key and settings.finnhub_api_key.get_secret_value().strip()
        else None
    )
    async with (
        FMPClient.from_settings(settings) as fmp,
        GeminiLLMProvider.from_settings(settings) as llm,
    ):
        try:
            deps = WorkflowDependencies(
                fmp_client=fmp,
                finnhub_client=finnhub,
                llm_provider=llm,
                statement_years=settings.fmp_statement_years,
                news_days=settings.finnhub_news_days,
                news_limit=settings.finnhub_news_limit,
            )
            state = await run_research_workflow("AAPL", deps)
        finally:
            if finnhub is not None:
                await finnhub.aclose()

    report = state["report"]
    assert report is not None
    assert report.ticker == "AAPL"
    assert report.bull_case is not None
    assert report.bear_case is not None
    assert report.verification_summary.total_claims > 0
    assert len(report.sources) > 0
