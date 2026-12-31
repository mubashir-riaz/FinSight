"""SQLAlchemy repository implementing the RunStore contract."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload, selectinload, sessionmaker

from app.db.models import AgentEventRecord, ReportRecord, ResearchRunRecord
from app.schemas.report import (
    AgentEvent,
    FinalReport,
    NodeStatus,
    ResearchRunState,
    ResearchRunSummary,
    RunStatus,
)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _normalize_uuid(run_id: str) -> str | None:
    """Return canonical UUID string, or None if `run_id` is not a valid UUID."""
    try:
        return str(uuid.UUID(run_id))
    except (ValueError, AttributeError):
        return None


def _to_event(record: AgentEventRecord) -> AgentEvent:
    started = _as_utc(record.started_at)
    assert started is not None
    return AgentEvent(
        node=record.node,
        status=cast(NodeStatus, record.status),
        started_at=started,
        ended_at=_as_utc(record.ended_at),
        message=record.message,
    )


def _to_run_state(record: ResearchRunRecord) -> ResearchRunState:
    created = _as_utc(record.created_at)
    assert created is not None
    report = (
        FinalReport.model_validate(record.report.report_json) if record.report is not None else None
    )
    return ResearchRunState(
        run_id=str(record.id),
        ticker=record.ticker,
        status=cast(RunStatus, record.status),
        created_at=created,
        finished_at=_as_utc(record.finished_at),
        error=record.error,
        events=[_to_event(e) for e in record.events],
        report=report,
    )


def _to_run_summary(record: ResearchRunRecord) -> ResearchRunSummary:
    created = _as_utc(record.created_at)
    assert created is not None
    company_name: str | None = None
    partial: bool | None = None
    if record.report is not None and isinstance(record.report.report_json, dict):
        data = record.report.report_json
        company = data.get("company")
        if isinstance(company, dict):
            raw_name = company.get("company_name")
            if isinstance(raw_name, str):
                company_name = raw_name
        raw_partial = data.get("partial")
        if isinstance(raw_partial, bool):
            partial = raw_partial

    return ResearchRunSummary(
        run_id=str(record.id),
        ticker=record.ticker,
        company_name=company_name,
        status=cast(RunStatus, record.status),
        created_at=created,
        finished_at=_as_utc(record.finished_at),
        error=record.error,
        partial=partial,
    )


class DatabaseRunStore:
    """PostgreSQL/SQLite persistence layer backing the research workflow and history API."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_run(self, ticker: str) -> ResearchRunState:
        now = datetime.now(UTC)
        run_id = str(uuid.uuid4())
        record = ResearchRunRecord(
            id=run_id,
            ticker=ticker.strip().upper(),
            status="queued",
            created_at=now,
        )
        with self._session_factory() as session:
            session.add(record)
            session.commit()
        return ResearchRunState(
            run_id=run_id,
            ticker=record.ticker,
            status="queued",
            created_at=now,
        )

    def get_run(self, run_id: str) -> ResearchRunState | None:
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return None
        stmt = (
            select(ResearchRunRecord)
            .where(ResearchRunRecord.id == normalized)
            .options(
                selectinload(ResearchRunRecord.events),
                joinedload(ResearchRunRecord.report),
            )
        )
        with self._session_factory() as session:
            record = session.scalar(stmt)
            return _to_run_state(record) if record is not None else None

    def list_runs(self, *, ticker: str | None = None, limit: int = 20) -> list[ResearchRunSummary]:
        stmt = (
            select(ResearchRunRecord)
            .options(joinedload(ResearchRunRecord.report))
            .order_by(desc(ResearchRunRecord.created_at))
            .limit(limit)
        )
        if ticker is not None:
            stmt = stmt.where(ResearchRunRecord.ticker == ticker.strip().upper())

        with self._session_factory() as session:
            records = session.scalars(stmt).unique().all()
            return [_to_run_summary(record) for record in records]

    def mark_running(self, run_id: str) -> None:
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return
        with self._session_factory() as session:
            record = session.get(ResearchRunRecord, normalized)
            if record is not None:
                record.status = "running"
                session.commit()

    def record_event(self, run_id: str, event: AgentEvent) -> None:
        """Insert a new node event, or update an in-progress 'started' row for the same node."""
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return
        with self._session_factory() as session:
            run = session.get(ResearchRunRecord, normalized)
            if run is None:
                return

            existing_stmt = (
                select(AgentEventRecord)
                .where(
                    AgentEventRecord.run_id == normalized,
                    AgentEventRecord.node == event.node,
                    AgentEventRecord.status == "started",
                )
                .order_by(desc(AgentEventRecord.id))
                .limit(1)
            )
            existing = session.scalar(existing_stmt)
            if existing is not None:
                existing.status = event.status
                existing.started_at = event.started_at
                existing.ended_at = event.ended_at
                existing.message = event.message
            else:
                session.add(
                    AgentEventRecord(
                        run_id=normalized,
                        node=event.node,
                        status=event.status,
                        started_at=event.started_at,
                        ended_at=event.ended_at,
                        message=event.message,
                    )
                )
            session.commit()

    def _upsert_report(self, session: Session, run_id: str, report: FinalReport) -> None:
        payload = report.model_dump(mode="json")
        now = datetime.now(UTC)
        existing = session.get(ReportRecord, run_id)
        if existing is not None:
            existing.report_json = payload
            existing.created_at = now
        else:
            session.add(ReportRecord(run_id=run_id, report_json=payload, created_at=now))

    def complete_run(self, run_id: str, report: FinalReport) -> None:
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return
        with self._session_factory() as session:
            record = session.get(ResearchRunRecord, normalized)
            if record is None:
                return
            record.status = "completed"
            record.finished_at = datetime.now(UTC)
            record.error = None
            self._upsert_report(session, normalized, report)
            session.commit()

    def fail_run(self, run_id: str, error: str, *, report: FinalReport | None = None) -> None:
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return
        with self._session_factory() as session:
            record = session.get(ResearchRunRecord, normalized)
            if record is None:
                return
            record.status = "failed"
            record.finished_at = datetime.now(UTC)
            record.error = error
            if report is not None:
                self._upsert_report(session, normalized, report)
            session.commit()

    def delete_run(self, run_id: str) -> bool:
        """Delete a run (cascading to events and report). Returns True if found and deleted."""
        normalized = _normalize_uuid(run_id)
        if normalized is None:
            return False
        with self._session_factory() as session:
            record = session.get(ResearchRunRecord, normalized)
            if record is None:
                return False
            session.delete(record)
            session.commit()
            return True
