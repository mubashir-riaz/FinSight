"""RunStore protocol and in-memory fallback store for research runs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Protocol

from app.schemas.report import AgentEvent, FinalReport, ResearchRunState, ResearchRunSummary


class RunStore(Protocol):
    """Persistence contract implemented by both InMemoryRunStore and DatabaseRunStore."""

    def create_run(self, ticker: str) -> ResearchRunState: ...

    def get_run(self, run_id: str) -> ResearchRunState | None: ...

    def list_runs(
        self, *, ticker: str | None = None, limit: int = 20
    ) -> list[ResearchRunSummary]: ...

    def mark_running(self, run_id: str) -> None: ...

    def record_event(self, run_id: str, event: AgentEvent) -> None: ...

    def complete_run(self, run_id: str, report: FinalReport) -> None: ...

    def fail_run(self, run_id: str, error: str, *, report: FinalReport | None = None) -> None: ...


class InMemoryRunStore:
    """Dict-backed run store used when DATABASE_URL is unset (and in lightweight tests)."""

    def __init__(self) -> None:
        self._runs: dict[str, ResearchRunState] = {}

    def create_run(self, ticker: str) -> ResearchRunState:
        run_id = str(uuid.uuid4())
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

    def list_runs(self, *, ticker: str | None = None, limit: int = 20) -> list[ResearchRunSummary]:
        runs = list(self._runs.values())
        if ticker is not None:
            target = ticker.strip().upper()
            runs = [r for r in runs if r.ticker.upper() == target]
        runs.sort(key=lambda r: r.created_at, reverse=True)
        return [
            ResearchRunSummary(
                run_id=r.run_id,
                ticker=r.ticker,
                company_name=(
                    r.report.company.company_name
                    if r.report is not None and r.report.company is not None
                    else None
                ),
                status=r.status,
                created_at=r.created_at,
                finished_at=r.finished_at,
                error=r.error,
                partial=r.report.partial if r.report is not None else None,
            )
            for r in runs[:limit]
        ]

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
