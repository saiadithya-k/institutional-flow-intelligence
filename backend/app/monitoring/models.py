"""SQLAlchemy 2.x ORM models for M2.4.5 Pipeline Monitoring & Diagnostics."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Index, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class PipelineDiagnosticRecord(Base):
    """Persisted structured diagnostic record for pipeline/worker/provider failures."""

    __tablename__ = "pipeline_diagnostic_records"
    __table_args__ = (
        Index("ix_diag_component_cat_ts", "component", "failure_category", "created_at"),
        Index("ix_diag_correlation_id", "correlation_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    diagnostic_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    component: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_category: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    related_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_description: Mapped[str] = mapped_column(Text, nullable=False)
    retry_status: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")
    recovery_status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PipelineDiagnosticAlert(Base):
    """Deduplicated internal diagnostic alerts."""

    __tablename__ = "pipeline_diagnostic_alerts"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_pipeline_diag_alert_dedup_key"),
        Index("ix_diag_alert_active_sev", "is_active", "severity"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    alert_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    condition_type: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    component: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
