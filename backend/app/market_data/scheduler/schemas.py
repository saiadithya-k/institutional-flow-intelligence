"""Schemas and configuration for M2.4.3 Window Scheduler & Real-Time Workers."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification
from app.market_data.scheduler.enums import (
    LateEventClassification,
    SchedulerJobStatus,
    WindowState,
    WorkerState,
)


class SchedulerConfig(BaseModel):
    """Configurable concurrency, backpressure, lateness, and worker ownership settings."""

    calculation_version: str = "2.4.3"
    worker_ownership_id: str = "ifi-primary-scheduler"
    max_concurrency: int = Field(default=4, ge=1, le=64)
    max_in_flight: int = Field(default=100, ge=1, le=5000)
    batch_size: int = Field(default=25, ge=1, le=500)
    poll_interval_seconds: float = Field(default=0.25, gt=0.0, le=30.0)
    pending_claim_idle_ms: int = Field(default=5000, ge=100)
    allowed_lateness_seconds: int = Field(default=60, ge=0)
    rebuild_grace_seconds: int = Field(default=900, ge=0)
    lag_degraded_threshold: int = Field(default=500, ge=1)
    require_verified_indian_calendar: bool = False


class ProcessingWindowRecord(BaseModel):
    """Deterministic processing window with watermark, completeness, and rebuild state."""

    window_id: str
    provider_code: str
    market: str
    exchange: str
    scope_key: str  # instrument_key or MARKET_WIDE
    timeframe: str
    window_start: datetime
    window_end: datetime
    state: WindowState = WindowState.OPEN
    current_watermark: datetime | None = None
    received_event_count: int = 0
    late_event_count: int = 0
    rebuild_count: int = 0
    completeness_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    is_provisional: bool = True
    calculation_version: str = "2.4.3"
    opened_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    closed_at: datetime | None = None
    finalized_at: datetime | None = None
    last_event_at: datetime | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.TEAM


class WindowCheckpoint(BaseModel):
    """Restart-safe watermark and last-processed-event checkpoint."""

    checkpoint_id: UUID = Field(default_factory=uuid4)
    window_id: str
    provider_code: str
    market: str
    timeframe: str
    last_event_id: str
    last_event_timestamp: datetime
    watermark: datetime
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED


class WindowRebuildRecord(BaseModel):
    """Audit record of a window reopen/rebuild triggered by late-arriving data."""

    rebuild_id: UUID = Field(default_factory=uuid4)
    window_id: str
    trigger_event_id: str
    previous_version: int
    new_version: int
    reason: str
    requested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED


class SchedulerJobRecord(BaseModel):
    """Idempotent scheduled pipeline job linked to a window."""

    job_id: str
    window_id: str
    pipeline_run_id: UUID | None = None
    status: SchedulerJobStatus = SchedulerJobStatus.PENDING
    attempts: int = 0
    is_final_pass: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    failure_reason: str | None = None


class WorkerStatusRecord(BaseModel):
    """Runtime health & progress snapshot of a supervised stream worker."""

    worker_id: str
    stream_name: str
    group_name: str
    is_personal: bool = False
    state: WorkerState = WorkerState.STOPPED
    in_flight: int = 0
    processed_count: int = 0
    error_count: int = 0
    reconnect_count: int = 0
    last_heartbeat_at: datetime | None = None
    last_successful_processing_at: datetime | None = None
    last_error: str | None = None


class EventAssignmentResult(BaseModel):
    """Result of assigning an event to a window and evaluating lateness."""

    window: ProcessingWindowRecord
    lateness: LateEventClassification
    event_timestamp: datetime
    ingestion_timestamp: datetime
    processing_timestamp: datetime
    requires_rebuild: bool = False
    rejected: bool = False
    rejection_reason: str | None = None


class SchedulerMetrics(BaseModel):
    """Observability counters and latency metrics for M2.4.3."""

    windows_opened: int = 0
    windows_finalized: int = 0
    windows_rebuilt: int = 0
    duplicate_finalizations_prevented: int = 0
    events_on_time: int = 0
    events_late_within_tolerance: int = 0
    events_late_rebuild: int = 0
    events_too_late: int = 0
    events_future_rejected: int = 0
    incremental_updates: int = 0
    backpressure_degradations: int = 0
    avg_processing_latency_ms: float = 0.0
    last_heartbeat_at: datetime | None = None
    last_successful_processing_at: datetime | None = None
