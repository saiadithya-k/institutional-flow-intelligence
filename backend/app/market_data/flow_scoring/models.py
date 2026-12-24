"""SQLAlchemy models for M2.3.4 flow strength scores and personal isolation."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MarketFlowStrengthScore(Base):
    """Shared/licensed flow strength scores (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_flow_strength_scores"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "window_start",
            name="uq_flow_strength_window",
        ),
        Index("ix_flow_strength_market_tf", "market", "timeframe", "window_start"),
        Index("ix_flow_strength_inst_tf", "provider_instrument_key", "timeframe", "window_start"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    buying_band: Mapped[str] = mapped_column(String(24), nullable=False)
    selling_band: Mapped[str] = mapped_column(String(24), nullable=False)
    activity_intensity_band: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence_band: Mapped[str] = mapped_column(String(24), nullable=False)
    score_status: Mapped[str] = mapped_column(String(32), nullable=False)
    component_values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    component_weights: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.4")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketFlowStrengthScore(Base):
    """Isolated personal-research flow strength scores (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_market_flow_strength_scores"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "window_start",
            name="uq_p_flow_strength_window",
        ),
        Index("ix_p_flow_strength_inst_tf", "provider_instrument_key", "timeframe", "window_start"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    buying_band: Mapped[str] = mapped_column(String(24), nullable=False)
    selling_band: Mapped[str] = mapped_column(String(24), nullable=False)
    activity_intensity_band: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence_band: Mapped[str] = mapped_column(String(24), nullable=False)
    score_status: Mapped[str] = mapped_column(String(32), nullable=False)
    component_values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    component_weights: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.4")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketFlowStrengthScoreHistory(Base):
    """Append-only audit and historical recalculation log for flow strength scores."""

    __tablename__ = "market_flow_strength_score_history"
    __table_args__ = (
        Index(
            "ix_flow_strength_hist_inst",
            "provider_instrument_key",
            "timeframe",
            "recorded_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    score_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    score_status: Mapped[str] = mapped_column(String(32), nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
