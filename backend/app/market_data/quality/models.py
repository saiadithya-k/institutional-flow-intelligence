"""Compact SQLAlchemy models for personal market-data quality results, rejections, and health."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class PersonalMarketDataQuality(Base):
    """Compact validation summary persisted for accepted/warned observations."""

    __tablename__ = "personal_market_data_quality"
    __table_args__ = (
        Index("ix_p_quality_provider_time", "provider_code", "validation_timestamp"),
        Index("ix_p_quality_key_time", "provider_instrument_key", "validation_timestamp"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    observation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    quality_band: Mapped[str] = mapped_column(String(16), nullable=False)
    dimension_scores: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    session_state: Mapped[str] = mapped_column(String(32), nullable=False)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    validation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketDataRejection(Base):
    """Bounded diagnostic log for rejected/duplicate/stale/out-of-order observations."""

    __tablename__ = "personal_market_data_rejections"
    __table_args__ = (
        Index("ix_p_rej_provider_time", "provider_code", "validation_timestamp"),
        Index("ix_p_rej_key_outcome", "provider_instrument_key", "outcome"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    observation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    validation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketDataHealth(Base):
    """Periodic or on-demand snapshot of personal feed health and aggregate quality scores."""

    __tablename__ = "personal_market_data_health"
    __table_args__ = (
        Index("ix_p_health_provider_time", "provider_code", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    connection_state: Mapped[str] = mapped_column(String(32), nullable=False)
    overall_quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    total_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stale_instruments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metrics_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
