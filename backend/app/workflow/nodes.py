"""Plain async node functions for the multi-agent research workflow.

Each node accepts `(state, deps)` so it can be unit-tested directly or wired into LangGraph.
Node failures are recorded in `events` and `errors` so the workflow continues and still
produces a partial `FinalReport`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.agents.bear import run_bear_agent
from app.agents.bull import run_bull_agent
from app.agents.critic import collect_claims, merge_verdicts, run_critic_agent
from app.agents.financial_analyst import run_financial_analyst
from app.agents.market_intelligence import run_market_intelligence
from app.agents.risk_analyst import run_risk_analyst
from app.analysis.claim_checks import run_deterministic_claim_checks
from app.data.finnhub_client import FinnhubClient
from app.data.fmp_client import FMPClient
from app.llm.base import LLMProvider
from app.research.context import build_research_context
from app.research.report_builder import build_final_report
from app.schemas.news import NewsItem
from app.schemas.report import AgentEvent, NodeStatus, WorkflowError
from app.workflow.state import ResearchState

logger = logging.getLogger(__name__)

NODE_ORDER: tuple[str, ...] = (
    "fetch_data",
    "financial_analyst",
    "market_intelligence",
    "risk_analyst",
    "bull",
    "bear",
    "critic",
    "build_report",
)


@dataclass
class WorkflowDependencies:
    """External clients and configuration injected into workflow nodes."""

    fmp_client: FMPClient
    llm_provider: LLMProvider
    finnhub_client: FinnhubClient | None = None
    statement_years: int = 5
    news_days: int = 30
    news_limit: int = 20
    on_event: Callable[[AgentEvent], None] | None = None


def _emit(deps: WorkflowDependencies, event: AgentEvent) -> None:
    if deps.on_event is not None:
        deps.on_event(event)


def _start_node(deps: WorkflowDependencies, node: str) -> datetime:
    started = datetime.now(UTC)
    _emit(deps, AgentEvent(node=node, status="started", started_at=started))
    return started


def _finish_node(
    deps: WorkflowDependencies,
    node: str,
    started_at: datetime,
    status: NodeStatus,
    message: str = "",
) -> AgentEvent:
    event = AgentEvent(
        node=node,
        status=status,
        started_at=started_at,
        ended_at=datetime.now(UTC),
        message=message,
    )
    _emit(deps, event)
    return event


def _skipped(deps: WorkflowDependencies, node: str, reason: str) -> ResearchState:
    now = datetime.now(UTC)
    event = AgentEvent(node=node, status="skipped", started_at=now, ended_at=now, message=reason)
    _emit(deps, event)
    return {"events": [event]}


async def fetch_data_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "fetch_data"
    started = _start_node(deps, node)
    ticker = state["ticker"]
    errors: list[WorkflowError] = []

    try:
        financials = await deps.fmp_client.get_company_financials(
            ticker, years=deps.statement_years
        )
    except Exception as exc:
        logger.warning("Workflow fetch_data failed for %s: %s", ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"context": None, "events": [event], "errors": [err]}

    news: list[NewsItem] = []
    if deps.finnhub_client is None:
        errors.append(
            WorkflowError(
                node=node,
                error_type="MissingApiKeyError",
                message="News unavailable: FINNHUB_API_KEY is not configured.",
            )
        )
    else:
        try:
            news = await deps.finnhub_client.get_company_news(
                financials.profile.symbol,
                days=deps.news_days,
                limit=deps.news_limit,
            )
        except Exception as exc:
            logger.warning("Finnhub news failed for %s (continuing without news): %s", ticker, exc)
            errors.append(
                WorkflowError(
                    node=node,
                    error_type=type(exc).__name__,
                    message=f"News unavailable ({type(exc).__name__}): {exc}",
                )
            )

    context = build_research_context(financials, news=news)
    msg = (
        f"Loaded {len(context.metrics)} metrics, {len(context.risk_flags)} risk flags, "
        f"{len(context.news)} news articles."
    )
    if errors:
        msg = f"{msg} (news unavailable)"
    event = _finish_node(deps, node, started, "completed", msg)
    return {"ticker": context.ticker, "context": context, "events": [event], "errors": errors}


async def financial_analyst_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "financial_analyst"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company financial data is unavailable.")

    started = _start_node(deps, node)
    try:
        analysis, check = await run_financial_analyst(context, deps.llm_provider)
    except Exception as exc:
        logger.warning("Workflow financial_analyst failed for %s: %s", context.ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"financial_analysis": None, "events": [event], "errors": [err]}

    msg = f"Produced {len(analysis.claims)} claims (all_resolved={check.all_resolved})."
    event = _finish_node(deps, node, started, "completed", msg)
    return {"financial_analysis": analysis, "events": [event]}


async def market_intelligence_node(
    state: ResearchState, deps: WorkflowDependencies
) -> ResearchState:
    node = "market_intelligence"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company context is unavailable.")

    started = _start_node(deps, node)
    try:
        analysis, check = await run_market_intelligence(context, deps.llm_provider)
    except Exception as exc:
        logger.warning("Workflow market_intelligence failed for %s: %s", context.ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"market_intelligence": None, "events": [event], "errors": [err]}

    msg = (
        f"Synthesized {len(analysis.developments)} developments, {len(analysis.claims)} claims "
        f"(all_resolved={check.all_resolved})."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {"market_intelligence": analysis, "events": [event]}


async def risk_analyst_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "risk_analyst"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company context is unavailable.")

    started = _start_node(deps, node)
    try:
        analysis, check = await run_risk_analyst(context, deps.llm_provider)
    except Exception as exc:
        logger.warning("Workflow risk_analyst failed for %s: %s", context.ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"risk_analysis": None, "events": [event], "errors": [err]}

    msg = (
        f"Identified {len(analysis.risks)} risks (overall={analysis.overall_risk_level}, "
        f"all_resolved={check.all_resolved})."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {"risk_analysis": analysis, "events": [event]}


async def bull_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "bull"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company context is unavailable.")

    started = _start_node(deps, node)
    try:
        case, check = await run_bull_agent(
            context,
            deps.llm_provider,
            financial=state.get("financial_analysis"),
            market=state.get("market_intelligence"),
            risk=state.get("risk_analysis"),
        )
    except Exception as exc:
        logger.warning("Workflow bull node failed for %s: %s", context.ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"bull_case": None, "events": [event], "errors": [err]}

    msg = (
        f"Built bull case with {len(case.arguments)} arguments, {len(case.claims)} claims "
        f"(all_resolved={check.all_resolved})."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {"bull_case": case, "events": [event]}


async def bear_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "bear"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company context is unavailable.")

    started = _start_node(deps, node)
    try:
        case, check = await run_bear_agent(
            context,
            deps.llm_provider,
            financial=state.get("financial_analysis"),
            market=state.get("market_intelligence"),
            risk=state.get("risk_analysis"),
        )
    except Exception as exc:
        logger.warning("Workflow bear node failed for %s: %s", context.ticker, exc)
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {"bear_case": None, "events": [event], "errors": [err]}

    msg = (
        f"Built bear case with {len(case.arguments)} arguments, {len(case.claims)} claims "
        f"(all_resolved={check.all_resolved})."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {"bear_case": case, "events": [event]}


async def critic_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "critic"
    context = state.get("context")
    if context is None:
        return _skipped(deps, node, "Skipped because company context is unavailable.")

    started = _start_node(deps, node)
    financial = state.get("financial_analysis")
    market = state.get("market_intelligence")
    risk = state.get("risk_analysis")
    bull = state.get("bull_case")
    bear = state.get("bear_case")

    try:
        summary, conclusion = await run_critic_agent(
            context,
            deps.llm_provider,
            financial=financial,
            market=market,
            risk=risk,
            bull=bull,
            bear=bear,
        )
    except Exception as exc:
        logger.warning(
            "Workflow critic LLM failed for %s (keeping deterministic checks): %s",
            context.ticker,
            exc,
        )
        tagged = collect_claims(financial=financial, market=market, risk=risk, bull=bull, bear=bear)
        det_checks = run_deterministic_claim_checks(tagged, context)
        fallback_summary = merge_verdicts(
            det_checks,
            [],
            fallback_reason=f"Qualitative LLM review skipped due to critic error: {exc}",
        )
        err = WorkflowError(node=node, error_type=type(exc).__name__, message=str(exc))
        event = _finish_node(deps, node, started, "failed", str(exc))
        return {
            "verification_summary": fallback_summary,
            "debate_conclusion": None,
            "events": [event],
            "errors": [err],
        }

    msg = (
        f"Verified {summary.total_claims} claims: {summary.supported} supported, "
        f"{summary.partially_supported} partial, {summary.unsupported} unsupported."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {
        "verification_summary": summary,
        "debate_conclusion": conclusion,
        "events": [event],
    }


async def build_report_node(state: ResearchState, deps: WorkflowDependencies) -> ResearchState:
    node = "build_report"
    started = _start_node(deps, node)
    report = build_final_report(
        state["ticker"],
        context=state.get("context"),
        financial=state.get("financial_analysis"),
        market=state.get("market_intelligence"),
        risk=state.get("risk_analysis"),
        bull=state.get("bull_case"),
        bear=state.get("bear_case"),
        debate_conclusion=state.get("debate_conclusion"),
        verification_summary=state.get("verification_summary"),
        errors=state.get("errors", []),
    )
    msg = (
        f"Assembled report with {len(report.sources)} sources, "
        f"{len(report.errors)} errors (partial={report.partial})."
    )
    event = _finish_node(deps, node, started, "completed", msg)
    return {"report": report, "events": [event]}
