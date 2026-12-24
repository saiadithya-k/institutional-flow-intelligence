"""Logically isolated SQLAlchemy models for PERSONAL_RESTRICTED market data (e.g. Upstox)."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class PersonalMarketCandle(Base):
    """Isolated personal-research OHLCV candle table (never merged into shared market_candles)."""

    __tablename__ = "personal_market_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "provider_code",
            "timeframe",
            "open_time_utc",
            name="uq_personal_candles_identity",
        ),
        Index("ix_personal_candles_key_time", "provider_instrument_key", "timeframe", "open_time_utc"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    open_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange_timestamp_ist: Mapped[str] = mapped_column(String(64), nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    open_interest: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    feed_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="historical_v3")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    received_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalMarketQuote(Base):
    """Isolated personal-research quote & Option Greeks observations."""

    __tablename__ = "personal_market_quotes"
    __table_args__ = (
        Index("ix_personal_quotes_key_time", "provider_instrument_key", "source_timestamp_utc"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    feed_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    ltp: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    close_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    atp: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    volume_traded_today: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    open_interest: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    implied_volatility: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    option_greeks: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    source_timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange_timestamp_ist: Mapped[str] = mapped_column(String(64), nullable=False)
    received_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)


class PersonalDepthSnapshot(Base):
    """Isolated personal-research Market Feed V3 depth snapshots (Full / Full D30)."""

    __tablename__ = "personal_depth_snapshots"
    __table_args__ = (
        Index("ix_personal_depth_key_time", "provider_instrument_key", "source_timestamp_utc"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    provider_instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    feed_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    depth_levels: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    total_buy_quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    total_sell_quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    source_timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange_timestamp_ist: Mapped[str] = mapped_column(String(64), nullable=False)
    received_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)


class PersonalIngestionRun(Base):
    """Audit & checkpoint log for personal research ingestion runs."""

    __tablename__ = "personal_ingestion_runs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UPSTOX")
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    records_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_inserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gaps_detected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
