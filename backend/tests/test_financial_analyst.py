import pytest
from fastapi.testclient import TestClient

from app.agents.errors import AgentError
from app.agents.financial_analyst import (
    build_financial_analyst_prompt,
    run_financial_analyst,
)
from app.api.analysis import get_llm_provider
from app.api.companies import get_fmp_client
from app.config import Settings
from app.data.fmp_client import PROFILE_ENDPOINT, FMPClient
from app.llm.base import LLMRateLimitError, LLMUpstreamError
from app.llm.fake import FakeLLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.main import create_app
from app.research.context import ResearchContext, build_research_context
from app.schemas.agents import Claim, FinancialAnalysis
from tests.conftest import mock_fmp


def _valid_analysis(extra_claim: Claim | None = None) -> FinancialAnalysis:
    claims = [
        Claim(
            text="FY2024 revenue was 1,200,000,000 USD, up 20.0% year over year.",
            claim_type="numeric",
            value=0.20,
            metric="revenue_growth_yoy",
            fiscal_year="2024",
            evidence_ids=["fmp:income:2024:revenue", "metric:revenue_growth_yoy:2024"],
        ),
        Claim(
            text="FY2024 gross margin was 40.0% and operating margin was 20.0%.",
            claim_type="numeric",
            value=0.40,
            metric="gross_margin",
            fiscal_year="2024",
            evidence_ids=["metric:gross_margin:2024", "metric:operating_margin:2024"],
        ),
        Claim(
            text="FY2024 free cash flow was 210,000,000 USD with debt-to-equity of 0.50x.",
            claim_type="numeric",
            value=210_000_000,
            metric="free_cash_flow",
            fiscal_year="2024",
            evidence_ids=["metric:free_cash_flow:2024", "metric:debt_to_equity:2024"],
        ),
    ]
    if extra_claim is not None:
        claims.append(extra_claim)
    return FinancialAnalysis(
        summary=(
            "Synthetic Test Co delivered steady revenue growth, solid margins, and positive FCF."
        ),
        revenue="Revenue rose 20.0% YoY in FY2024 to 1.2B USD.",
        profitability="Gross margin expanded to 40.0% and ROE reached 22.0% in FY2024.",
        cash_flow="Operating cash flow of 300M USD and FCF of 210M USD (17.5% FCF margin).",
        debt="Debt-to-equity declined to 0.50x with a 2.0x current ratio and 12.0x coverage.",
        claims=claims,
    )


@pytest.fixture
def context(synthetic_financials) -> ResearchContext:
    return build_research_context(synthetic_financials)


@pytest.mark.anyio
async def test_analyst_with_fake_llm_returns_valid_schema(context):
    llm = FakeLLMProvider([_valid_analysis()])
    analysis, evidence_check = await run_financial_analyst(context, llm)

    assert isinstance(analysis, FinancialAnalysis)
    assert len(analysis.claims) == 3
    assert evidence_check.all_resolved is True
    assert evidence_check.unknown_evidence_ids == []
    assert len(llm.calls) == 1


@pytest.mark.anyio
async def test_invalid_llm_output_retries_and_succeeds(context):
    llm = FakeLLMProvider(["{not valid json", _valid_analysis()])
    analysis, evidence_check = await run_financial_analyst(context, llm)

    assert isinstance(analysis, FinancialAnalysis)
    assert evidence_check.all_resolved is True
    assert len(llm.calls) == 2
    assert "CORRECTION:" in llm.calls[1].prompt


@pytest.mark.anyio
async def test_invalid_llm_output_retries_then_errors(context):
    llm = FakeLLMProvider(["{bad json", '{"summary": "incomplete"}'])
    with pytest.raises(AgentError) as exc_info:
        await run_financial_analyst(context, llm, max_validation_retries=1)

    assert exc_info.value.agent_name == "financial_analyst"
    assert "2 attempts" in str(exc_info.value)
    assert len(llm.calls) == 2


@pytest.mark.anyio
async def test_unknown_evidence_id_flagged_by_analyst(context):
    bad_claim = Claim(
        text="Made up metric was 99%.",
        claim_type="numeric",
        value=0.99,
        metric="made_up",
        fiscal_year="2024",
        evidence_ids=["metric:made_up:2024"],
    )
    llm = FakeLLMProvider([_valid_analysis(extra_claim=bad_claim)])
    _, evidence_check = await run_financial_analyst(context, llm)

    assert evidence_check.all_resolved is False
    assert evidence_check.unknown_evidence_ids == ["metric:made_up:2024"]


@pytest.mark.anyio
async def test_prompt_includes_only_context_data(context):
    llm = FakeLLMProvider([_valid_analysis()])
    await run_financial_analyst(context, llm)

    call = llm.calls[0]
    assert call.system_instruction is not None
    assert "cite exact evidence ids" in call.system_instruction.lower()
    assert "no invented numbers" in call.system_instruction.lower()

    prompt = call.prompt
    assert prompt == build_financial_analyst_prompt(context)
    assert "TSTC" in prompt
    assert "[fmp:income:2024:revenue]" in prompt
    assert "[metric:gross_margin:2024]" in prompt
    assert "[metric:revenue_growth_yoy:2022] revenue_growth_yoy: UNAVAILABLE" in prompt
    # Guard against accidental hardcoded tickers or raw unformatted JSON blobs.
    assert "AAPL" not in prompt
    assert "NVDA" not in prompt
    assert '"income_statements"' not in prompt


