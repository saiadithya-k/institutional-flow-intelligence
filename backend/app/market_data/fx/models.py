"""SQLAlchemy 2.x models for FX currency catalogue, reference rates hypertable, and sync runs."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FxCurrency(Base):
    """Currency catalogue discovered from FX reference-data providers."""

    __tablename__ = "fx_currencies"

    currency_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    currency_name: Mapped[str] = mapped_column(String(128), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iso_numeric: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decimal_digits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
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


class FxReferenceRate(Base):
    """Daily FX middle/reference rate stored as a TimescaleDB hypertable on rate_date.

    Not an executable FX trading quote. ``rate_date`` is the observation calendar date.
    """

    __tablename__ = "fx_reference_rates"
    __table_args__ = (
        Index(
            "ix_fx_rates_pair_date",
            "base_currency",
            "quote_currency",
            "rate_date",
        ),
        Index(
            "ix_fx_rates_provider_mode_date",
            "provider_code",
            "source_mode",
            "rate_date",
        ),
    )

    base_currency: Mapped[str] = mapped_column(String(16), primary_key=True)
    quote_currency: Mapped[str] = mapped_column(String(16), primary_key=True)
    rate_date: Mapped[date] = mapped_column(Date, primary_key=True)
    provider_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_mode: Mapped[str] = mapped_column(String(64), primary_key=True)

    rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    source_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_observation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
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


class FxSyncRun(Base):
    """Audit and statistics record for an FX reference-rate synchronization run."""

    __tablename__ = "fx_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_mode: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    base_currency: Mapped[str] = mapped_column(String(16), nullable=False)
    quote_currencies: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    from_date: Mapped[date] = mapped_column(Date, nullable=False)
    to_date: Mapped[date] = mapped_column(Date, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rates_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rates_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rates_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rates_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )

