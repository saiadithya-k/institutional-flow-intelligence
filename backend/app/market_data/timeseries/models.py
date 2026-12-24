"""SQLAlchemy 2.x models for TimescaleDB market_candles and market_trades hypertables."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MarketCandle(Base):
    """OHLCV candle record partitioned as a TimescaleDB hypertable on open_time."""

    __tablename__ = "market_candles"
    __table_args__ = (
        Index(
            "ix_market_candles_inst_tf_time",
            "instrument_id",
            "timeframe",
            "open_time",
        ),
        Index("ix_market_candles_provider_time", "provider_code", "open_time"),
    )

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    timeframe: Mapped[str] = mapped_column(String(16), primary_key=True)
    open_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    provider_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    feed: Mapped[str] = mapped_column(
        String(32), primary_key=True, default="default"
    )
    close_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    open: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    base_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    quote_volume: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False)
    taker_buy_base_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 10), nullable=True
    )
    taker_buy_quote_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 10), nullable=True
    )
    exchange_code: Mapped[str] = mapped_column(String(32), nullable=False)
    original_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    entitlement_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="HISTORICAL_REST"
    )
    validation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="VALIDATED"
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class MarketTrade(Base):
    """Raw or aggregate trade record partitioned as a TimescaleDB hypertable on exchange_timestamp.

    Note: ``is_buyer_maker`` reflects exchange trade-side matching (whether the buyer
    was the passive maker), NOT confirmed institutional buyer/seller intent.
    """

    __tablename__ = "market_trades"
    __table_args__ = (
        Index(
            "ix_market_trades_inst_kind_time",
            "instrument_id",
            "trade_kind",
            "exchange_timestamp",
        ),
        Index("ix_market_trades_provider_time", "provider_code", "exchange_timestamp"),
    )

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    trade_kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    exchange_trade_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    exchange_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    trade_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    trade_quantity: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    quote_quantity: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 10), nullable=True
    )
    is_buyer_maker: Mapped[bool] = mapped_column(Boolean, nullable=False)
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange_code: Mapped[str] = mapped_column(String(32), nullable=False)
    original_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="HISTORICAL_REST"
    )
    validation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="VALIDATED"
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class MarketQuote(Base):
    """Canonical best bid/ask quote record partitioned as a TimescaleDB hypertable."""

    __tablename__ = "market_quotes"
    __table_args__ = (
        Index(
            "ix_market_quotes_inst_provider_time",
            "instrument_id",
            "provider_code",
            "source_timestamp",
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    provider_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    feed: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    source_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    bid_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    ask_price: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    bid_size: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    ask_size: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    exchange_code: Mapped[str] = mapped_column(String(32), nullable=False)
    original_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    entitlement_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    validation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="VALIDATED"
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )

