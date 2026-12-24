"""SQLAlchemy 2.x ORM models for the provider-independent instrument master."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Exchange(Base):
    """Reference table of supported trading venues / exchanges."""

    __tablename__ = "exchanges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exchange_code: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    exchange_name: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    country: Mapped[str] = mapped_column(String(32), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )

    instruments: Mapped[list["Instrument"]] = relationship(
        back_populates="exchange",
        lazy="selectin",
    )


class Instrument(Base):
    """Exchange-scoped tradable instrument master record."""

    __tablename__ = "instruments"
    __table_args__ = (
        UniqueConstraint(
            "exchange_id",
            "symbol",
            "asset_class",
            name="uq_instruments_exchange_symbol_asset_class",
        ),
        Index("ix_instruments_exchange_symbol", "exchange_id", "symbol"),
        Index("ix_instruments_market_status", "market", "status"),
        Index(
            "uq_instruments_exchange_ext_id",
            "exchange_id",
            "exchange_instrument_id",
            unique=True,
            postgresql_where=text("exchange_instrument_id IS NOT NULL"),
        ),
        Index(
            "uq_instruments_exchange_isin_asset",
            "exchange_id",
            "isin",
            "asset_class",
            unique=True,
            postgresql_where=text("isin IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exchange_id: Mapped[int] = mapped_column(
        ForeignKey("exchanges.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    market: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    asset_class: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    trading_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    exchange_instrument_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    base_asset: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quote_asset: Mapped[str | None] = mapped_column(String(32), nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    lot_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    tick_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    contract_multiplier: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8), nullable=True
    )
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", index=True
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )

    exchange: Mapped["Exchange"] = relationship(back_populates="instruments")
    provider_mappings: Mapped[list["ProviderInstrumentMapping"]] = relationship(
        back_populates="instrument",
        cascade="all, delete-orphan",
    )


class ProviderInstrumentMapping(Base):
    """Maps an internal instrument to a provider-specific identifier."""

    __tablename__ = "provider_instrument_mappings"
    __table_args__ = (
        Index(
            "uq_provider_mapping_active_ext",
            "provider_code",
            "provider_instrument_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
        Index(
            "uq_provider_mapping_active_inst",
            "instrument_id",
            "provider_code",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider_instrument_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_symbol: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )

    instrument: Mapped["Instrument"] = relationship(back_populates="provider_mappings")


class InstrumentDiscoveryRun(Base):
    """Audit and statistics record for an instrument discovery synchronization run."""

    __tablename__ = "instrument_discovery_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    exchange_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    market: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    instruments_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    instruments_created: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    instruments_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    instruments_rejected: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )

