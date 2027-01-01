"""LangGraph wiring for the multi-agent financial research workflow."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.data.fmp_client import normalize_ticker
from app.workflow.nodes import (
    WorkflowDependencies,
    bear_node,
    build_report_node,
    bull_node,
    critic_node,
    fetch_data_node,
    financial_analyst_node,
    market_intelligence_node,
    risk_analyst_node,
)
from app.workflow.state import ResearchState

NodeFn = Callable[[ResearchState, WorkflowDependencies], Awaitable[ResearchState]]


def _bind(
    fn: NodeFn, deps: WorkflowDependencies
) -> Callable[[ResearchState], Awaitable[ResearchState]]:
    async def _wrapped(state: ResearchState) -> ResearchState:
        return await fn(state, deps)

    return _wrapped


def build_research_graph(deps: WorkflowDependencies) -> Any:
    """Compile the sequential LangGraph workflow for one company research run."""
    graph = StateGraph(ResearchState)

    nodes: list[tuple[str, NodeFn]] = [
        ("fetch_data", fetch_data_node),
        ("financial_analyst", financial_analyst_node),
        ("market_intelligence", market_intelligence_node),
        ("risk_analyst", risk_analyst_node),
        ("bull", bull_node),
        ("bear", bear_node),
        ("critic", critic_node),
        ("build_report", build_report_node),
    ]
    for name, fn in nodes:
        graph.add_node(name, _bind(fn, deps))

    graph.add_edge(START, "fetch_data")
    graph.add_edge("fetch_data", "financial_analyst")
    graph.add_edge("financial_analyst", "market_intelligence")
    graph.add_edge("market_intelligence", "risk_analyst")
    graph.add_edge("risk_analyst", "bull")
    graph.add_edge("bull", "bear")
    graph.add_edge("bear", "critic")
    graph.add_edge("critic", "build_report")
    graph.add_edge("build_report", END)

    return graph.compile()


async def run_research_workflow(ticker: str, deps: WorkflowDependencies) -> ResearchState:
    """Execute the full compiled LangGraph workflow for `ticker` and return final state."""
    compiled = build_research_graph(deps)
    initial_state: ResearchState = {
        "ticker": normalize_ticker(ticker),
        "events": [],
        "errors": [],
    }
    return await compiled.ainvoke(initial_state)