@pytest.mark.anyio
async def test_analyst_propagates_rate_limit_error(context):
    llm = FakeLLMProvider([LLMRateLimitError("Gemini", "quota exceeded")])
    with pytest.raises(LLMRateLimitError):
        await run_financial_analyst(context, llm)
    assert len(llm.calls) == 1


@pytest.mark.anyio
async def test_analyst_wraps_upstream_llm_error(context):
    llm = FakeLLMProvider([LLMUpstreamError("Gemini", "service unavailable")])
    with pytest.raises(AgentError, match="service unavailable"):
        await run_financial_analyst(context, llm)
    assert len(llm.calls) == 1


# API route tests: POST /api/analysis/financial/{ticker}


def _make_api_client(make_settings, make_fmp_client, tmp_path, llm_provider: FakeLLMProvider):
    app = create_app(make_settings())

    async def _fmp():
        client = make_fmp_client(cache_dir=tmp_path / "cache")
        try:
            yield client
        finally:
            await client.aclose()

    async def _llm():
        yield llm_provider

    app.dependency_overrides[get_fmp_client] = _fmp
    app.dependency_overrides[get_llm_provider] = _llm
    return TestClient(app)


def test_financial_analysis_endpoint_returns_validated_response(
    make_settings, make_fmp_client, tmp_path, synthetic_fmp_routes
):
    llm = FakeLLMProvider([_valid_analysis()])
    with _make_api_client(make_settings, make_fmp_client, tmp_path, llm) as api:
        response = api.post("/api/analysis/financial/tstc")

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "TSTC"
    assert body["analysis"]["summary"].startswith("Synthetic Test Co")
    assert body["evidence_check"]["all_resolved"] is True
    assert len(body["cited_evidence"]) >= 5
    assert "Not financial advice" in body["disclaimer"]


def test_financial_analysis_endpoint_malformed_llm_returns_502(
    make_settings, make_fmp_client, tmp_path, synthetic_fmp_routes
):
    llm = FakeLLMProvider(["bad json", "still bad"])
    with _make_api_client(make_settings, make_fmp_client, tmp_path, llm) as api:
        response = api.post("/api/analysis/financial/TSTC")

    assert response.status_code == 502
    assert "Financial analyst failed" in response.json()["detail"]


def test_financial_analysis_endpoint_rate_limit_returns_429(
    make_settings, make_fmp_client, tmp_path, synthetic_fmp_routes
):
    llm = FakeLLMProvider([LLMRateLimitError("Gemini", "HTTP 429 rate limit")])
    with _make_api_client(make_settings, make_fmp_client, tmp_path, llm) as api:
        response = api.post("/api/analysis/financial/TSTC")

    assert response.status_code == 429
    assert "429" in response.json()["detail"]


def test_financial_analysis_endpoint_unknown_ticker_returns_404(
    make_settings, make_fmp_client, tmp_path, fmp_mock
):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, [])
    llm = FakeLLMProvider([_valid_analysis()])
    with _make_api_client(make_settings, make_fmp_client, tmp_path, llm) as api:
        response = api.post("/api/analysis/financial/ZZZZ")

    assert response.status_code == 404
    assert len(llm.calls) == 0


def test_financial_analysis_endpoint_missing_gemini_key_returns_503(
    make_settings, make_fmp_client, tmp_path
):
    # FMP client mocked/available, but GEMINI_API_KEY is unset -> 503 naming GEMINI_API_KEY.
    app = create_app(make_settings())

    async def _fmp():
        client = make_fmp_client(cache_dir=tmp_path / "cache")
        try:
            yield client
        finally:
            await client.aclose()

    app.dependency_overrides[get_fmp_client] = _fmp
    with TestClient(app) as api:
        response = api.post("/api/analysis/financial/TSTC")

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


@pytest.mark.live
@pytest.mark.anyio
async def test_financial_analyst_live_aapl():
    """End-to-end live check on AAPL (requires FMP_API_KEY and GEMINI_API_KEY)."""
    settings = Settings()
    if not settings.fmp_api_key or not settings.fmp_api_key.get_secret_value().strip():
        pytest.skip("FMP_API_KEY not set")
    if not settings.gemini_api_key or not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY not set")

    async with FMPClient.from_settings(settings) as fmp:
        financials = await fmp.get_company_financials("AAPL", years=settings.fmp_statement_years)
    context = build_research_context(financials)

    async with GeminiLLMProvider.from_settings(settings) as llm:
        analysis, evidence_check = await run_financial_analyst(context, llm)

    assert isinstance(analysis, FinancialAnalysis)
    assert evidence_check.all_resolved is True, evidence_check.unknown_evidence_ids
