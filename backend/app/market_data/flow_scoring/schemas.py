"""Schemas and configuration for M2.3.4 Flow Strength Scoring Engine."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.institutional.enums import CandidateLifecycleStatus
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
    InstitutionalActivityCandidateSchema,
)


class FlowStrengthConfig(BaseModel):
    """Versioned, configurable thresholds and weights for M2.3.4 scoring."""

    calculation_version: str = "2.3.4"
    min_baseline_samples: int = 3
    max_staleness_seconds: int = 300
    min_classification_coverage: float = 0.40
    max_unknown_ratio_for_ready: float = 0.50
    min_quality_score_for_ready: float = 0.60
    zscore_clip: float = 3.0
    smoothing_alpha: float = 0.35

    # Feature-group weights for directional pressure (sum = 1.0 over active groups)
    weight_directional_imbalance: float = 0.35
    weight_cvd_momentum: float = 0.20
    weight_size_surge: float = 0.15
    weight_sustained_flow: float = 0.15
    weight_microstructure_burst: float = 0.15

    # Feature weights for direction-agnostic activity intensity (sum = 1.0)
    weight_intensity_volume_surge: float = 0.35
    weight_intensity_value_ratio: float = 0.25
    weight_intensity_trade_count: float = 0.20
    weight_intensity_burst_events: float = 0.20

    # Strength band thresholds (inclusive lower bounds)
    strength_strong_min: float = 60.0
    strength_very_strong_min: float = 80.0
    strength_moderate_min: float = 40.0
    strength_weak_min: float = 20.0

    # Activity intensity band thresholds
    intensity_very_high_min: float = 80.0
    intensity_high_min: float = 60.0
    intensity_moderate_min: float = 40.0
    intensity_low_min: float = 20.0

    # Evidence confidence band thresholds
    confidence_very_high_min: float = 90.0
    confidence_high_min: float = 75.0
    confidence_moderate_min: float = 60.0
    confidence_low_min: float = 40.0


class FlowScoringInput(BaseModel):
    """Normalized scoring input combining M2.3.2 aggregates, M2.3.3 evidence, and quality."""

    aggregate: DetectionInputContract
    evidence: list[DetectorEvidenceRecord] = Field(default_factory=list)
    candidate: InstitutionalActivityCandidateSchema | None = None
    quality_score: float = Field(default=1.0, ge=0.0, le=1.0)
    has_quality_failure: bool = False
    is_stale: bool = False
    instrument_mapped: bool = True
    session_valid: bool = True
    session_state: str = "REGULAR"
    scored_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    classification_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    source_coverage: float = Field(default=1.0, ge=0.0, le=1.0)
    entitlement_reference: str | None = None
    candidate_lifecycle_status: CandidateLifecycleStatus | None = None


class NormalizedFeatureSet(BaseModel):
    """Reproducible, instrument-relative normalized features (no look-ahead)."""

    total_volume: float
    directional_volume: float
    unknown_volume: float
    total_trade_value: float
    total_trade_count: int
    baseline_sample_count: int
    baseline_sufficient: bool
    baseline_zero: bool
    currency: str
    cross_currency_blocked_count: int = 0

    volume_imbalance_norm: float | None = None  # [-1, +1]
    value_imbalance_norm: float | None = None   # [-1, +1]
    cvd_momentum_norm: float | None = None      # [-1, +1]
    volume_zscore_norm: float | None = None     # [0, 1]
    volume_percentile_norm: float | None = None # [0, 1]
    value_ratio_norm: float | None = None       # [0, 1]
    trade_count_norm: float | None = None       # [0, 1]
    volume_surge_norm: float | None = None      # [0, 1]
    unknown_ratio: float | None = None          # [0, 1]

    feature_dependency_map: dict[str, str] = Field(default_factory=dict)
    missing_features: list[str] = Field(default_factory=list)
    normalization_notes: list[str] = Field(default_factory=list)


class ComponentContribution(BaseModel):
    """Explainable contribution of a feature group or detector to a score."""

    component_name: str
    feature_group: str
    target_score: str  # BUYING_STRENGTH | SELLING_STRENGTH | ACTIVITY_INTENSITY | EVIDENCE_CONFIDENCE
    normalized_value: float | None = None
    weight: float
    weighted_contribution: float
    notes: str | None = None


class FlowStrengthScoreResult(BaseModel):
    """Complete multi-dimensional flow strength score output."""

    score_id: UUID = Field(default_factory=uuid4)
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    market: str
    exchange: str
    currency: str
    timeframe: str
    window_start: datetime
    window_end: datetime

    buying_strength: float = Field(ge=0.0, le=100.0)
    selling_strength: float = Field(ge=0.0, le=100.0)
    activity_intensity: float = Field(ge=0.0, le=100.0)
    evidence_confidence: float = Field(ge=0.0, le=100.0)
    net_directional_bias: float = Field(ge=-100.0, le=100.0)
    data_coverage: float = Field(ge=0.0, le=100.0)

    buying_band: StrengthBand
    selling_band: StrengthBand
    activity_intensity_band: ActivityIntensityBand
    confidence_band: EvidenceConfidenceBand
    score_status: ScoreStatus

    # Display-only smoothed values (never overwrite raw scores or hide quality failures)
    smoothed_buying_strength: float | None = None
    smoothed_selling_strength: float | None = None
    smoothed_activity_intensity: float | None = None
    previous_net_bias: float | None = None
    net_bias_change: float | None = None
    trend_label: str = "STABLE"

    unknown_volume_disclosed: bool = False
    unknown_volume_share: float | None = None
    independent_evidence_categories: list[str] = Field(default_factory=list)
    component_contributions: list[ComponentContribution] = Field(default_factory=list)
    normalized_features: dict[str, Any] = Field(default_factory=dict)
    component_weights: dict[str, float] = Field(default_factory=dict)
    applied_caps: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    explanation: str

    source_watermark: datetime | None = None
    calculation_version: str = "2.3.4"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None
    scored_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class FlowStrengthMetrics(BaseModel):
    """Observability counters and latency tracking for M2.3.4."""

    scores_calculated: int = 0
    scores_invalidated: int = 0
    insufficient_data_scores: int = 0
    provisional_scores: int = 0
    recalculation_count: int = 0
    feature_normalization_failures: int = 0
    missing_feature_counts: int = 0
    provider_capability_exclusions: int = 0
    personal_score_counts: int = 0
    shared_score_counts: int = 0
    published_events: int = 0
    avg_calculation_latency_ms: float = 0.0
    buying_score_sum: float = 0.0
    selling_score_sum: float = 0.0
    intensity_score_sum: float = 0.0
    confidence_score_sum: float = 0.0
