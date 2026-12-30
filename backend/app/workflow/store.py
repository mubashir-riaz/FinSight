"""In-memory store for tracking research run status, agent events, and reports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.schemas.report import AgentEvent, FinalReport, ResearchRunState


class InMemoryRunStore:
    """Simple dict-backed run store designed to be swapped cleanly with a DB repository."""

    def __init__(self) -> None:
        self._runs: dict[str, ResearchRunState] = {}

    def create_run(self, ticker: str) -> ResearchRunState:
        run_id = uuid.uuid4().hex
        run = ResearchRunState(
            run_id=run_id,
            ticker=ticker,
            status="queued",
            created_at=datetime.now(UTC),
        )
        self._runs[run_id] = run
        return run

    def get_run(self, run_id: str) -> ResearchRunState | None:
        return self._runs.get(run_id)

    def list_runs(self) -> list[ResearchRunState]:
        return sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)

    def mark_running(self, run_id: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.status = "running"

    def record_event(self, run_id: str, event: AgentEvent) -> None:
        """Append event, or replace an in-progress 'started' entry for the same node."""
        run = self._runs.get(run_id)
        if run is None:
            return
        for idx, existing in enumerate(run.events):
            if existing.node == event.node and existing.status == "started":
                run.events[idx] = event
                return
        run.events.append(event)

    def complete_run(self, run_id: str, report: FinalReport) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.status = "completed"
            run.finished_at = datetime.now(UTC)
            run.report = report

    def fail_run(self, run_id: str, error: str, *, report: FinalReport | None = None) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.status = "failed"
            run.finished_at = datetime.now(UTC)
            run.error = error
            if report is not None:
                run.report = report
