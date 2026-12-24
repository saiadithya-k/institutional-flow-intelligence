"""Provider-independent schemas for trade normalization, classification, and flow summaries."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.flow.enums import (
    AggregateStatus,
    AggressorSide,
    ClassificationMethod,
    ConfidenceCategory,
    CvdResetPolicy,
    VolumeSurgeStatus,
)


class RawTradeInput(BaseModel):
    """Unnormalized genuine trade input from a verified trade-level provider adapter."""

    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    exchange: str
    source_timestamp: datetime
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    trade_price: Decimal
    trade_quantity: Decimal
    currency: str = "USD"
    source_sequence: int | None = None
    exchange_trade_id: str | None = None
    explicit_aggressor_side: str | None = None
    is_buyer_maker: bool | None = None
    bid_price_at_trade: Decimal | None = None
    ask_price_at_trade: Decimal | None = None
    quote_timestamp: datetime | None = None
    feed_mode: str = "trades"
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None
    provenance_metadata: dict[str, Any] = Field(default_factory=dict)


class NormalizedTradeObservation(BaseModel):
    """Provider-independent normalized trade observation with decimal-safe value."""

    observation_id: UUID = Field(default_factory=uuid4)
    trade_fingerprint: str
    exchange_trade_id: str | None = None
    instrument_id: int | None = None
    provider_instrument_key: str
    provider_code: str
    exchange: str
    source_timestamp: datetime
    received_timestamp: datetime
    trade_price: Decimal
    trade_quantity: Decimal
    trade_value: Decimal
    currency: str
    source_sequence: int | None = None
    explicit_aggressor_side: str | None = None
    is_buyer_maker: bool | None = None
    bid_price_at_trade: Decimal | None = None
    ask_price_at_trade: Decimal | None = None
    quote_timestamp: datetime | None = None
    feed_mode: str
    data_classification: DataClassification
    entitlement_reference: str | None = None
    provenance_metadata: dict[str, Any] = Field(default_factory=dict)


class TradeFlowClassificationResult(BaseModel):
    """Classified trade observation with confidence, signed trade value, and provenance."""

    observation_id: UUID
    trade_fingerprint: str
    exchange_trade_id: str | None = None
    instrument_id: int | None = None
    provider_instrument_key: str
    provider_code: str
    exchange: str
    source_timestamp: datetime
    received_timestamp: datetime
    trade_price: Decimal
    trade_quantity: Decimal
    trade_value: Decimal
    signed_trade_value: Decimal
    aggressor_side: AggressorSide
    classification_method: ClassificationMethod
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_category: ConfidenceCategory
    bid_price_at_trade: Decimal | None = None
    ask_price_at_trade: Decimal | None = None
    quote_timestamp: datetime | None = None
    validation_status: str = "ACCEPTED"
    evidence_notes: list[str] = Field(default_factory=list)
    data_classification: DataClassification
    entitlement_reference: str | None = None


class ProviderTradeCapability(BaseModel):
    """Documents whether a provider exposes genuine individual trade executions."""

    provider_code: str
    trade_level_supported: bool
    has_explicit_aggressor_field: bool
    notes: str


class TradeFlowSummaryResponse(BaseModel):
    """Aggregated classified trade-flow counts and decimal-safe signed values."""

    total_trades: int = 0
    buy_initiated_count: int = 0
    sell_initiated_count: int = 0
    unknown_count: int = 0
    total_trade_value: Decimal = Decimal("0")
    buy_initiated_value: Decimal = Decimal("0")
    sell_initiated_value: Decimal = Decimal("0")
    unknown_value: Decimal = Decimal("0")
    signed_trade_value: Decimal = Decimal("0")
    buy_initiated_quantity: Decimal = Decimal("0")
    sell_initiated_quantity: Decimal = Decimal("0")
    unknown_quantity: Decimal = Decimal("0")
    confidence_breakdown: dict[str, int] = Field(default_factory=dict)
    method_breakdown: dict[str, int] = Field(default_factory=dict)
    latest_observation_timestamp: datetime | None = None


class TradeFlowObservabilityMetrics(BaseModel):
    """Structured counters for trade-flow classification observability."""

    genuine_trades_received: int = 0
    successfully_normalized: int = 0
    explicit_classifications: int = 0
    quote_rule_classifications: int = 0
    tick_rule_classifications: int = 0
    combined_classifications: int = 0
    unknown_classifications: int = 0
    invalid_trades: int = 0
    duplicate_trades: int = 0
    stale_quote_comparisons: int = 0
    conflicting_evidence: int = 0


class MarketFlowAggregateSchema(BaseModel):
    """Time-windowed volume and order-flow aggregate with quality and lineage."""

    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    market: str
    timeframe: str
    window_start: datetime
    window_end: datetime
    status: AggregateStatus = AggregateStatus.OPEN
    calculation_version: str = "2.3.2"
    source_watermark: datetime | None = None
    total_trade_count: int = 0
    buy_trade_count: int = 0
    sell_trade_count: int = 0
    unknown_trade_count: int = 0
    total_quantity: Decimal = Decimal("0")
    classified_quantity: Decimal = Decimal("0")
    buy_quantity: Decimal = Decimal("0")
    sell_quantity: Decimal = Decimal("0")
    unknown_quantity: Decimal = Decimal("0")
    total_trade_value: Decimal = Decimal("0")
    buy_trade_value: Decimal = Decimal("0")
    sell_trade_value: Decimal = Decimal("0")
    unknown_trade_value: Decimal = Decimal("0")
    volume_delta: Decimal = Decimal("0")
    trade_value_delta: Decimal = Decimal("0")
    volume_imbalance: Decimal | None = None
    trade_value_imbalance: Decimal | None = None
    unknown_ratio: Decimal | None = None
    cvd_volume: Decimal = Decimal("0")
    cvd_value: Decimal = Decimal("0")
    open_price: Decimal | None = None
    high_price: Decimal | None = None
    low_price: Decimal | None = None
    close_price: Decimal | None = None
    classification_coverage: float = 1.0
    quality_warnings: list[str] = Field(default_factory=list)
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED
    entitlement_reference: str | None = None


class CvdStateSchema(BaseModel):
    """Per-instrument Cumulative Volume Delta (CVD) state."""

    provider_code: str
    provider_instrument_key: str
    market: str
    timeframe: str
    reset_policy: CvdResetPolicy
    session_key: str | None = None
    cvd_volume: Decimal = Decimal("0")
    cvd_value: Decimal = Decimal("0")
    calculation_version: str = "2.3.2"
    source_watermark: datetime | None = None
    trade_count: int = 0


class VolumeSurgeSchema(BaseModel):
    """Descriptive volume-surge comparison against historical baseline."""

    provider_code: str
    provider_instrument_key: str
    timeframe: str
    window_start: datetime
    current_classified_volume: Decimal
    normalized_current_volume: Decimal
    baseline_avg_volume: Decimal | None = None
    volume_ratio: Decimal | None = None
    pct_deviation: Decimal | None = None
    baseline_sample_count: int = 0
    status: VolumeSurgeStatus
    elapsed_fraction: float = 1.0
    note: str = "Descriptive execution volume metric only; does not prove institutional activity."


class OrderFlowAggregationMetrics(BaseModel):
    """Observability counters for M2.3.2 aggregation engine."""

    eligible_trades_processed: int = 0
    ineligible_trades_skipped: int = 0
    duplicate_trades_skipped: int = 0
    late_events_processed: int = 0
    rebuild_count: int = 0
    incomplete_aggregates: int = 0
    reconciliation_warnings: int = 0
    average_aggregation_latency_ms: float = 0.0
