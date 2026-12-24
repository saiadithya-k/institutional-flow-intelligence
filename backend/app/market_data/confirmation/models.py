"""SQLAlchemy models for M2.3.5 Multi-Timeframe Confirmations and personal isolation."""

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
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MarketFlowConfirmation(Base):
    """Shared/licensed multi-timeframe confirmations (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_flow_confirmations"
    __table_args__ = (
        UniqueConstraint("confirmation_key", name="uq_flow_conf_key"),
        Index("ix_flow_conf_market_cat", "market", "confirmation_category"),
        Index("ix_flow_conf_inst_cutoff", "provider_instrument_key", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    confirmation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    overall_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    confirmation_category: Mapped[str] = mapped_column(String(48), nullable=False)
    buying_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    selling_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    overall_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    buy_agreement_pct: Mapped[float] = mapped_column(Float, nullable=False)
    sell_agreement_pct: Mapped[float] = mapped_column(Float, nullable=False)
    eligible_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unsupported_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(24), nullable=False)
    short_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    medium_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    long_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    conflict_details: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    contributing_score_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.5")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketFlowConfirmation(Base):
    """Isolated personal-research multi-timeframe confirmations (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_market_flow_confirmations"
    __table_args__ = (
        UniqueConstraint("confirmation_key", name="uq_p_flow_conf_key"),
        Index("ix_p_flow_conf_inst_cutoff", "provider_instrument_key", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    confirmation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    overall_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    confirmation_category: Mapped[str] = mapped_column(String(48), nullable=False)
    buying_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    selling_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    overall_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    buy_agreement_pct: Mapped[float] = mapped_column(Float, nullable=False)
    sell_agreement_pct: Mapped[float] = mapped_column(Float, nullable=False)
    eligible_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unsupported_timeframe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(24), nullable=False)
    short_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    medium_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    long_term_bias: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    conflict_details: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    contributing_score_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.5")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketFlowConfirmationHistory(Base):
    """Append-only audit and lifecycle transition history for confirmations."""

    __tablename__ = "market_flow_confirmation_history"
    __table_args__ = (
        Index("ix_flow_conf_hist_inst", "provider_instrument_key", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    confirmation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    overall_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    confirmation_category: Mapped[str] = mapped_column(String(48), nullable=False)
    overall_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(24), nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
