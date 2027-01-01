"""SQLAlchemy ORM models for research runs, agent activity events, and final reports.

Uses portable types (`Uuid`, generic `JSON`, `DateTime(timezone=True)`) so the same schema
runs cleanly on PostgreSQL in production/dev and SQLite in offline unit tests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ResearchRunRecord(Base):
    __tablename__ = "research_runs"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    events: Mapped[list[AgentEventRecord]] = relationship(
        back_populates="run",
        order_by="AgentEventRecord.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    report: Mapped[ReportRecord | None] = relationship(
        back_populates="run",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AgentEventRecord(Base):
    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    node: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")

    run: Mapped[ResearchRunRecord] = relationship(back_populates="events")


class ReportRecord(Base):
    __tablename__ = "reports"

    run_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    run: Mapped[ResearchRunRecord] = relationship(back_populates="report")
