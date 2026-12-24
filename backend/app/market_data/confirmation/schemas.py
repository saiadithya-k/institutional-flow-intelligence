"""Schemas and configuration for M2.3.5 Multi-Timeframe Confirmation Engine."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    ConflictSeverity,
    ConflictType,
    TimeframeDirection,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.flow_scoring.enums import ScoreStatus


class ConfirmationConfig(BaseModel):
    """Configurable thresholds, tolerances, and weights for M2.3.5."""

    calculation_version: str = "2.3.5"
    # Direction classification thresholds on M2.3.4 scores
    direction_net_bias_threshold: float = 15.0
    direction_min_side_strength: float = 35.0
    conflict_dual_side_min: float = 55.0
    high_activity_threshold: float = 60.0

    # Eligibility & confirmation breadth requirements
    min_eligible_for_confirmed: int = 3
    min_groups_for_strong: int = 2
    strong_confirmation_min_strength: float = 70.0
    moderate_confirmation_min_strength: float = 50.0
    weak_confirmation_min_strength: float = 30.0
    strong_confirmation_min_agreement: float = 65.0

    # Per-timeframe maximum observation age relative to evaluation_cutoff (seconds)
    max_age_seconds: dict[str, int] = Field(
        default_factory=lambda: {
            "1m": 180,
            "5m": 600,
            "15m": 1800,
            "1h": 7200,
            "4h": 28800,
            "1d": 172800,
        }
    )

    # Confirmation strength weights (sum = 1.0)
    weight_agreement: float = 0.30
    weight_breadth: float = 0.20
    weight_magnitude: float = 0.20
    weight_horizon_alignment: float = 0.15
    weight_persistence: float = 0.15

    # Lifecycle expiry (seconds without update)
    expiry_seconds: int = 7200
    require_verified_indian_calendar: bool = False


class TimeframeScoreEvaluation(BaseModel):
    """Aligned and direction-classified M2.3.4 score for a single timeframe."""

    timeframe: str
    group: TimeframeGroup
    eligibility: TimeframeEligibility
    direction: TimeframeDirection = TimeframeDirection.UNKNOWN
    score_id: UUID | None = None
    score_status: ScoreStatus | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    buying_strength: float | None = None
    selling_strength: float | None = None
    activity_intensity: float | None = None
    evidence_confidence: float | None = None
    net_directional_bias: float | None = None
    data_coverage: float | None = None
    previous_net_bias: float | None = None
    previous_confidence: float | None = None
    reason_codes: list[str] = Field(default_factory=list)


class TimeframeGroupBias(BaseModel):
    """Independent bias summary for SHORT_TERM, MEDIUM_TERM, or LONG_TERM."""

    group: TimeframeGroup
    direction: TimeframeDirection
    confirmation_strength: float = Field(ge=0.0, le=100.0)
    evidence_confidence: float = Field(ge=0.0, le=100.0)
    buy_agreement_pct: float = Field(ge=0.0, le=100.0)
    sell_agreement_pct: float = Field(ge=0.0, le=100.0)
    eligible_count: int = 0
    total_in_group: int = 2
    contributing_score_ids: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class ConflictRecord(BaseModel):
    """Explicitly detected cross-timeframe or internal score conflict."""

    conflict_type: ConflictType
    severity: ConflictSeverity
    affected_timeframes: list[str] = Field(default_factory=list)
    conflicting_score_ids: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    confidence_impact: float = Field(ge=0.0, le=100.0)
    description: str


class ConfirmationLifecycleEntry(BaseModel):
    """Audit entry for confirmation lifecycle state transitions."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    previous_status: ConfirmationLifecycleStatus | None = None
    new_status: ConfirmationLifecycleStatus
    overall_confirmation_strength: float
    reason: str


class MultiTimeframeConfirmationResult(BaseModel):
    """Complete multi-timeframe confirmation evaluation output."""

    confirmation_id: UUID = Field(default_factory=uuid4)
    confirmation_key: str
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    market: str
    exchange: str
    evaluation_cutoff: datetime
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    overall_direction: TimeframeDirection
    confirmation_category: ConfirmationCategory
    buying_confirmation_strength: float = Field(ge=0.0, le=100.0)
    selling_confirmation_strength: float = Field(ge=0.0, le=100.0)
    overall_confirmation_strength: float = Field(ge=0.0, le=100.0)
    evidence_confidence: float = Field(ge=0.0, le=100.0)

    buy_agreement_pct: float = Field(ge=0.0, le=100.0)
    sell_agreement_pct: float = Field(ge=0.0, le=100.0)
    eligible_timeframe_count: int = 0
    buy_timeframe_count: int = 0
    sell_timeframe_count: int = 0
    neutral_timeframe_count: int = 0
    missing_timeframe_count: int = 0
    unsupported_timeframe_count: int = 0
    conflicted_timeframe_count: int = 0

    short_term_bias: TimeframeGroupBias
    medium_term_bias: TimeframeGroupBias
    long_term_bias: TimeframeGroupBias
    timeframe_evaluations: list[TimeframeScoreEvaluation] = Field(default_factory=list)
    conflicts: list[ConflictRecord] = Field(default_factory=list)

    lifecycle_status: ConfirmationLifecycleStatus
    first_detected_at: datetime
    last_updated_at: datetime
    consecutive_aligned_evaluations: int = 0
    direction_changes: int = 0
    strength_change: float | None = None
    persistence_duration_seconds: float = 0.0
    lifecycle_history: list[ConfirmationLifecycleEntry] = Field(default_factory=list)

    applied_caps: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    explanation: str

    source_watermark: datetime | None = None
    calculation_version: str = "2.3.5"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class ConfirmationMetrics(BaseModel):
    """Observability counters and latency tracking for M2.3.5."""

    confirmations_calculated: int = 0
    strong_buying_confirmations: int = 0
    strong_selling_confirmations: int = 0
    mixed_conflicted_confirmations: int = 0
    insufficient_data_confirmations: int = 0
    missing_timeframe_counts: int = 0
    unsupported_timeframe_counts: int = 0
    lifecycle_transitions: int = 0
    alignment_failures: int = 0
    stale_score_rejections: int = 0
    provider_capability_exclusions: int = 0
    personal_confirmation_counts: int = 0
    shared_confirmation_counts: int = 0
    published_events: int = 0
    avg_confirmation_strength: float = 0.0
    avg_evidence_confidence: float = 0.0
    avg_calculation_latency_ms: float = 0.0
    _strength_sum: float = 0.0
    _conf_sum: float = 0.0
