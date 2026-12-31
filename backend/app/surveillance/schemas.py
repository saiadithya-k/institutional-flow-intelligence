"""Pydantic v2 domain and API schemas for Institutional Activity Surveillance."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification
from app.surveillance.enums import (
    AlertLifecycleState,
    AlertSeverity,
    FeedEventKind,
    PolicyCategory,
    ProvenanceKind,
    SurveillanceDirection,
    SurveillanceHealthStatus,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DetectorContributionItem(BaseModel):
    detector_name: str
    status: str
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    observed_metric: float | None = None
    baseline_metric: float | None = None
    measured_deviation: float | None = None
    confidence_score: float = 0.0
    reason_codes: list[str] = Field(default_factory=list)


class TimeframeConfirmationItem(BaseModel):
    timeframe: str
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    buying_strength: float = 0.0
    selling_strength: float = 0.0
    confirmed: bool = False


class ProvenancePayload(BaseModel):
    kind: ProvenanceKind = ProvenanceKind.INFERRED_ACTIVITY
    provider_code: str = "UNKNOWN"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    verified_execution: bool = False
    inferred_activity: bool = True
    delayed: bool = False
    synthetic: bool = False
    unavailable: bool = False
    source_watermark: datetime | None = None
    note: str = (
        "Inferred from institutional-activity detectors and flow metrics; "
        "not confirmation of an identifiable institution."
    )


class ActivityPatternItem(BaseModel):
    pattern: str
    label: str
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    confidence: float = 0.0
    timeframe: str = ""


class EvidenceDetail(BaseModel):
    """Separates measured facts from inference, and states freshness, reliability and gaps."""

    patterns: list[ActivityPatternItem] = Field(default_factory=list)
    why: list[str] = Field(default_factory=list)
    measured: list[str] = Field(default_factory=list)
    inferred: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    freshness: str = "UNKNOWN"  # FRESH, DELAYED, STALE, UNKNOWN
    age_seconds: float | None = None
    as_of: datetime | None = None
    source_reliability: str = "NONE"  # HIGH, MEDIUM, LOW, NONE
    source_reliability_reason: str = "No data."
    trade_level_source: bool = False
    has_baseline: bool = True  # False while there is too little history to know what is normal.
    supporting_detectors: int = 0
    opposing_detectors: int = 0
    agreeing_timeframes: list[str] = Field(default_factory=list)
    opposing_timeframes: list[str] = Field(default_factory=list)
    notice: str = ""


class ValidatedStockSignal(BaseModel):
    """Unified read-only validation output consumed by Policy & Lifecycle managers."""

    instrument_key: str
    symbol: str
    exchange: str
    market: str
    provider_code: str = "UNKNOWN"
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    buying_score: float = 0.0
    selling_score: float = 0.0
    activity_score: float = 0.0
    activity_intensity: float = 0.0
    evidence_confidence: float = 0.0
    persistence_windows: int = 1
    watchlist_priority: bool = False
    confirmed_timeframes_count: int = 0
    previous_activity_score: float | None = None
    coverage_status: str = "AVAILABLE"
    detector_contributions: list[DetectorContributionItem] = Field(default_factory=list)
    timeframe_confirmations: list[TimeframeConfirmationItem] = Field(default_factory=list)
    data_provenance: ProvenancePayload = Field(default_factory=ProvenancePayload)
    evidence: EvidenceDetail = Field(default_factory=EvidenceDetail)
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    evaluated_at: datetime = Field(default_factory=_utc_now)


class SurveillanceStockStateSchema(BaseModel):
    instrument_key: str
    symbol: str
    exchange: str
    market: str
    provider_code: str = "UNKNOWN"
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    buying_score: float = 0.0
    selling_score: float = 0.0
    activity_intensity: float = 0.0
    evidence_confidence: float = 0.0
    persistence_windows: int = 0
    watchlist_priority: bool = False
    active_alert_count: int = 0
    coverage_status: str = "AVAILABLE"
    provenance_kind: ProvenanceKind = ProvenanceKind.INFERRED_ACTIVITY
    detector_contributions: list[DetectorContributionItem] = Field(default_factory=list)
    timeframe_confirmations: list[TimeframeConfirmationItem] = Field(default_factory=list)
    data_provenance: ProvenancePayload = Field(default_factory=ProvenancePayload)
    evidence: EvidenceDetail = Field(default_factory=EvidenceDetail)
    last_evaluated_at: datetime = Field(default_factory=_utc_now)


class AlertHistoryEntrySchema(BaseModel):
    history_id: UUID = Field(default_factory=uuid4)
    alert_id: UUID
    previous_state: AlertLifecycleState | None = None
    new_state: AlertLifecycleState
    triggering_detector: str
    policy_version: str = "1.0.0"
    reason: str
    actor: str = "surveillance_engine"
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=_utc_now)


class SurveillanceAlertSchema(BaseModel):
    alert_id: UUID = Field(default_factory=uuid4)
    owner_user_id: UUID
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    fingerprint: str
    symbol: str
    exchange: str
    market: str
    instrument_key: str
    direction: SurveillanceDirection
    category: PolicyCategory
    severity: AlertSeverity = AlertSeverity.MEDIUM
    lifecycle_state: AlertLifecycleState = AlertLifecycleState.DETECTED
    activity_score: float = 0.0
    buying_score: float = 0.0
    selling_score: float = 0.0
    evidence_confidence: float = 0.0
    activity_intensity: float = 0.0
    watchlist_priority: bool = False
    triggering_detector: str
    policy_id: UUID | None = None
    policy_version: str = "1.0.0"
    activation_reason: str
    resolution_reason: str | None = None
    detector_contributions: list[DetectorContributionItem] = Field(default_factory=list)
    timeframe_confirmations: list[TimeframeConfirmationItem] = Field(default_factory=list)
    data_provenance: ProvenancePayload = Field(default_factory=ProvenancePayload)
    evidence: EvidenceDetail = Field(default_factory=EvidenceDetail)
    provenance_kind: ProvenanceKind = ProvenanceKind.INFERRED_ACTIVITY
    is_read: bool = False
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    resolved_at: datetime | None = None
    dismissed_at: datetime | None = None
    first_detected_at: datetime = Field(default_factory=_utc_now)
    last_updated_at: datetime = Field(default_factory=_utc_now)
    cooldown_until: datetime | None = None


class WatchlistItemCreateRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    exchange: str = Field(default="NSE", min_length=1, max_length=32)
    market: str = Field(default="INDIA", min_length=1, max_length=32)
    instrument_key: str | None = Field(default=None, max_length=128)
    priority_level: int = Field(default=1, ge=1, le=3)
    notes: str | None = Field(default=None, max_length=500)


class WatchlistItemSchema(BaseModel):
    id: UUID
    watchlist_id: UUID
    instrument_key: str
    symbol: str
    exchange: str
    market: str
    priority_level: int = 1
    notes: str | None = None
    direction: SurveillanceDirection = SurveillanceDirection.UNKNOWN
    latest_activity_score: float = 0.0
    buying_score: float = 0.0
    selling_score: float = 0.0
    evidence_confidence: float = 0.0
    active_alert_count: int = 0
    created_at: datetime


class WatchlistCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    is_default: bool = False


class WatchlistSchema(BaseModel):
    id: UUID
    owner_user_id: UUID
    name: str
    description: str | None = None
    access_scope: DataAccessScope
    is_default: bool
    items: list[WatchlistItemSchema] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class AlertPolicySchema(BaseModel):
    id: UUID
    name: str
    category: PolicyCategory
    policy_version: str = "1.0.0"
    enabled: bool = True
    min_activity_score: float = 65.0
    min_evidence_confidence: float = 55.0
    min_detectors: int = 2
    min_timeframes: int = 2
    persistence_windows: int = 2
    cooldown_seconds: int = 300
    watchlist_only: bool = False
    severity: AlertSeverity = AlertSeverity.MEDIUM
    owner_user_id: UUID | None = None


class AlertPolicyUpdateRequest(BaseModel):
    enabled: bool | None = None
    min_activity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    min_evidence_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    min_detectors: int | None = Field(default=None, ge=1, le=7)
    min_timeframes: int | None = Field(default=None, ge=1, le=6)
    persistence_windows: int | None = Field(default=None, ge=1, le=20)
    cooldown_seconds: int | None = Field(default=None, ge=30, le=86400)
    watchlist_only: bool | None = None
    severity: AlertSeverity | None = None


class SurveillancePreferenceSchema(BaseModel):
    owner_user_id: UUID
    alerts_enabled: bool = True
    buy_alerts_enabled: bool = True
    sell_alerts_enabled: bool = True
    min_activity_score: float = 65.0
    min_evidence_confidence: float = 55.0
    min_persistence_windows: int = 2
    min_timeframes: int = 2
    cooldown_seconds: int = 300
    watchlist_priority_boost: bool = True
    watchlist_only_alerts: bool = False
    muted_symbols: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=_utc_now)


class SurveillancePreferenceUpdateRequest(BaseModel):
    alerts_enabled: bool | None = None
    buy_alerts_enabled: bool | None = None
    sell_alerts_enabled: bool | None = None
    min_activity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    min_evidence_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    min_persistence_windows: int | None = Field(default=None, ge=1, le=20)
    min_timeframes: int | None = Field(default=None, ge=1, le=6)
    cooldown_seconds: int | None = Field(default=None, ge=30, le=86400)
    watchlist_priority_boost: bool | None = None
    watchlist_only_alerts: bool | None = None
    muted_symbols: list[str] | None = None


class SurveillanceFeedItemSchema(BaseModel):
    event_id: str
    timestamp: datetime
    kind: FeedEventKind
    symbol: str
    exchange: str
    instrument_key: str
    direction: SurveillanceDirection
    headline: str
    summary: str
    activity_score: float = 0.0
    evidence_confidence: float = 0.0
    watchlist_priority: bool = False
    provenance_kind: ProvenanceKind = ProvenanceKind.INFERRED_ACTIVITY
    alert_id: UUID | None = None
    lifecycle_state: AlertLifecycleState | None = None


class SurveillanceStatusSchema(BaseModel):
    health_status: SurveillanceHealthStatus = SurveillanceHealthStatus.HEALTHY
    monitored_instruments: int = 0
    priority_watchlist_instruments: int = 0
    active_buying_alerts: int = 0
    active_selling_alerts: int = 0
    validating_alerts: int = 0
    resolved_alerts: int = 0
    unread_alerts: int = 0
    cycles_completed: int = 0
    last_processed_at: datetime | None = None
    live_trading_enabled: bool = False
    coverage_notes: list[str] = Field(default_factory=list)


class AlertStatsSchema(BaseModel):
    total: int = 0
    unread: int = 0
    detected: int = 0
    validating: int = 0
    confirmed: int = 0
    active: int = 0
    resolved: int = 0
    dismissed: int = 0
    buy_active: int = 0
    sell_active: int = 0
    watchlist_active: int = 0


class AlertActionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class StockInvestigationSchema(BaseModel):
    stock: SurveillanceStockStateSchema
    alerts: list[SurveillanceAlertSchema] = Field(default_factory=list)
    alert_history: list[AlertHistoryEntrySchema] = Field(default_factory=list)
    watchlist_memberships: list[str] = Field(default_factory=list)


class SurveillanceIncidentSchema(BaseModel):
    """All alerts about one stock and direction, shown as one incident."""

    incident_key: str
    instrument_key: str
    symbol: str
    exchange: str
    market: str
    direction: SurveillanceDirection
    lifecycle_state: AlertLifecycleState
    severity: AlertSeverity
    headline_category: PolicyCategory
    categories: list[PolicyCategory]
    alert_ids: list[UUID]
    unread_count: int = 0
    activity_score: float = 0.0
    evidence_confidence: float = 0.0
    provenance_kind: ProvenanceKind = ProvenanceKind.INFERRED_ACTIVITY
    evidence: EvidenceDetail = Field(default_factory=EvidenceDetail)
    first_detected_at: datetime
    last_updated_at: datetime
