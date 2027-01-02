"""SQLAlchemy 2.x ORM models for Institutional Activity Surveillance."""

from datetime import datetime, timezone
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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SurveillanceWatchlist(Base):
    """User-owned or shared team priority watchlist for institutional surveillance."""

    __tablename__ = "surveillance_watchlists"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "name", name="uq_surv_wl_owner_name"),
        Index("ix_surv_wl_scope", "access_scope", "owner_user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="PERSONAL")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class SurveillanceWatchlistItem(Base):
    """Instrument membership inside a surveillance priority watchlist."""

    __tablename__ = "surveillance_watchlist_items"
    __table_args__ = (
        UniqueConstraint("watchlist_id", "instrument_key", name="uq_surv_wl_item_inst"),
        Index("ix_surv_wl_item_owner_inst", "owner_user_id", "instrument_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    watchlist_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("surveillance_watchlists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False, default="INDIA")
    priority_level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)


class SurveillanceStockState(Base):
    """Per-instrument surveillance state isolated by owner_scope_key."""

    __tablename__ = "surveillance_stock_states"
    __table_args__ = (
        UniqueConstraint("owner_scope_key", "instrument_key", name="uq_surv_stock_scope_inst"),
        Index("ix_surv_stock_market_dir", "market", "direction"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_scope_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="TEAM")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False, default="LICENSED_RESTRICTED")
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="UNKNOWN")
    buying_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    selling_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    activity_intensity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    persistence_windows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    watchlist_priority: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    coverage_status: Mapped[str] = mapped_column(String(32), nullable=False, default="AVAILABLE")
    provenance_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="INFERRED_ACTIVITY")
    detector_contributions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    timeframe_confirmations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    data_provenance: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    evidence_detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    last_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class SurveillanceAlertPolicy(Base):
    """Configurable deterministic policy rules for surveillance alert generation."""

    __tablename__ = "surveillance_alert_policies"
    __table_args__ = (
        UniqueConstraint("owner_scope_key", "category", name="uq_surv_policy_scope_cat"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_scope_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(24), nullable=False, default="1.0.0")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_activity_score: Mapped[float] = mapped_column(Float, nullable=False, default=65.0)
    min_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=55.0)
    min_detectors: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    min_timeframes: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    persistence_windows: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    watchlist_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class SurveillanceAlert(Base):
    """Persistent user-isolated in-app surveillance alerts with explainability payloads."""

    __tablename__ = "surveillance_alerts"
    __table_args__ = (
        Index("ix_surv_alert_owner_state", "owner_user_id", "lifecycle_state"),
        Index("ix_surv_alert_inst_fp", "owner_user_id", "fingerprint"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="PERSONAL")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False, default="LICENSED_RESTRICTED")
    fingerprint: Mapped[str] = mapped_column(String(255), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="DETECTED")
    activity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    buying_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    selling_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    activity_intensity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    watchlist_priority: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    triggering_detector: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(24), nullable=False, default="1.0.0")
    activation_reason: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    detector_contributions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    timeframe_confirmations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    data_provenance: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    evidence_detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    provenance_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="INFERRED_ACTIVITY")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    last_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SurveillanceAlertHistory(Base):
    """Immutable audit log of alert lifecycle transitions and evidence snapshots."""

    __tablename__ = "surveillance_alert_history"
    __table_args__ = (
        Index("ix_surv_hist_alert_time", "alert_id", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    alert_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("surveillance_alerts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    previous_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_state: Mapped[str] = mapped_column(String(24), nullable=False)
    triggering_detector: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(24), nullable=False, default="1.0.0")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="surveillance_engine")
    evidence_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)


class SurveillancePreference(Base):
    """User-scoped alert thresholds, persistence, cooldown, and watchlist preferences."""

    __tablename__ = "surveillance_preferences"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True, index=True)
    alerts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    buy_alerts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sell_alerts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_activity_score: Mapped[float] = mapped_column(Float, nullable=False, default=65.0)
    min_evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=55.0)
    min_persistence_windows: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    min_timeframes: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    watchlist_priority_boost: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    watchlist_only_alerts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    muted_symbols: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )
