"""SQLAlchemy 2.x ORM models for M2.4.4 Historical Replay & Recovery Engine."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class _ReplayJobMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    reproducibility_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str | None] = mapped_column(String(32), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(32), nullable=True)
    instrument_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    start_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    calculation_versions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    resource_limits: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    promotion_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_PROMOTED")
    operator: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="historical_replay")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketReplayJob(_ReplayJobMixin, Base):
    __tablename__ = "market_replay_jobs"
    __table_args__ = (
        Index("ix_market_replay_jobs_state_market", "state", "market", "timeframe"),
    )


class PersonalReplayJob(_ReplayJobMixin, Base):
    __tablename__ = "personal_replay_jobs"
    __table_args__ = (
        Index("ix_personal_replay_jobs_state_market", "state", "market", "timeframe"),
    )


class _ReplayCheckpointMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True)
    checkpoint_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    source_stream_or_table: Mapped[str] = mapped_column(String(128), nullable=False)
    last_event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_event_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ordering_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    window_position: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_stage_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    calculation_versions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    configuration_version: Mapped[str] = mapped_column(String(16), nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketReplayCheckpoint(_ReplayCheckpointMixin, Base):
    __tablename__ = "market_replay_checkpoints"
    __table_args__ = (
        Index("ix_market_replay_checkpoints_replay_id", "replay_id"),
    )


class PersonalReplayCheckpoint(_ReplayCheckpointMixin, Base):
    __tablename__ = "personal_replay_checkpoints"
    __table_args__ = (
        Index("ix_personal_replay_checkpoints_replay_id", "replay_id"),
    )


class MarketReplayPartition(Base):
    __tablename__ = "market_replay_partitions"
    __table_args__ = (
        UniqueConstraint("replay_id", "partition_key", name="uq_market_replay_partition"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    partition_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False)
    partition_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketReplayResult(Base):
    __tablename__ = "market_replay_results"
    __table_args__ = (
        UniqueConstraint("replay_id", "event_id", name="uq_market_replay_result_event"),
        Index("ix_market_replay_results_replay_id", "replay_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    result_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False)
    pipeline_run_id: Mapped[UUID] = mapped_column(nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    calculation_versions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    outputs: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    promotion_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_PROMOTED")
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promoted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketReplayComparison(Base):
    __tablename__ = "market_replay_comparisons"
    __table_args__ = (
        Index("ix_market_replay_comparisons_replay_id", "replay_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    comparison_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False)
    exact_matches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    numerically_equivalent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    differences: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_outputs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    additional_outputs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    non_reproducible_stages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tolerance: Mapped[float] = mapped_column(Float, nullable=False, default=1e-4)
    summary_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketReplayAuditHistory(Base):
    __tablename__ = "market_replay_audit_history"
    __table_args__ = (
        Index("ix_market_replay_audit_replay_id", "replay_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    audit_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    replay_id: Mapped[UUID] = mapped_column(nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
