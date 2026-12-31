from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.research import get_workflow_executor
from app.config import Settings
from app.data.finnhub_client import FinnhubClient
from app.db.models import AgentEventRecord, ReportRecord, ResearchRunRecord
from app.db.repository import DatabaseRunStore
from app.db.session import create_db_engine, create_session_factory, init_db
from app.llm.fake import FakeLLMProvider
from app.main import create_app
from app.research.context import build_research_context
from app.research.report_builder import build_final_report
from app.schemas.report import AgentEvent, FinalReport
from app.workflow.graph import run_research_workflow
from app.workflow.nodes import NODE_ORDER, WorkflowDependencies
from tests.test_report_builder import _sample_parts
from tests.test_workflow import _mock_finnhub_ok, _scripted_outputs


@pytest.fixture
def sqlite_store():
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = create_session_factory(engine)
    store = DatabaseRunStore(session_factory)
    try:
        yield store, session_factory
    finally:
        engine.dispose()


def _build_sample_report(synthetic_financials) -> FinalReport:
    context = build_research_context(synthetic_financials)
    financial, risk, bull, bear, conclusion = _sample_parts()
    return build_final_report(
        "TSTC",
        context=context,
        financial=financial,
        risk=risk,
        bull=bull,
        bear=bear,
        debate_conclusion=conclusion,
    )


def test_create_and_get_run(sqlite_store):
    store, _ = sqlite_store
    created = store.create_run("aapl")
    assert created.ticker == "AAPL"
    assert created.status == "queued"
    assert created.created_at.tzinfo is not None

    loaded = store.get_run(created.run_id)
    assert loaded is not None
    assert loaded.run_id == created.run_id
    assert loaded.ticker == "AAPL"
    assert loaded.status == "queued"
    assert loaded.events == []
    assert loaded.report is None

    store.mark_running(created.run_id)
    running = store.get_run(created.run_id)
    assert running is not None and running.status == "running"


def test_get_run_invalid_or_missing_uuid_returns_none(sqlite_store):
    store, _ = sqlite_store
    assert store.get_run("not-a-uuid") is None
    assert store.get_run("00000000-0000-4000-8000-000000000000") is None


def test_append_events_ordered(sqlite_store):
    store, _ = sqlite_store
    run = store.create_run("NVDA")
    same_ts = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)

    for node in NODE_ORDER:
        store.record_event(
            run.run_id,
            AgentEvent(
                node=node,
                status="completed",
                started_at=same_ts,
                ended_at=same_ts,
                message=f"{node} done",
            ),
        )

    loaded = store.get_run(run.run_id)
    assert loaded is not None
    assert tuple(e.node for e in loaded.events) == NODE_ORDER
    assert all(e.started_at.tzinfo is not None for e in loaded.events)


def test_update_started_event_in_place(sqlite_store):
    store, _ = sqlite_store
    run = store.create_run("NVDA")
    t0 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=3)

    store.record_event(run.run_id, AgentEvent(node="fetch_data", status="started", started_at=t0))
    store.record_event(
        run.run_id,
        AgentEvent(
            node="fetch_data",
            status="completed",
            started_at=t0,
            ended_at=t1,
            message="Loaded financials",
        ),
    )

    loaded = store.get_run(run.run_id)
    assert loaded is not None
    assert len(loaded.events) == 1
    assert loaded.events[0].status == "completed"
    assert loaded.events[0].ended_at == t1
    assert loaded.events[0].message == "Loaded financials"


def test_save_and_load_report_roundtrip(sqlite_store, synthetic_financials):
    store, _ = sqlite_store
    run = store.create_run("TSTC")
    report = _build_sample_report(synthetic_financials)
    store.complete_run(run.run_id, report)

    loaded = store.get_run(run.run_id)
    assert loaded is not None
    assert loaded.status == "completed"
    assert loaded.finished_at is not None
    assert loaded.report is not None
    assert loaded.report.ticker == "TSTC"
    assert loaded.report.company is not None
    assert loaded.report.company.symbol == "TSTC"
    assert loaded.report.bull_case is not None and loaded.report.bull_case.stance == "bull"
    assert loaded.report.bear_case is not None and loaded.report.bear_case.stance == "bear"
    assert len(loaded.report.sources) == len(report.sources)


def test_fail_run_records_error_and_partial_report(sqlite_store, synthetic_financials):
    store, _ = sqlite_store
    run = store.create_run("TSTC")
    partial_report = _build_sample_report(synthetic_financials)
    store.fail_run(run.run_id, "FMP upstream failure", report=partial_report)

    loaded = store.get_run(run.run_id)
    assert loaded is not None
    assert loaded.status == "failed"
    assert loaded.error == "FMP upstream failure"
    assert loaded.finished_at is not None
    assert loaded.report is not None


