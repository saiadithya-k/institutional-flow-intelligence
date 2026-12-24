"""Schemas and configuration for M2.3.6 Sector & Market Aggregation Engine."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.enums import (
    AggregationStatus,
    BreadthClassification,
    EntityDirection,
    ExclusionReason,
    WeightingMode,
)
from app.market_data.confirmation.enums import TimeframeDirection
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult


class AggregationConfig(BaseModel):
    """Configurable thresholds, weight caps, and methodology parameters for M2.3.6."""

    calculation_version: str = "2.3.6"
    max_company_weight: float = 0.35
    max_sector_weight: float = 0.40
    min_eligible_companies_for_ready: int = 2
    min_eligible_sectors_for_ready: int = 2
    min_data_coverage_for_ready: float = 0.30
    min_classification_coverage_for_ready: float = 0.30
    positive_bias_threshold: float = 15.0
    negative_bias_threshold: float = -15.0
    conflicted_dual_side_min: float = 55.0
    broad_participation_min_ratio: float = 0.60
    high_concentration_threshold: float = 60.0
    high_activity_threshold: float = 60.0


class SectorClassificationRecord(BaseModel):
    """Effective-dated instrument-to-sector classification with provenance."""

    classification_id: UUID = Field(default_factory=uuid4)
    provider_instrument_key: str
    instrument_id: int | None = None
    market: str
    sector_id: str
    sector_name: str
    classification_source: str
    effective_from: datetime
    effective_to: datetime | None = None
    is_active: bool = True


class CompanyFlowInput(BaseModel):
    """Company-level M2.3.4 score + optional M2.3.5 confirmation and verified market cap."""

    score: FlowStrengthScoreResult | None = None
    confirmation: MultiTimeframeConfirmationResult | None = None
    provider_instrument_key: str
    provider_code: str
    market: str
    currency: str
    timeframe: str
    market_cap: float | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED


class ExcludedObservation(BaseModel):
    """Audit record of an excluded company or sector observation."""

    entity_key: str
    provider_code: str
    reason: ExclusionReason
    details: str


class ContributorSummary(BaseModel):
    """Top positive or negative contributor to a sector or market aggregate."""

    entity_key: str
    entity_name: str
    direction: EntityDirection
    net_directional_bias: float
    buying_strength: float
    selling_strength: float
    weight: float
    weighted_bias_contribution: float


class BreadthMetrics(BaseModel):
    """Participation breadth metrics across eligible companies or sectors."""

    positive_count: int = 0
    negative_count: int = 0
    neutral_count: int = 0
    conflicted_count: int = 0
    eligible_count: int = 0
    positive_ratio: float = 0.0
    negative_ratio: float = 0.0
    neutral_ratio: float = 0.0
    conflicted_ratio: float = 0.0
    advancing_vs_declining_spread: float = 0.0
    breadth_classification: BreadthClassification = BreadthClassification.INSUFFICIENT_DATA


class ConcentrationMetrics(BaseModel):
    """Concentration and dispersion metrics preventing single-entity distortion."""

    largest_contributor_share: float = 0.0
    top_three_contributor_share: float = 0.0
    concentration_score: float = Field(default=0.0, ge=0.0, le=100.0)
    dispersion_score: float = Field(default=0.0, ge=0.0, le=100.0)
    contributor_count: int = 0


class TimeframeAggregationSummary(BaseModel):
    """Aggregated M2.3.5 horizon biases and cross-timeframe disagreement flags."""

    short_term_direction: TimeframeDirection = TimeframeDirection.UNKNOWN
    medium_term_direction: TimeframeDirection = TimeframeDirection.UNKNOWN
    long_term_direction: TimeframeDirection = TimeframeDirection.UNKNOWN
    aggregated_confirmation_strength: float = Field(default=0.0, ge=0.0, le=100.0)
    disagreements: list[str] = Field(default_factory=list)


class SectorAggregationResult(BaseModel):
    """Complete deterministic sector-level aggregation output."""

    aggregation_id: UUID = Field(default_factory=uuid4)
    aggregation_key: str
    sector_id: str
    sector_name: str
    market: str
    currency: str
    timeframe: str
    provider_code: str
    evaluation_cutoff: datetime
    aggregated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    status: AggregationStatus
    weighting_mode: WeightingMode
    sector_buying_strength: float = Field(ge=0.0, le=100.0)
    sector_selling_strength: float = Field(ge=0.0, le=100.0)
    sector_net_directional_bias: float = Field(ge=-100.0, le=100.0)
    sector_activity_intensity: float = Field(ge=0.0, le=100.0)
    sector_evidence_confidence: float = Field(ge=0.0, le=100.0)
    sector_confirmation_strength: float = Field(ge=0.0, le=100.0)

    breadth: BreadthMetrics
    concentration: ConcentrationMetrics
    timeframe_summary: TimeframeAggregationSummary

    expected_company_count: int = 0
    classified_company_count: int = 0
    eligible_company_count: int = 0
    excluded_company_count: int = 0
    eligible_company_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    classification_coverage: float = Field(default=0.0, ge=0.0, le=1.0)

    top_positive_contributors: list[ContributorSummary] = Field(default_factory=list)
    top_negative_contributors: list[ContributorSummary] = Field(default_factory=list)
    excluded_observations: list[ExcludedObservation] = Field(default_factory=list)

    reason_codes: list[str] = Field(default_factory=list)
    explanation: str
    source_watermark: datetime | None = None
    calculation_version: str = "2.3.6"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class MarketAggregationResult(BaseModel):
    """Complete deterministic market-level aggregation output."""

    aggregation_id: UUID = Field(default_factory=uuid4)
    aggregation_key: str
    market: str
    currency: str
    timeframe: str
    provider_code: str
    evaluation_cutoff: datetime
    aggregated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    status: AggregationStatus
    weighting_mode: WeightingMode
    market_buying_strength: float = Field(ge=0.0, le=100.0)
    market_selling_strength: float = Field(ge=0.0, le=100.0)
    market_net_directional_bias: float = Field(ge=-100.0, le=100.0)
    market_activity_intensity: float = Field(ge=0.0, le=100.0)
    market_evidence_confidence: float = Field(ge=0.0, le=100.0)
    market_confirmation_strength: float = Field(ge=0.0, le=100.0)

    breadth: BreadthMetrics
    concentration: ConcentrationMetrics
    timeframe_summary: TimeframeAggregationSummary

    expected_instrument_count: int = 0
    classified_instrument_count: int = 0
    eligible_instrument_count: int = 0
    missing_instrument_count: int = 0
    stale_instrument_count: int = 0
    invalid_instrument_count: int = 0
    unsupported_instrument_count: int = 0
    eligible_sector_count: int = 0
    classification_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    data_coverage: float = Field(default=0.0, ge=0.0, le=1.0)

    top_positive_sectors: list[ContributorSummary] = Field(default_factory=list)
    top_negative_sectors: list[ContributorSummary] = Field(default_factory=list)
    sector_results: list[SectorAggregationResult] = Field(default_factory=list)
    excluded_observations: list[ExcludedObservation] = Field(default_factory=list)

    reason_codes: list[str] = Field(default_factory=list)
    explanation: str
    source_watermark: datetime | None = None
    calculation_version: str = "2.3.6"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class AggregationMetrics(BaseModel):
    """Observability metrics for M2.3.6."""

    sector_aggregations_calculated: int = 0
    market_aggregations_calculated: int = 0
    degraded_aggregations: int = 0
    insufficient_data_aggregations: int = 0
    excluded_observations_total: int = 0
    unclassified_instruments_total: int = 0
    currency_mismatch_exclusions: int = 0
    lookahead_exclusions: int = 0
    personal_aggregation_counts: int = 0
    shared_aggregation_counts: int = 0
    published_events: int = 0
    avg_calculation_latency_ms: float = 0.0
