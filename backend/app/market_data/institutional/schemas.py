"""Schemas for M2.3.3 detection inputs, structured evidence, candidates, and observability."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.flow.enums import AggregateStatus
from app.market_data.institutional.enums import (
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)


class DetectionInputContract(BaseModel):
    """Normalized detection input derived from M2.3.2 aggregates and optional price context."""

    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    market: str
    exchange: str = "NASDAQ"
    currency: str = "USD"
    timeframe: str
    window_start: datetime
    window_end: datetime
    buy_quantity: Decimal
    sell_quantity: Decimal
    unknown_quantity: Decimal
    buy_trade_value: Decimal
    sell_trade_value: Decimal
    unknown_trade_value: Decimal
    buy_trade_count: int
    sell_trade_count: int
    unknown_trade_count: int
    volume_delta: Decimal
    trade_value_delta: Decimal
    volume_imbalance: Decimal | None = None
    trade_value_imbalance: Decimal | None = None
    cumulative_volume_delta: Decimal = Decimal("0")
    cumulative_trade_value_delta: Decimal = Decimal("0")
    volume_surge_ratio: Decimal | None = None
    baseline_sample_count: int = 0
    aggregate_status: AggregateStatus = AggregateStatus.FINAL
    classification_coverage: float = 1.0
    unknown_ratio: Decimal | None = None
    source_watermark: datetime | None = None
    open_price: Decimal | None = None
    high_price: Decimal | None = None
    low_price: Decimal | None = None
    close_price: Decimal | None = None
    previous_close: Decimal | None = None
    elapsed_fraction: float = 1.0
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class DetectorEvidenceRecord(BaseModel):
    """Reproducible structured evidence produced by a single detector."""

    evidence_id: UUID = Field(default_factory=uuid4)
    detector_name: str
    evidence_category: str
    status: DetectorStatus
    direction: DetectionDirection = DetectionDirection.UNKNOWN
    detection_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    provider_code: str
    provider_instrument_key: str
    market: str
    timeframe: str
    observed_metric: float | None = None
    baseline_metric: float | None = None
    threshold: float | None = None
    measured_deviation: float | None = None
    classification_coverage: float = 1.0
    unknown_ratio: float | None = None
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    confidence_category: DetectionConfidenceCategory = DetectionConfidenceCategory.INSUFFICIENT
    reason_codes: list[str] = Field(default_factory=list)
    supporting_references: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CandidateHistoryEntry(BaseModel):
    """Audit trail entry for candidate lifecycle state transitions."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    previous_status: CandidateLifecycleStatus | None = None
    new_status: CandidateLifecycleStatus
    confidence_score: float
    reason: str


class InstitutionalActivityCandidateSchema(BaseModel):
    """Deduplicated unusual activity candidate (hypothesis only, not confirmed identity)."""

    candidate_id: UUID = Field(default_factory=uuid4)
    candidate_key: str
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    market: str
    timeframe: str
    candidate_type: CandidateType
    direction: DetectionDirection
    lifecycle_status: CandidateLifecycleStatus = CandidateLifecycleStatus.DETECTED
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_category: DetectionConfidenceCategory
    first_detected_at: datetime
    last_updated_at: datetime
    source_watermark: datetime | None = None
    calculation_version: str = "2.3.3"
    evidence_categories: list[str] = Field(default_factory=list)
    evidence_records: list[DetectorEvidenceRecord] = Field(default_factory=list)
    history: list[CandidateHistoryEntry] = Field(default_factory=list)
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None
    disclaimer: str = (
        "INSTITUTIONAL_ACTIVITY_CANDIDATE: Unusual execution pattern consistent with possible "
        "institutional participation; does NOT identify institutional traders or prove intent."
    )


class InstitutionalDetectionMetrics(BaseModel):
    """Observability counters for M2.3.3 detection engine."""

    detector_executions: int = 0
    candidates_detected: int = 0
    candidates_updated: int = 0
    candidates_resolved: int = 0
    candidates_invalidated: int = 0
    detector_failures: int = 0
    insufficient_data_count: int = 0
    provider_exclusions: int = 0
    lifecycle_transitions: dict[str, int] = Field(default_factory=dict)
    confidence_distribution: dict[str, int] = Field(default_factory=dict)
    average_detection_latency_ms: float = 0.0
