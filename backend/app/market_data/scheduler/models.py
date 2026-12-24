"""SQLAlchemy models for M2.4.3 processing windows, checkpoints, rebuilds, jobs, and personal isolation."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MarketProcessingWindow(Base):
    """Shared/licensed processing windows (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_processing_windows"
    __table_args__ = (
        UniqueConstraint("window_id", name="uq_mkt_proc_win_id"),
        Index("ix_mkt_proc_win_state", "state", "market", "timeframe"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    current_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    late_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rebuild_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completeness_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.4.3")
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalProcessingWindow(Base):
    """Isolated personal-research processing windows (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_processing_windows"
    __table_args__ = (
        UniqueConstraint("window_id", name="uq_p_mkt_proc_win_id"),
        Index("ix_p_mkt_proc_win_state", "state", "market", "timeframe"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    current_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    late_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rebuild_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completeness_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.4.3")
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketWindowCheckpoint(Base):
    """Restart-safe watermark checkpoints for shared windows."""

    __tablename__ = "market_window_checkpoints"
    __table_args__ = (UniqueConstraint("window_id", name="uq_mkt_win_chk_wid"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    last_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    last_event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    watermark: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalWindowCheckpoint(Base):
    """Restart-safe watermark checkpoints for personal windows."""

    __tablename__ = "personal_window_checkpoints"
    __table_args__ = (UniqueConstraint("window_id", name="uq_p_mkt_win_chk_wid"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    last_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    last_event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    watermark: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketWindowRebuildHistory(Base):
    """Audit trail of window reopens and rebuilds."""

    __tablename__ = "market_window_rebuild_history"
    __table_args__ = (Index("ix_win_reb_wid", "window_id", "requested_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    trigger_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    previous_version: Mapped[int] = mapped_column(Integer, nullable=False)
    new_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketSchedulerJob(Base):
    """Idempotent scheduled pipeline job records."""

    __tablename__ = "market_scheduler_jobs"
    __table_args__ = (UniqueConstraint("job_id", name="uq_mkt_sched_job_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    job_id: Mapped[str] = mapped_column(String(255), nullable=False)
    window_id: Mapped[str] = mapped_column(String(255), nullable=False)
    pipeline_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_final_pass: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
