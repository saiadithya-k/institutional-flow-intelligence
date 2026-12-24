"""Schemas for M2.4.2 Event Envelope, Retry Policy, DLQ, Replay, and Metrics."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.agent_framework.config import BackoffConfig
from app.entitlements.enums import DataAccessScope, DataClassification
from app.events_backbone.enums import (
    DeliveryErrorClass,
    DlqDisposition,
    EventProcessingState,
)


class StandardEventEnvelope(BaseModel):
    """Standardized, versioned event envelope compatible with M2.3/M2.4.1 AgentEvent."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: str = Field(min_length=1)
    event_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    causation_id: str | None = None
    producer: str = Field(min_length=1)
    market: str | None = None
    instrument_id: int | None = None
    provider_code: str | None = None
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.TEAM
    idempotency_key: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_stream_fields(self) -> dict[str, str]:
        import json

        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "event_version": self.event_version,
            "occurred_at": self.occurred_at.isoformat(),
            "published_at": self.published_at.isoformat(),
            "correlation_id": self.correlation_id,
            "causation_id": self.causation_id or "",
            "producer": self.producer,
            "market": self.market or "",
            "instrument_id": str(self.instrument_id) if self.instrument_id is not None else "",
            "provider_code": self.provider_code or "",
            "data_classification": self.data_classification.value,
            "access_scope": self.access_scope.value,
            "idempotency_key": self.idempotency_key or "",
            "payload": json.dumps(self.payload, default=str),
        }


class RetryPolicyConfig(BaseModel):
    """Bounded retry configuration backed by ExponentialBackoffPolicy."""

    max_attempts: int = Field(default=3, ge=1, le=20)
    backoff: BackoffConfig = Field(
        default_factory=lambda: BackoffConfig(
            initial_delay_seconds=0.5,
            max_delay_seconds=30.0,
            multiplier=2.0,
            jitter_ratio=0.1,
            max_retries=3,
        )
    )


class ConsumerGroupInfo(BaseModel):
    """Registered consumer group and consumer health metadata."""

    stream_name: str
    group_name: str
    consumer_name: str
    last_active_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    processed_count: int = 0
    acknowledged_count: int = 0
    pending_count: int = 0
    lag: int = 0


class EventProcessingRecordSchema(BaseModel):
    """Durable processing record for idempotency and lifecycle tracking."""

    record_id: UUID = Field(default_factory=uuid4)
    event_id: str
    stream_id: str
    stream_name: str
    consumer_group: str
    consumer_name: str
    processing_version: str = "2.4.2"
    idempotency_key: str
    state: EventProcessingState
    delivery_count: int = 1
    error_class: DeliveryErrorClass | None = None
    failure_reason: str | None = None
    next_retry_at: datetime | None = None
    processed_at: datetime | None = None
    acknowledged_at: datetime | None = None
    result_summary: dict[str, Any] = Field(default_factory=dict)
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.TEAM


class DeadLetterRecordSchema(BaseModel):
    """Durable dead-letter queue record preserving full provenance."""

    dlq_id: UUID = Field(default_factory=uuid4)
    event_id: str
    stream_id: str
    stream_name: str
    consumer_group: str
    event_type: str
    event_version: str
    correlation_id: str
    causation_id: str | None = None
    provider_code: str | None = None
    processing_version: str = "2.4.2"
    failure_category: DeliveryErrorClass
    failure_reason: str
    delivery_attempts: int
    first_failed_at: datetime
    final_failed_at: datetime
    disposition: DlqDisposition = DlqDisposition.PENDING_REVIEW
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.TEAM
    original_envelope: dict[str, Any] = Field(default_factory=dict)


class ReplayRequest(BaseModel):
    """Controlled DLQ replay request."""

    operator: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    dry_run: bool = False


class ReplayResult(BaseModel):
    """Audit result of a controlled DLQ replay."""

    replay_execution_id: UUID = Field(default_factory=uuid4)
    dlq_id: UUID
    original_event_id: str
    dry_run: bool
    permitted: bool
    already_processed: bool = False
    outcome: str
    reason: str
    replayed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BackboneMetrics(BaseModel):
    """Observability metrics for M2.4.2."""

    messages_published: int = 0
    messages_processed: int = 0
    messages_acknowledged: int = 0
    idempotent_duplicates_skipped: int = 0
    pending_messages_claimed: int = 0
    retry_scheduled_count: int = 0
    dlq_count: int = 0
    replays_executed: int = 0
    replays_blocked_entitlement: int = 0
    personal_events_isolated: int = 0
    avg_ack_latency_ms: float = 0.0
    last_successful_processing: datetime | None = None
