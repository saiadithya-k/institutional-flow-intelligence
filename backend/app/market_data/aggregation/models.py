"""SQLAlchemy models for M2.3.6 sector classifications and market/sector aggregations."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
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


class MarketSectorClassification(Base):
    """Effective-dated instrument-to-sector classification with provenance."""

    __tablename__ = "market_sector_classifications"
    __table_args__ = (
        Index("ix_sector_cls_inst_mkt", "provider_instrument_key", "market", "effective_from"),
        Index("ix_sector_cls_sector_mkt", "sector_id", "market"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    sector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sector_name: Mapped[str] = mapped_column(String(128), nullable=False)
    classification_source: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketSectorAggregation(Base):
    """Shared/licensed sector aggregations (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_sector_aggregations"
    __table_args__ = (
        UniqueConstraint("aggregation_key", name="uq_sec_agg_key"),
        Index("ix_sec_agg_mkt_tf", "market", "timeframe", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    aggregation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    sector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sector_name: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    weighting_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    sector_buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    sector_selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    sector_net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    sector_activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    sector_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    sector_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    breadth_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    concentration_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    eligible_company_count: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible_company_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    classification_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.6")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalSectorAggregation(Base):
    """Isolated personal-research sector aggregations (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_sector_aggregations"
    __table_args__ = (
        UniqueConstraint("aggregation_key", name="uq_p_sec_agg_key"),
        Index("ix_p_sec_agg_mkt_tf", "market", "timeframe", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    aggregation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    sector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sector_name: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    weighting_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    sector_buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    sector_selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    sector_net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    sector_activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    sector_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    sector_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    breadth_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    concentration_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    eligible_company_count: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible_company_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    classification_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.6")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketMarketAggregation(Base):
    """Shared/licensed market-level aggregations."""

    __tablename__ = "market_market_aggregations"
    __table_args__ = (
        UniqueConstraint("aggregation_key", name="uq_mkt_agg_key"),
        Index("ix_mkt_agg_mkt_tf", "market", "timeframe", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    aggregation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    weighting_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    market_buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    market_selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    market_net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    market_activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    market_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    market_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    breadth_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    concentration_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    eligible_sector_count: Mapped[int] = mapped_column(Integer, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    classification_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.6")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketAggregation(Base):
    """Isolated personal-research market-level aggregations (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_market_aggregations"
    __table_args__ = (
        UniqueConstraint("aggregation_key", name="uq_p_mkt_agg_key"),
        Index("ix_p_mkt_agg_mkt_tf", "market", "timeframe", "evaluation_cutoff"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    aggregation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    weighting_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    market_buying_strength: Mapped[float] = mapped_column(Float, nullable=False)
    market_selling_strength: Mapped[float] = mapped_column(Float, nullable=False)
    market_net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    market_activity_intensity: Mapped[float] = mapped_column(Float, nullable=False)
    market_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    market_confirmation_strength: Mapped[float] = mapped_column(Float, nullable=False)
    breadth_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    concentration_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    eligible_sector_count: Mapped[int] = mapped_column(Integer, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    classification_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.6")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketAggregationHistory(Base):
    """Append-only audit log for sector and market aggregations."""

    __tablename__ = "market_aggregation_history"
    __table_args__ = (
        Index("ix_agg_hist_mkt_tf", "market", "timeframe", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    aggregation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    aggregation_level: Mapped[str] = mapped_column(String(16), nullable=False)  # SECTOR | MARKET
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    sector_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    net_directional_bias: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
