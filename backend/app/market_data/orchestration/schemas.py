"""Schemas for M2.4.1 Pipeline Execution Context, Stage Definitions, Runs, and Metrics."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification
from app.market_data.orchestration.enums import (
    ErrorCategory,
    PipelineStageName,
    PipelineState,
    StageState,
)


class PipelineExecutionContext(BaseModel):
    """Structured context propagated across every stage of a pipeline run."""

    pipeline_run_id: UUID = Field(default_factory=uuid4)
    pipeline_definition_version: str = "2.4.1"
    event_id: str
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    causation_id: str | None = None
    market: str
    exchange: str
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str | None = None
    timeframe: str = "1m"
    evaluation_cutoff: datetime
    event_timestamp: datetime
    processing_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    currency: str = "USD"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.TEAM
    source_watermarks: dict[str, datetime] = Field(default_factory=dict)
    calculation_versions: dict[str, str] = Field(
        default_factory=lambda: {
            "quality": "2.2.8",
            "classification": "2.3.1",
            "analytics": "2.3.2",
            "institutional": "2.3.3",
            "flow_scoring": "2.3.4",
            "confirmation": "2.3.5",
            "aggregation": "2.3.6",
            "leaderboards": "2.3.7",
            "signals": "2.3.8",
            "orchestration": "2.4.1",
        }
    )
    trace_metadata: dict[str, Any] = Field(default_factory=dict)


class StageDefinition(BaseModel):
    """Declarative stage metadata and upstream dependencies."""

    stage_name: PipelineStageName
    depends_on: list[PipelineStageName] = Field(default_factory=list)
    requires_trade_level_capability: bool = False
    is_critical_for_completion: bool = False
    timeout_seconds: int = 30
    max_retries: int = 3
    description: str = ""


class PipelineDefinition(BaseModel):
    """Versioned DAG definition for the intelligence pipeline."""

    pipeline_name: str = "ifi_intelligence_pipeline"
    version: str = "2.4.1"
    stages: list[StageDefinition] = Field(default_factory=list)


class StageExecutionRecord(BaseModel):
    """Runtime status, timing, attempts, and failure metadata for a single stage."""

    stage_run_id: UUID = Field(default_factory=uuid4)
    stage_name: PipelineStageName
    state: StageState = StageState.PENDING
    idempotency_key: str
    depends_on: list[PipelineStageName] = Field(default_factory=list)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_ms: float | None = None
    attempts: int = 0
    retry_eligible: bool = False
    error_category: ErrorCategory | None = None
    failure_reason: str | None = None
    skip_reason: str | None = None
    output_summary: dict[str, Any] = Field(default_factory=dict)


class PipelineRunRecord(BaseModel):
    """Complete persisted and observable state of a pipeline execution."""

    pipeline_run_id: UUID
    pipeline_name: str = "ifi_intelligence_pipeline"
    pipeline_definition_version: str = "2.4.1"
    idempotency_key: str
    context: PipelineExecutionContext
    state: PipelineState = PipelineState.PENDING
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_ms: float | None = None
    stages: list[StageExecutionRecord] = Field(default_factory=list)
    failure_reason: str | None = None
    resumed_from_run_id: UUID | None = None


class OrchestrationMetrics(BaseModel):
    """Observability metrics for M2.4.1."""

    total_runs: int = 0
    completed_runs: int = 0
    completed_with_skips_runs: int = 0
    partially_failed_runs: int = 0
    failed_runs: int = 0
    cancelled_runs: int = 0
    active_runs: int = 0
    unsupported_stage_skips: int = 0
    idempotent_stage_hits: int = 0
    resumed_runs: int = 0
    last_successful_execution: datetime | None = None
    stage_latency_ms: dict[str, float] = Field(default_factory=dict)
    published_events: int = 0
