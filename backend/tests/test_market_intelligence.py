import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agents.errors import AgentError
from app.agents.market_intelligence import run_market_intelligence
from app.api.analysis import get_finnhub_client, get_llm_provider
from app.api.companies import get_fmp_client
from app.config import Settings
from app.data.finnhub_client import COMPANY_NEWS_ENDPOINT, FinnhubClient
from app.data.fmp_client import FMPClient
from app.llm.fake import FakeLLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.main import create_app
from app.research.context import ResearchContext, build_research_context
from app.schemas.agents import Claim, MarketDevelopment, MarketIntelligence
from app.schemas.news import normalize_and_dedupe_news

NEWS_FIXTURE = Path(__file__).parent / "fixtures" / "finnhub" / "company_news.json"


def _sample_news():
    return normalize_and_dedupe_news(json.loads(NEWS_FIXTURE.read_text(encoding="utf-8")))


def _valid_market_intel(extra_dev_id: str | None = None) -> MarketIntelligence:
    dev_ids = ["news:900001"] if extra_dev_id is None else ["news:900001", extra_dev_id]
    return MarketIntelligence(
        summary=(
            "Recent coverage highlights cloud product expansion, European infrastructure, "
            "and an industry regulatory review."
        ),
        themes=["Cloud product launch", "European expansion", "Regulatory scrutiny"],
        developments=[
            MarketDevelopment(
                title="Cloud analytics suite launch",
                summary="Synthetic Test Co launched an enterprise cloud analytics suite.",
                sentiment="positive",
                evidence_ids=dev_ids,
            ),
            MarketDevelopment(
                title="European data center expansion",
                summary="Two new European regional data centers were opened to reduce latency.",
                sentiment="positive",
                evidence_ids=["news:900003"],
            ),
        ],
        claims=[
            Claim(
                text=(
                    "Industry regulators opened an informational inquiry covering enterprise "
                    "software pricing."
                ),
                claim_type="qualitative",
                evidence_ids=["news:900004"],
            )
        ],
        news_coverage_note="3 deduplicated articles over the lookback window.",
    )


@pytest.fixture
def news_context(synthetic_financials) -> ResearchContext:
    return build_research_context(synthetic_financials, news=_sample_news())


@pytest.mark.anyio
async def test_market_agent_cites_news_ids(news_context):
    llm = FakeLLMProvider([_valid_market_intel()])
    analysis, evidence_check = await run_market_intelligence(news_context, llm)

    assert isinstance(analysis, MarketIntelligence)
    assert len(analysis.developments) == 2
    assert evidence_check.all_resolved is True
    assert evidence_check.unknown_evidence_ids == []
    assert "[news:900003]" in llm.calls[0].prompt
    assert "[news:900001]" in llm.calls[0].prompt


@pytest.mark.anyio
async def test_market_agent_no_news_returns_valid_empty_output(synthetic_financials):
    empty_ctx = build_research_context(synthetic_financials, news=[])
    llm = FakeLLMProvider([RuntimeError("LLM should not be called when news is empty")])
    analysis, evidence_check = await run_market_intelligence(empty_ctx, llm)

    assert isinstance(analysis, MarketIntelligence)
    assert analysis.themes == []
    assert analysis.developments == []
    assert analysis.claims == []
    assert analysis.news_coverage_note is not None
    assert evidence_check.all_resolved is True
    assert len(llm.calls) == 0


@pytest.mark.anyio
async def test_market_agent_flags_unknown_news_id(news_context):
    llm = FakeLLMProvider([_valid_market_intel(extra_dev_id="news:does-not-exist")])
    _, evidence_check = await run_market_intelligence(news_context, llm)

    assert evidence_check.all_resolved is False
    assert evidence_check.unknown_evidence_ids == ["news:does-not-exist"]


@pytest.mark.anyio
async def test_market_agent_retries_invalid_output_then_errors(news_context):
    llm = FakeLLMProvider(["not json", '{"summary": ""}'])
    with pytest.raises(AgentError, match="2 attempts"):
        await run_market_intelligence(news_context, llm, max_validation_retries=1)
    assert len(llm.calls) == 2


def test_market_endpoint_returns_response(
    make_settings, make_fmp_client, tmp_path, synthetic_fmp_routes, fmp_mock
):
    import httpx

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

    async def _llm():
        yield FakeLLMProvider([_valid_market_intel()])

    app.dependency_overrides[get_fmp_client] = _fmp
    app.dependency_overrides[get_finnhub_client] = _finnhub
    app.dependency_overrides[get_llm_provider] = _llm

    with TestClient(app) as api:
        response = api.post("/api/analysis/market/TSTC")

    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "TSTC"
    assert body["news_count"] == 3
    assert body["evidence_check"]["all_resolved"] is True
    assert len(body["cited_evidence"]) == 3


def test_market_endpoint_missing_finnhub_key_returns_503(make_settings, make_fmp_client, tmp_path):
    app = create_app(make_settings())

    async def _fmp():
        client = make_fmp_client(cache_dir=tmp_path / "fmp")
        try:
            yield client
        finally:
            await client.aclose()

    async def _llm():
        yield FakeLLMProvider([_valid_market_intel()])

    app.dependency_overrides[get_fmp_client] = _fmp
    app.dependency_overrides[get_llm_provider] = _llm

    with TestClient(app) as api:
        response = api.post("/api/analysis/market/TSTC")

    assert response.status_code == 503
    assert "FINNHUB_API_KEY" in response.json()["detail"]


@pytest.mark.live
@pytest.mark.anyio
async def test_market_intelligence_live_aapl():
    """End-to-end live Market Intelligence check on AAPL."""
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
        analysis, evidence_check = await run_market_intelligence(context, llm)

    assert isinstance(analysis, MarketIntelligence)
    assert evidence_check.all_resolved is True, evidence_check.unknown_evidence_ids
