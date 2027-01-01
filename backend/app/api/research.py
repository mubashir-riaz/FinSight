"""HTTP routes for starting and polling multi-agent company research runs."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status

from app.config import MissingApiKeyError, Settings
from app.data.finnhub_client import FinnhubClient
from app.data.fmp_client import FMPClient, normalize_ticker
from app.llm.gemini import GeminiLLMProvider
from app.schemas.financials import TICKER_PATTERN
from app.schemas.report import (
    AgentEvent,
    ResearchRunCreated,
    ResearchRunRequest,
    ResearchRunState,
    ResearchRunSummary,
)
from app.workflow.graph import run_research_workflow
from app.workflow.nodes import WorkflowDependencies
from app.workflow.state import ResearchState
from app.workflow.store import RunStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research", tags=["research"])

WorkflowExecutor = Callable[[str, Callable[[AgentEvent], None]], Awaitable[ResearchState]]


def get_run_store(request: Request) -> RunStore:
    return request.app.state.run_store


def _build_default_executor(settings: Settings) -> WorkflowExecutor:
    async def _execute(ticker: str, on_event: Callable[[AgentEvent], None]) -> ResearchState:
        fmp_client = FMPClient.from_settings(settings)
        llm_provider = GeminiLLMProvider.from_settings(settings)
        finnhub_client: FinnhubClient | None = None
        try:
            finnhub_client = FinnhubClient.from_settings(settings)
        except MissingApiKeyError:
            finnhub_client = None

        try:
            deps = WorkflowDependencies(
                fmp_client=fmp_client,
                finnhub_client=finnhub_client,
                llm_provider=llm_provider,
                statement_years=settings.fmp_statement_years,
                news_days=settings.finnhub_news_days,
                news_limit=settings.finnhub_news_limit,
                on_event=on_event,
            )
            return await run_research_workflow(ticker, deps)
        finally:
            await fmp_client.aclose()
            await llm_provider.aclose()
            if finnhub_client is not None:
                await finnhub_client.aclose()

    return _execute


def get_workflow_executor(request: Request) -> WorkflowExecutor:
    return _build_default_executor(request.app.state.settings)


RunStoreDep = Annotated[RunStore, Depends(get_run_store)]
WorkflowExecutorDep = Annotated[WorkflowExecutor, Depends(get_workflow_executor)]


async def _run_in_background(
    run_id: str,
    ticker: str,
    store: RunStore,
    executor: WorkflowExecutor,
) -> None:
    store.mark_running(run_id)
    try:
        final_state = await executor(ticker, lambda ev: store.record_event(run_id, ev))
    except Exception as exc:
        logger.exception("Unhandled error during research run %s (%s)", run_id, ticker)
        store.fail_run(run_id, str(exc))
        return

    report = final_state.get("report")
    if final_state.get("context") is None:
        errors = final_state.get("errors", [])
        detail = errors[0].message if errors else f"Failed to load data for {ticker}."
        store.fail_run(run_id, detail, report=report)
        return

    if report is None:
        store.fail_run(run_id, "Workflow finished without producing a report.")
        return

    store.complete_run(run_id, report)


@router.post("", response_model=ResearchRunCreated, status_code=status.HTTP_202_ACCEPTED)
async def start_research_run(
    request: Request,
    payload: ResearchRunRequest,
    background_tasks: BackgroundTasks,
    store: RunStoreDep,
    executor: WorkflowExecutorDep,
) -> ResearchRunCreated:
    # Validate required keys after body validation when using the default live executor.
    if get_workflow_executor not in request.app.dependency_overrides:
        request.app.state.settings.require_key("fmp_api_key")
        request.app.state.settings.require_key("gemini_api_key")

    ticker = normalize_ticker(payload.ticker)
    run = store.create_run(ticker)
    background_tasks.add_task(_run_in_background, run.run_id, ticker, store, executor)
    return ResearchRunCreated(
        run_id=run.run_id,
        ticker=run.ticker,
        status=run.status,
        created_at=run.created_at,
    )


@router.get("", response_model=list[ResearchRunSummary])
async def list_research_runs(
    store: RunStoreDep,
    ticker: Annotated[
        str | None, Query(pattern=TICKER_PATTERN, description="Filter by ticker")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ResearchRunSummary]:
    normalized = normalize_ticker(ticker) if ticker is not None else None
    return store.list_runs(ticker=normalized, limit=limit)


@router.get("/{run_id}", response_model=ResearchRunState)
async def get_research_run(run_id: str, store: RunStoreDep) -> ResearchRunState:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Research run '{run_id}' not found.")
    return run
