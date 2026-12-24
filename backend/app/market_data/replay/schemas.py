"""Pydantic v2 contracts for M2.4.4 Historical Replay & Recovery Engine."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator

from app.entitlements.enums import DataAccessScope, DataClassification
from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.replay.enums import (
    ComparisonOutcome,
    PartitionStatus,
    PromotionStatus,
    ReplayMode,
    ReplayState,
    VersionReproducibilityMode,
)


class CalculationVersionManifest(BaseModel):
    """Explicit calculation & configuration version manifest for reproducibility."""

    pipeline_definition_version: str = "2.4.1"
    stage_implementation_version: str = "2.4.1"
    scoring_version: str = "2.3.4"
    confirmation_version: str = "2.3.5"
    aggregation_version: str = "2.3.6"
    leaderboard_version: str = "2.3.7"
    signal_rule_set_version: str = "2.3.8"
    scheduler_window_version: str = "2.4.3"
    replay_configuration_version: str = "2.4.4"


class ReplayRangeFilter(BaseModel):
    """Historical range & scope filter for replay jobs."""

    market: str | None = None
    exchange: str | None = None
    instrument_id: str | None = None
    sector: str | None = None
    provider_code: str
    asset_class: str | None = None
    timeframe: str = "1m"
    start_timestamp: datetime
    end_timestamp: datetime
    event_category: str | None = None

    @model_validator(mode="after")
    def _validate_range(self) -> "ReplayRangeFilter":
        if self.start_timestamp >= self.end_timestamp:
            raise ValueError("start_timestamp must strictly precede end_timestamp.")
        if not self.provider_code or not self.provider_code.strip():
            raise ValueError("provider_code is required.")
        self.provider_code = self.provider_code.strip().upper()
        if self.market:
            self.market = self.market.strip().upper()
        if self.exchange:
            self.exchange = self.exchange.strip().upper()
        if self.timeframe:
            self.timeframe = self.timeframe.strip().lower()
        return self


class ReplayResourceLimits(BaseModel):
    """Rate, batch, concurrency, and duration guardrails for replay isolation."""

    batch_size: int = Field(default=100, ge=1, le=5000)
    max_concurrency: int = Field(default=2, ge=1, le=16)
    max_per_market_jobs: int = Field(default=2, ge=1, le=10)
    max_duration_seconds: int = Field(default=3600, ge=1, le=86400)
    max_query_limit: int = Field(default=10000, ge=1, le=100000)
    throttle_delay_ms: int = Field(default=0, ge=0, le=5000)
    yield_on_live_backpressure: bool = True


class ReplayEventRecord(BaseModel):
    """Persisted historical event candidate for deterministic replay."""

    event_id: str
    source_timestamp: datetime | None = None
    exchange_timestamp: datetime | None = None
    provider_sequence: int | None = None
    provider_code: str
    market: str
    exchange: str
    instrument_id: str | None = None
    sector: str | None = None
    asset_class: str | None = None
    timeframe: str = "1m"
    event_category: str = "TRADE_FLOW"
    source_stream_or_table: str = "market_flow_events"
    payload: dict[str, Any] = Field(default_factory=dict)
    original_versions: CalculationVersionManifest | None = None
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC


class ReplayJobCreateRequest(BaseModel):
    """API/service request to create a controlled historical replay job."""

    mode: ReplayMode
    reproducibility_mode: VersionReproducibilityMode = VersionReproducibilityMode.LATEST_VERSION
    filters: ReplayRangeFilter
    target_stages: list[PipelineStageName] = Field(default_factory=list)
    trigger_stage: PipelineStageName | None = None
    requested_versions: CalculationVersionManifest | None = None
    resource_limits: ReplayResourceLimits = Field(default_factory=ReplayResourceLimits)
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC
    operator: str = "system"
    reason: str = "historical_replay"
    source_replay_id: UUID | None = None


class ReplayCheckpointRecord(BaseModel):
    """Durable checkpoint snapshot enabling crash recovery & resume."""

    checkpoint_id: UUID = Field(default_factory=uuid4)
    replay_id: UUID
    mode: ReplayMode
    source_stream_or_table: str
    last_event_id: str | None = None
    last_event_timestamp: datetime | None = None
    last_ordering_key: str | None = None
    current_stage: str | None = None
    window_position: datetime | None = None
    completed_stage_ids: list[str] = Field(default_factory=list)
    calculation_versions: CalculationVersionManifest = Field(
        default_factory=CalculationVersionManifest
    )
    configuration_version: str = "2.4.4"
    source_watermark: datetime | None = None
    processed_count: int = 0
    failed_count: int = 0
    checkpoint_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PUBLIC


class ReplayPartitionRecord(BaseModel):
    """Partition-level progress and retry state for bounded parallel replay."""

    partition_id: UUID = Field(default_factory=uuid4)
    replay_id: UUID
    partition_key: str
    market: str
    instrument_id: str | None = None
    status: PartitionStatus = PartitionStatus.PENDING
    event_count: int = 0
    processed_count: int = 0
    failed_count: int = 0
    retry_count: int = 0
    last_error: str | None = None


class ReplayResultRecord(BaseModel):
    """Isolated replay-generated output preserving source lineage & replay_id."""

    result_id: UUID = Field(default_factory=uuid4)
    replay_id: UUID
    pipeline_run_id: UUID
    event_id: str
    correlation_id: UUID
    market: str
    exchange: str
    instrument_id: str | None = None
    sector: str | None = None
    timeframe: str
    window_start: datetime
    window_end: datetime
    source_timestamp: datetime
    provider_code: str
    calculation_versions: CalculationVersionManifest
    outputs: dict[str, Any] = Field(default_factory=dict)
    promotion_status: PromotionStatus = PromotionStatus.NOT_PROMOTED
    promoted_at: datetime | None = None
    promoted_by: str | None = None
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC


class ComparisonDiffItem(BaseModel):
    """Single field/metric comparison between original and replayed outputs."""

    metric_name: str
    original_value: Any = None
    replayed_value: Any = None
    outcome: ComparisonOutcome
    delta: float | None = None
    explanation: str


class ReplayComparisonReport(BaseModel):
    """Aggregate validation report comparing original vs replayed results."""

    comparison_id: UUID = Field(default_factory=uuid4)
    replay_id: UUID
    exact_matches: int = 0
    numerically_equivalent: int = 0
    differences: int = 0
    missing_outputs: int = 0
    additional_outputs: int = 0
    non_reproducible_stages: int = 0
    tolerance: float = 1e-4
    items: list[ComparisonDiffItem] = Field(default_factory=list)
    summary_explanation: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReplayAuditRecord(BaseModel):
    """Audit trail entry for replay lifecycle, promotions, and state transitions."""

    audit_id: UUID = Field(default_factory=uuid4)
    replay_id: UUID
    action: str
    actor: str
    previous_state: str | None = None
    new_state: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReplayJobRecord(BaseModel):
    """Complete state and telemetry of a historical replay job."""

    replay_id: UUID = Field(default_factory=uuid4)
    mode: ReplayMode
    state: ReplayState = ReplayState.PENDING
    reproducibility_mode: VersionReproducibilityMode = VersionReproducibilityMode.LATEST_VERSION
    filters: ReplayRangeFilter
    resource_limits: ReplayResourceLimits = Field(default_factory=ReplayResourceLimits)
    calculation_versions: CalculationVersionManifest = Field(
        default_factory=CalculationVersionManifest
    )
    affected_stages: list[str] = Field(default_factory=list)
    source_event_count: int = 0
    processed_count: int = 0
    failed_count: int = 0
    duplicate_skipped_count: int = 0
    out_of_order_count: int = 0
    sequence_ambiguity_count: int = 0
    backlog_count: int = 0
    throughput_eps: float = 0.0
    operator: str = "system"
    reason: str = "historical_replay"
    failure_reason: str | None = None
    promotion_status: PromotionStatus = PromotionStatus.NOT_PROMOTED
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReplayCoverageSummary(BaseModel):
    """Historical source coverage summary for a provider/market/timeframe."""

    provider_code: str
    market: str | None = None
    timeframe: str
    available_events: int = 0
    earliest_timestamp: datetime | None = None
    latest_timestamp: datetime | None = None
    available_versions: list[str] = Field(default_factory=list)