def test_history_lists_newest_first(sqlite_store, synthetic_financials):
    store, session_factory = sqlite_store
    r1 = store.create_run("AAPL")
    r2 = store.create_run("NVDA")
    r3 = store.create_run("AAPL")
    store.complete_run(r2.run_id, _build_sample_report(synthetic_financials))

    # Set distinct timestamps so ordering is deterministic regardless of clock resolution.
    base = datetime(2026, 12, 31, 10, 0, 0, tzinfo=UTC)
    with session_factory() as session:
        for offset, rid in enumerate((r1.run_id, r2.run_id, r3.run_id)):
            rec = session.get(ResearchRunRecord, rid)
            assert rec is not None
            rec.created_at = base + timedelta(minutes=offset)
        session.commit()

    all_runs = store.list_runs(limit=10)
    assert [r.run_id for r in all_runs] == [r3.run_id, r2.run_id, r1.run_id]
    assert all_runs[1].company_name == "Synthetic Test Co (fixture, not real data)"
    assert all_runs[1].partial is True

    aapl_only = store.list_runs(ticker="aapl", limit=10)
    assert [r.run_id for r in aapl_only] == [r3.run_id, r1.run_id]

    limited = store.list_runs(limit=2)
    assert len(limited) == 2


def test_cascade_delete_removes_events_and_report(sqlite_store, synthetic_financials):
    store, session_factory = sqlite_store
    run = store.create_run("TSTC")
    now = datetime.now(UTC)
    store.record_event(
        run.run_id, AgentEvent(node="fetch_data", status="completed", started_at=now, ended_at=now)
    )
    store.complete_run(run.run_id, _build_sample_report(synthetic_financials))

    assert store.delete_run(run.run_id) is True
    assert store.get_run(run.run_id) is None
    with session_factory() as session:
        assert session.scalar(select(func.count(AgentEventRecord.id))) == 0
        assert session.scalar(select(func.count(ReportRecord.run_id))) == 0


def test_history_endpoint_and_persistence_across_restarts(
    make_settings, make_fmp_client, synthetic_fmp_routes, fmp_mock, tmp_path
):
    _mock_finnhub_ok(fmp_mock)
    db_url = f"sqlite:///{(tmp_path / 'finsight.db').as_posix()}"

    # App instance 1 runs a research workflow and writes to the database.
    app1 = create_app(make_settings(DATABASE_URL=db_url))

    async def _executor(ticker: str, on_event):
        async with make_fmp_client() as fmp, FinnhubClient("test-key", max_retries=0) as finnhub:
            deps = WorkflowDependencies(
                fmp_client=fmp,
                finnhub_client=finnhub,
                llm_provider=FakeLLMProvider(_scripted_outputs()),
                on_event=on_event,
            )
            return await run_research_workflow(ticker, deps)

    app1.dependency_overrides[get_workflow_executor] = lambda: _executor

    with TestClient(app1) as client1:
        start = client1.post("/api/research", json={"ticker": "TSTC"})
        assert start.status_code == 202
        run_id = start.json()["run_id"]

    # App instance 2 simulates a fresh backend restart pointing at the same database.
    app2 = create_app(make_settings(DATABASE_URL=db_url))
    with TestClient(app2) as client2:
        history = client2.get("/api/research")
        assert history.status_code == 200
        rows = history.json()
        assert len(rows) == 1
        assert rows[0]["run_id"] == run_id
        assert rows[0]["ticker"] == "TSTC"
        assert rows[0]["status"] == "completed"
        assert rows[0]["partial"] is False

        filtered = client2.get("/api/research", params={"ticker": "AAPL"})
        assert filtered.status_code == 200
        assert filtered.json() == []

        detail = client2.get(f"/api/research/{run_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert tuple(e["node"] for e in body["events"]) == NODE_ORDER
        assert body["report"]["bull_case"]["stance"] == "bull"
        assert body["report"]["bear_case"]["stance"] == "bear"

        missing = client2.get("/api/research/not-a-valid-uuid")
        assert missing.status_code == 404


@pytest.mark.live
def test_live_postgres_persistence(synthetic_financials):
    """Verify full persistence and fresh-engine reload against live PostgreSQL (`DATABASE_URL`)."""
    settings = Settings()
    if not settings.database_url or not settings.database_url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")

    engine1 = create_db_engine(settings.database_url)
    init_db(engine1)
    store1 = DatabaseRunStore(create_session_factory(engine1))

    run = store1.create_run("TSTC")
    now = datetime.now(UTC)
    try:
        store1.mark_running(run.run_id)
        store1.record_event(
            run.run_id,
            AgentEvent(node="fetch_data", status="started", started_at=now),
        )
        store1.record_event(
            run.run_id,
            AgentEvent(
                node="fetch_data",
                status="completed",
                started_at=now,
                ended_at=now + timedelta(seconds=1),
                message="ok",
            ),
        )
        store1.complete_run(run.run_id, _build_sample_report(synthetic_financials))
        engine1.dispose()

        # Reconnect with a completely fresh engine to verify real Postgres durability.
        engine2 = create_db_engine(settings.database_url)
        try:
            store2 = DatabaseRunStore(create_session_factory(engine2))
            reloaded = store2.get_run(run.run_id)
            assert reloaded is not None
            assert reloaded.status == "completed"
            assert len(reloaded.events) == 1
            assert reloaded.events[0].status == "completed"
            assert reloaded.report is not None
            assert reloaded.report.ticker == "TSTC"
            history = store2.list_runs(ticker="TSTC", limit=10)
            assert any(item.run_id == run.run_id for item in history)
        finally:
            store2.delete_run(run.run_id)
            engine2.dispose()
    except BaseException:
        store1.delete_run(run.run_id)
        engine1.dispose()
        raise
