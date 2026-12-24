"""Schemas for M2.3.8 rules, inputs, signals, lifecycle history, and delivery logs."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.schemas import (
    MarketAggregationResult,
    SectorAggregationResult,
)
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.leaderboards.schemas import LeaderboardEntry
from app.market_data.signals.enums import (
    NotificationStatus,
    SignalCategory,
    SignalDirection,
    SignalEntityType,
    SignalLifecycleStatus,
    SignalSeverity,
)


class SignalRuleDefinition(BaseModel):
    """Centralized, versioned, configurable rule definition."""

    rule_id: str
    version: str = "1.0.0"
    category: SignalCategory
    entity_type: SignalEntityType
    description: str
    enabled: bool = True
    applicable_market: str | None = None
    metric_threshold: float = 70.0
    secondary_threshold: float | None = None
    min_evidence_confidence: float = 50.0
    min_data_coverage: float = 50.0
    min_eligible_timeframes: int = 1
    require_confirmation: bool = False
    min_confirmation_strength: float = 0.0
    change_threshold: float = 10.0
    sustained_evaluations_required: int = 1
    suppress_on_conflict: bool = False
    cooldown_seconds: int = 300
    expiry_seconds: int = 3600
    base_severity: SignalSeverity = SignalSeverity.MEDIUM
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SignalEvaluationInput(BaseModel):
    """Upstream M2.3.4-M2.3.7 inputs for deterministic signal evaluation."""

    company_score: FlowStrengthScoreResult | None = None
    company_confirmation: MultiTimeframeConfirmationResult | None = None
    company_leaderboard_entry: LeaderboardEntry | None = None
    sector_aggregation: SectorAggregationResult | None = None
    previous_sector_bias: float | None = None
    market_aggregation: MarketAggregationResult | None = None
    previous_market_bias: float | None = None
    evaluation_cutoff: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SignalHistoryEntry(BaseModel):
    """Audit entry for signal lifecycle transitions."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    previous_status: SignalLifecycleStatus | None = None
    new_status: SignalLifecycleStatus
    severity: SignalSeverity
    reason: str
    actor: str = "system"


class FlowSignalRecord(BaseModel):
    """Complete explainable signal record (analytical observation, never a trade order)."""

    signal_id: UUID = Field(default_factory=uuid4)
    fingerprint: str
    category: SignalCategory
    entity_type: SignalEntityType
    entity_id: str
    provider_code: str
    market: str
    exchange: str | None = None
    currency: str
    timeframe: str
    direction: SignalDirection
    severity: SignalSeverity
    lifecycle_status: SignalLifecycleStatus

    rule_id: str
    rule_version: str
    calculation_version: str = "2.3.8"

    triggering_metrics: dict[str, Any] = Field(default_factory=dict)
    observed_value: float | None = None
    configured_threshold: float | None = None
    previous_value: float | None = None
    evidence_confidence: float = Field(ge=0.0, le=100.0)
    data_coverage: float = Field(ge=0.0, le=100.0)
    confirmation_summary: str | None = None
    context_summary: str | None = None

    evaluation_timestamp: datetime
    window_start: datetime | None = None
    window_end: datetime | None = None
    first_detected_at: datetime
    last_updated_at: datetime
    trigger_count: int = 1
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    acknowledgement_note: str | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    resolution_note: str | None = None

    notification_status: NotificationStatus = NotificationStatus.DELIVERED
    explanation: str
    history: list[SignalHistoryEntry] = Field(default_factory=list)
    source_watermark: datetime | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class AlertDeliveryRecord(BaseModel):
    """Auditable internal alert delivery or suppression log entry."""

    delivery_id: UUID = Field(default_factory=uuid4)
    signal_id: UUID
    fingerprint: str
    event_type: str
    channel: str = "internal_stream"
    status: NotificationStatus
    reason: str
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SignalMetrics(BaseModel):
    """Observability counters for M2.3.8."""

    signals_detected: int = 0
    signals_updated: int = 0
    signals_escalated: int = 0
    signals_acknowledged: int = 0
    signals_resolved: int = 0
    signals_invalidated: int = 0
    signals_expired: int = 0
    notifications_delivered: int = 0
    notifications_suppressed_cooldown: int = 0
    inputs_rejected_quality: int = 0
    provider_exclusions: int = 0
    personal_signals_count: int = 0
    shared_signals_count: int = 0
    published_events: int = 0
