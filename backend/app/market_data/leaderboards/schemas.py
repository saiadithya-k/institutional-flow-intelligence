"""Schemas and configurable ranking policies for M2.3.7."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.schemas import (
    MarketAggregationResult,
    SectorAggregationResult,
)
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
)
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
)
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.leaderboards.enums import MovementStatus, SnapshotStatus


class RankingPolicy(BaseModel):
    """Configurable, deterministic ranking policy (no scattered constants)."""

    calculation_version: str = "2.3.7"
    primary_metric: str = "ranking_score"
    min_evidence_confidence: float = 40.0
    min_data_coverage: float = 40.0
    min_eligible_timeframes: int = 1
    min_confirmation_strength: float = 0.0
    high_activity_threshold: float = 60.0
    low_confidence_ceiling: float = 65.0
    min_score_change_threshold: float = 2.0
    min_rank_change_threshold: int = 1
    hysteresis_rank_buffer: int = 2
    default_top_n: int = 20
    allowed_top_n: tuple[int, ...] = (10, 15, 20, 50)
    permitted_lifecycle_states: tuple[ConfirmationLifecycleStatus, ...] = (
        ConfirmationLifecycleStatus.DETECTED,
        ConfirmationLifecycleStatus.DEVELOPING,
        ConfirmationLifecycleStatus.CONFIRMED,
        ConfirmationLifecycleStatus.STRENGTHENING,
        ConfirmationLifecycleStatus.WEAKENING,
        ConfirmationLifecycleStatus.CONFLICTED,
    )


class CompanyRankingCandidate(BaseModel):
    """Upstream M2.3.4 + optional M2.3.5 + sector/asset metadata for company ranking."""

    score: FlowStrengthScoreResult
    confirmation: MultiTimeframeConfirmationResult | None = None
    sector_id: str | None = None
    sector_name: str | None = None
    asset_class: str = "EQUITY"


class SectorRankingCandidate(BaseModel):
    """Upstream M2.3.6 sector result + optional market context."""

    sector: SectorAggregationResult
    market_net_bias: float | None = None


class ExcludedLeaderboardCandidate(BaseModel):
    """Audit record of an excluded company or sector candidate."""

    entity_id: str
    provider_code: str
    reason: str
    details: str


class LeaderboardEntry(BaseModel):
    """Single ranked company or sector entry with raw & stabilized ranks and movement."""

    entity_id: str
    entity_name: str
    entity_type: str  # COMPANY | SECTOR
    provider_code: str
    market: str
    exchange: str | None = None
    currency: str
    sector_id: str | None = None
    asset_class: str | None = None
    timeframe: str

    rank: int = Field(ge=1)
    raw_rank: int = Field(ge=1)
    previous_rank: int | None = None
    rank_movement: int | None = None
    movement_status: MovementStatus = MovementStatus.UNKNOWN
    first_appeared_at: datetime
    time_at_current_rank_seconds: float = 0.0
    consecutive_appearances: int = 1

    ranking_score: float = Field(ge=0.0, le=100.0)
    score_change: float | None = None
    buying_strength: float = Field(ge=0.0, le=100.0)
    selling_strength: float = Field(ge=0.0, le=100.0)
    activity_intensity: float = Field(ge=0.0, le=100.0)
    net_directional_bias: float = Field(ge=-100.0, le=100.0)
    evidence_confidence: float = Field(ge=0.0, le=100.0)
    data_coverage: float = Field(ge=0.0, le=100.0)
    confirmation_strength: float | None = None
    confirmation_strength_change: float | None = None
    confirmation_category: ConfirmationCategory | None = None
    lifecycle_status: ConfirmationLifecycleStatus | None = None
    confidence_band: EvidenceConfidenceBand | None = None
    activity_band: ActivityIntensityBand | None = None
    breadth_classification: str | None = None
    concentration_score: float | None = None
    conflict_flags: list[str] = Field(default_factory=list)

    stabilized: bool = False
    stabilization_reason: str | None = None
    explanation: str
    source_watermark: datetime | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED


class LeaderboardSnapshot(BaseModel):
    """Idempotent leaderboard snapshot for a category, market, and timeframe."""

    snapshot_id: UUID = Field(default_factory=uuid4)
    leaderboard_id: str
    category: str
    entity_type: str  # COMPANY | SECTOR
    market: str
    currency: str
    timeframe: str
    top_n: int
    evaluation_cutoff: datetime
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: SnapshotStatus
    is_normalized_cross_market: bool = False
    methodology: str
    calculation_version: str = "2.3.7"

    total_candidates: int = 0
    eligible_candidates: int = 0
    excluded_candidates_count: int = 0
    avg_confidence: float = 0.0
    avg_coverage: float = 0.0

    entries: list[LeaderboardEntry] = Field(default_factory=list)
    entered_entities: list[str] = Field(default_factory=list)
    exited_entities: list[str] = Field(default_factory=list)
    excluded_candidates: list[ExcludedLeaderboardCandidate] = Field(default_factory=list)
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class MarketOverviewSection(BaseModel):
    """Independent market overview preserving market identity and currency."""

    market: str
    currency: str
    timeframe: str
    status: str
    market_buying_strength: float
    market_selling_strength: float
    market_net_directional_bias: float
    market_activity_intensity: float
    market_evidence_confidence: float
    market_confirmation_strength: float
    breadth_classification: str
    eligible_sector_count: int
    data_coverage: float
    top_positive_sectors: list[str] = Field(default_factory=list)
    top_negative_sectors: list[str] = Field(default_factory=list)
    source_watermark: datetime | None = None


class AllMarketOverviewResult(BaseModel):
    """Normalized cross-market overview without combining incomparable notional currencies."""

    evaluation_cutoff: datetime
    timeframe: str
    calculation_version: str = "2.3.7"
    is_normalized_comparable_only: bool = True
    disclaimer: str = (
        "Cross-market overview displays normalized 0-100 flow scores per market; "
        "monetary notional values across INR, USD, and crypto are never combined."
    )
    market_sections: list[MarketOverviewSection] = Field(default_factory=list)
    normalized_top_companies: list[LeaderboardEntry] = Field(default_factory=list)


class LeaderboardMetrics(BaseModel):
    """Observability metrics for M2.3.7."""

    snapshots_generated: int = 0
    degraded_snapshots: int = 0
    insufficient_data_snapshots: int = 0
    entries_ranked: int = 0
    entries_excluded: int = 0
    rank_movements_recorded: int = 0
    stabilized_rank_adjustments: int = 0
    personal_snapshots_count: int = 0
    shared_snapshots_count: int = 0
    published_events: int = 0
