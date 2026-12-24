"""SQLAlchemy models for M2.4.1 Pipeline Runs, Stage Runs, and personal isolation."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MarketPipelineRun(Base):
    """Shared/licensed pipeline runs (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_pipeline_runs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_mkt_pipe_idem"),
        Index("ix_mkt_pipe_state_mkt", "state", "market", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    pipeline_name: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_definition_version: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculation_versions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_watermarks: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalPipelineRun(Base):
    """Isolated personal-research pipeline runs (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_pipeline_runs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_p_mkt_pipe_idem"),
        Index("ix_p_mkt_pipe_state_mkt", "state", "market", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    pipeline_name: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_definition_version: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculation_versions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_watermarks: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="PERSONAL")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketPipelineStageRun(Base):
    """Stage-level execution record for shared pipeline runs."""

    __tablename__ = "market_pipeline_stage_runs"
    __table_args__ = (Index("ix_mkt_stage_run_pid", "pipeline_run_id", "stage_name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    pipeline_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stage_name: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    retry_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_category: Mapped[str | None] = mapped_column(String(24), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalPipelineStageRun(Base):
    """Stage-level execution record for personal pipeline runs."""

    __tablename__ = "personal_pipeline_stage_runs"
    __table_args__ = (Index("ix_p_mkt_stage_run_pid", "pipeline_run_id", "stage_name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    pipeline_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stage_name: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    retry_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_category: Mapped[str | None] = mapped_column(String(24), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PipelineStateHistory(Base):
    """Earlier full results per key, so history views survive a restart (never PERSONAL_RESTRICTED)."""

    __tablename__ = "pipeline_state_history"

    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    state_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class PipelineStateSnapshot(Base):
    """Latest full result per key, loaded into the engines at startup (never PERSONAL_RESTRICTED)."""

    __tablename__ = "pipeline_state_snapshots"
    __table_args__ = (Index("ix_pipeline_state_kind_time", "kind", "updated_at"),)

    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    state_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
