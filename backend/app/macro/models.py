"""SQLAlchemy 2.x models for macroeconomic series, observations, revisions, and sync runs."""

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
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MacroSeries(Base):
    """Reference catalogue of macroeconomic series (e.g. DFF, CPIAUCSL, GDPC1)."""

    __tablename__ = "macro_series"

    series_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    frequency: Mapped[str] = mapped_column(String(64), nullable=False)
    frequency_short: Mapped[str] = mapped_column(String(16), nullable=False)
    units: Mapped[str] = mapped_column(String(128), nullable=False)
    units_short: Mapped[str] = mapped_column(String(32), nullable=False)
    seasonal_adjustment: Mapped[str] = mapped_column(String(128), nullable=False)
    seasonal_adjustment_short: Mapped[str] = mapped_column(String(16), nullable=False)
    observation_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    observation_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    popularity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider_last_updated: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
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

    observations: Mapped[list["MacroObservation"]] = relationship(
        back_populates="series",
        cascade="all, delete-orphan",
    )


class MacroObservation(Base):
    """Native-frequency macroeconomic observation with ALFRED real-time period support.

    Missing values reported by FRED as '.' are stored with ``value=None`` and
    ``is_missing=True`` — never converted to zero.
    """

    __tablename__ = "macro_observations"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "observation_date",
            "realtime_start",
            "realtime_end",
            "transformation",
            name="uq_macro_obs_series_date_rt",
        ),
        Index("ix_macro_obs_series_date", "series_id", "observation_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[str] = mapped_column(
        ForeignKey("macro_series.series_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    observation_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    is_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    realtime_start: Mapped[date] = mapped_column(Date, nullable=False)
    realtime_end: Mapped[date] = mapped_column(Date, nullable=False)
    units: Mapped[str] = mapped_column(String(128), nullable=False)
    frequency: Mapped[str] = mapped_column(String(64), nullable=False)
    transformation: Mapped[str] = mapped_column(String(32), nullable=False, default="lin")
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, default="fred")
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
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

    series: Mapped["MacroSeries"] = relationship(back_populates="observations")


class MacroObservationRevision(Base):
    """Audit trail recording detected revisions to macroeconomic observations."""

    __tablename__ = "macro_observation_revisions"
    __table_args__ = (
        Index("ix_macro_rev_series_date", "series_id", "observation_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[str] = mapped_column(
        ForeignKey("macro_series.series_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    previous_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    new_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    previous_is_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    new_is_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    realtime_start: Mapped[date] = mapped_column(Date, nullable=False)
    realtime_end: Mapped[date] = mapped_column(Date, nullable=False)
    vintage_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class MacroSyncRun(Base):
    """Audit and statistics record for a macroeconomic synchronization run."""

    __tablename__ = "macro_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_code: Mapped[str] = mapped_column(
        String(64), nullable=False, default="fred", index=True
    )
    series_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    series_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    records_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )

