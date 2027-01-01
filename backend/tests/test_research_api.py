from fastapi.testclient import TestClient

from app.api.research import get_workflow_executor
from app.data.finnhub_client import FinnhubClient
from app.data.fmp_client import PROFILE_ENDPOINT
from app.llm.fake import FakeLLMProvider
from app.main import create_app
from app.workflow.graph import run_research_workflow
from app.workflow.nodes import NODE_ORDER, WorkflowDependencies
from tests.conftest import mock_fmp
from tests.test_workflow import _mock_finnhub_ok, _scripted_outputs


def _override_executor(app, make_fmp_client, llm: FakeLLMProvider, *, finnhub_ok: bool = True):
    async def _executor(ticker: str, on_event):
        async with make_fmp_client() as fmp:
            finnhub = FinnhubClient("test-finnhub-key", max_retries=0) if finnhub_ok else None
            try:
                deps = WorkflowDependencies(
                    fmp_client=fmp,
                    finnhub_client=finnhub,
                    llm_provider=llm,
                    on_event=on_event,
                )
                return await run_research_workflow(ticker, deps)
            finally:
                if finnhub is not None:
                    await finnhub.aclose()

    app.dependency_overrides[get_workflow_executor] = lambda: _executor


def test_research_endpoint_returns_run_id_and_status(
    make_settings, make_fmp_client, synthetic_fmp_routes, fmp_mock
):
    _mock_finnhub_ok(fmp_mock)
    app = create_app(make_settings())
    _override_executor(app, make_fmp_client, FakeLLMProvider(_scripted_outputs()))

    with TestClient(app) as client:
        start = client.post("/api/research", json={"ticker": "tstc"})
        assert start.status_code == 202
        created = start.json()
        assert created["ticker"] == "TSTC"
        assert created["status"] == "queued"
        run_id = created["run_id"]

        # TestClient runs FastAPI BackgroundTasks before returning from the POST call.
        status_resp = client.get(f"/api/research/{run_id}")
        assert status_resp.status_code == 200
        state = status_resp.json()

    assert state["run_id"] == run_id
    assert state["status"] == "completed"
    assert state["finished_at"] is not None
    assert tuple(e["node"] for e in state["events"]) == NODE_ORDER
    assert state["report"] is not None
    assert state["report"]["bull_case"]["stance"] == "bull"
    assert state["report"]["bear_case"]["stance"] == "bear"
    assert state["report"]["verification_summary"]["supported"] == 5


def test_research_endpoint_unknown_ticker_marks_run_failed(
    make_settings, make_fmp_client, fmp_mock
):
    mock_fmp(fmp_mock, PROFILE_ENDPOINT, [])
    app = create_app(make_settings())
    _override_executor(app, make_fmp_client, FakeLLMProvider([]))

    with TestClient(app) as client:
        start = client.post("/api/research", json={"ticker": "ZZZZ"})
        assert start.status_code == 202
        run_id = start.json()["run_id"]

        state = client.get(f"/api/research/{run_id}").json()

    assert state["status"] == "failed"
    assert "ZZZZ" in state["error"]
    assert any(e["node"] == "fetch_data" and e["status"] == "failed" for e in state["events"])


def test_research_endpoint_unknown_run_404(make_settings):
    with TestClient(create_app(make_settings())) as client:
        resp = client.get("/api/research/does-not-exist")
    assert resp.status_code == 404


def test_research_endpoint_invalid_ticker_422(make_settings):
    with TestClient(create_app(make_settings())) as client:
        resp = client.post("/api/research", json={"ticker": "NOT A VALID TICKER!"})
    assert resp.status_code == 422


def test_research_endpoint_missing_api_keys_503(make_settings):
    with TestClient(create_app(make_settings())) as client:
        resp = client.post("/api/research", json={"ticker": "AAPL"})
    assert resp.status_code == 503
    assert "FMP_API_KEY" in resp.json()["detail"]

    with TestClient(create_app(make_settings(FMP_API_KEY="ok"))) as client:
        resp2 = client.post("/api/research", json={"ticker": "AAPL"})
    assert resp2.status_code == 503
    assert "GEMINI_API_KEY" in resp2.json()["detail"]
