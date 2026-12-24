"""Pydantic v2 telemetry, diagnostic, and alert schemas for M2.4.5."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.monitoring.enums import (
    AlertConditionType,
    AlertSeverity,
    DiagnosticFailureCategory,
    PipelineMonitorStatus,
)


class StageExecutionTelemetry(BaseModel):
    stage_name: str
    status: str
    duration_ms: float = 0.0
    error_message: str | None = None


class PipelineExecutionTelemetry(BaseModel):
    execution_id: UUID
    pipeline_name: str = "ifi_intelligence_pipeline"
    pipeline_version: str = "2.4.1"
    status: PipelineMonitorStatus
    correlation_id: str
    provider_code: str
    market: str
    instrument_id: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    processed_records: int = 0
    failed_records: int = 0
    retry_count: int = 0
    error_classification: str | None = None
    stages: list[StageExecutionTelemetry] = Field(default_factory=list)


class ConsumerHealthSnapshot(BaseModel):
    consumer_name: str
    group_name: str
    stream_name: str
    is_active: bool
    pending_messages: int = 0
    oldest_pending_age_seconds: float = 0.0
    last_activity_at: datetime | None = None
    inactivity_seconds: float = 0.0
    inactive_warning: bool = False


class EventBackboneMonitorSnapshot(BaseModel):
    streams_known: int = 0
    messages_published: int = 0
    messages_processed: int = 0
    messages_failed: int = 0
    retry_attempts: int = 0
    dlq_size: int = 0
    idempotency_conflicts: int = 0
    pending_messages_total: int = 0
    avg_processing_latency_ms: float = 0.0
    consumers_registered: int = 0
    consumers_active: int = 0
    inactive_consumers: list[str] = Field(default_factory=list)


class SchedulerMonitorSnapshot(BaseModel):
    registered_jobs: int = 0
    enabled_jobs: int = 0
    disabled_jobs: int = 0
    workers_registered: int = 0
    workers_running: int = 0
    worker_unavailable_warning: bool = False
    missed_schedules: int = 0
    failed_schedules: int = 0
    repeated_failure_jobs: list[str] = Field(default_factory=list)
    last_execution_at: datetime | None = None
    next_scheduled_execution_at: datetime | None = None
    avg_execution_duration_ms: float = 0.0


class ReplayMonitorSnapshot(BaseModel):
    total_jobs: int = 0
    running_jobs: int = 0
    completed_jobs: int = 0
    failed_jobs: int = 0
    jobs: list[dict[str, Any]] = Field(default_factory=list)


class ProviderHealthSnapshot(BaseModel):
    provider_code: str
    available: bool
    last_successful_fetch: datetime | None = None
    last_failed_fetch: datetime | None = None
    data_freshness_seconds: float | None = None
    is_stale: bool = False
    ingestion_latency_ms: float = 0.0
    missing_intervals: int = 0
    duplicate_records: int = 0
    validation_failures: int = 0
    error_rate: float = 0.0


class DiagnosticRecord(BaseModel):
    diagnostic_id: UUID = Field(default_factory=uuid4)
    component: str
    failure_category: DiagnosticFailureCategory
    status: str = "OPEN"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_id: str | None = None
    related_id: str | None = None
    instrument_id: int | None = None
    error_description: str
    retry_status: str = "NONE"
    recovery_status: str = "PENDING"
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiagnosticAlertRecord(BaseModel):
    alert_id: UUID = Field(default_factory=uuid4)
    dedup_key: str
    condition_type: AlertConditionType
    severity: AlertSeverity
    component: str
    message: str
    occurrence_count: int = 1
    is_active: bool = True
    first_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    details: dict[str, Any] = Field(default_factory=dict)


class MonitoringHealthSummary(BaseModel):
    service_status: str = "healthy"
    processing_status: str = "healthy"
    database_healthy: bool = True
    redis_healthy: bool = True
    active_alerts: int = 0
    warnings: list[str] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RiskAndPaperExecutionSnapshot(BaseModel):
    risk_evaluations: int = 0
    risk_rejections: int = 0
    paper_orders: int = 0
    simulated_fills: int = 0
    failed_executions: int = 0
    stale_price_rejections: int = 0
    duplicate_order_preventions: int = 0
    ledger_integrity_ok: bool = True
    avg_execution_latency_ms: float = 0.0


class MonitoringMetricsSnapshot(BaseModel):
    pipelines_total: int = 0
    pipelines_failed: int = 0
    events_published: int = 0
    events_processed: int = 0
    events_dlq: int = 0
    scheduler_workers_running: int = 0
    replay_jobs_total: int = 0
    active_alerts: int = 0
    diagnostics_total: int = 0
    risk_evaluations: int = 0
    risk_rejections: int = 0
    paper_orders: int = 0
    simulated_fills: int = 0
