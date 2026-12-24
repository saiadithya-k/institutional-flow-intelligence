"""SQLAlchemy models for classified trade flow (shared vs. isolated personal tables)."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class TradeFlowObservation(Base):
    """Classified trade flow for shared/licensed providers (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "trade_flow_observations"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "trade_fingerprint",
            name="uq_trade_flow_provider_fingerprint",
        ),
        Index("ix_trade_flow_key_time", "provider_instrument_key", "source_timestamp"),
        Index("ix_trade_flow_provider_time", "provider_code", "source_timestamp"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    trade_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange_trade_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    source_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trade_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    trade_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    signed_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    aggressor_side: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    classification_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    confidence_category: Mapped[str] = mapped_column(String(16), nullable=False)
    bid_price_at_trade: Mapped[Decimal | None] = mapped_column(Numeric(24, 10), nullable=True)
    ask_price_at_trade: Mapped[Decimal | None] = mapped_column(Numeric(24, 10), nullable=True)
    quote_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACCEPTED")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provenance_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )



class PersonalTradeFlowObservation(Base):
    """Isolated personal-research classified trade flow (PERSONAL_RESTRICTED scope only)."""

    __tablename__ = "personal_trade_flow_observations"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "trade_fingerprint",
            name="uq_personal_trade_flow_fingerprint",
        ),
        Index("ix_p_trade_flow_key_time", "provider_instrument_key", "source_timestamp"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    trade_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange_trade_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    source_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trade_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    trade_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    signed_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    aggressor_side: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    classification_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    confidence_category: Mapped[str] = mapped_column(String(16), nullable=False)
    bid_price_at_trade: Mapped[Decimal | None] = mapped_column(Numeric(24, 10), nullable=True)
    ask_price_at_trade: Mapped[Decimal | None] = mapped_column(Numeric(24, 10), nullable=True)
    quote_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACCEPTED")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provenance_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketFlowAggregate(Base):
    """Time-windowed volume and order-flow aggregates for shared/licensed providers."""

    __tablename__ = "market_flow_aggregates"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "window_start",
            name="uq_mf_agg_identity",
        ),
        Index("ix_mf_agg_key_tf_start", "provider_instrument_key", "timeframe", "window_start"),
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
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.2")
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buy_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sell_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    classified_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    buy_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    sell_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    unknown_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    total_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    buy_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    sell_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    unknown_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    volume_delta: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    trade_value_delta: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    volume_imbalance: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    trade_value_imbalance: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    unknown_ratio: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    cvd_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    cvd_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketFlowAggregate(Base):
    """Isolated personal-research order-flow aggregates (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_market_flow_aggregates"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "window_start",
            name="uq_p_mf_agg_identity",
        ),
        Index("ix_p_mf_agg_key_tf_start", "provider_instrument_key", "timeframe", "window_start"),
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
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.2")
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    buy_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sell_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    classified_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    buy_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    sell_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    unknown_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    total_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    buy_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    sell_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    unknown_trade_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    volume_delta: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    trade_value_delta: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    volume_imbalance: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    trade_value_imbalance: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    unknown_ratio: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    cvd_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    cvd_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketFlowCvdState(Base):
    """Durable per-instrument CVD state and watermark."""

    __tablename__ = "market_flow_cvd_state"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "reset_policy",
            name="uq_mf_cvd_identity",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    reset_policy: Mapped[str] = mapped_column(String(24), nullable=False)
    session_key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cvd_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    cvd_value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False, default=Decimal("0"))
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.2")
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MarketFlowVolumeBaseline(Base):
    """Historical baseline volume stats for descriptive volume surge comparisons."""

    __tablename__ = "market_flow_volume_baselines"
    __table_args__ = (
        UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "as_of_window_start",
            name="uq_mf_baseline_identity",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    as_of_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    baseline_avg_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
