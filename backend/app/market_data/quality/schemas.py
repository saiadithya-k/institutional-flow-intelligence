"""Provider-independent schemas for market data validation, quality scoring, and diagnostics."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataClassification
from app.market_data.quality.enums import (
    GapClassification,
    MarketSessionState,
    QualityBand,
    QualityReasonCode,
    ValidationOutcome,
)


class NormalizedDepthLevel(BaseModel):
    """Provider-independent bid/ask depth level."""

    bid_price: float | Decimal = 0
    bid_quantity: int = 0
    ask_price: float | Decimal = 0
    ask_quantity: int = 0


class NormalizedQuoteObservation(BaseModel):
    """Provider-independent quote/tick observation passed into MarketDataQualityEngine."""

    observation_id: UUID = Field(default_factory=uuid4)
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    exchange_code: str = "NSE"
    segment: str = "NSE_EQ"
    feed_mode: str = "ltpc"
    event_type: str = "quote"
    sequence_id: int | None = None
    # Tells trades apart that have the same time and price.
    trade_key: str | None = None
    ltp: float | Decimal | None = None
    bid_price: float | Decimal | None = None
    ask_price: float | Decimal | None = None
    bid_quantity: int | None = None
    ask_quantity: int | None = None
    ltq: int | None = None
    volume_traded_today: int | None = None
    tick_size: Decimal | None = None
    depth: list[NormalizedDepthLevel] = Field(default_factory=list)
    source_timestamp_utc: datetime | None = None
    exchange_local_timestamp: str | None = None
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PERSONAL_RESTRICTED
    entitlement_reference: str | None = None
    is_low_activity: bool = False


class NormalizedCandleObservation(BaseModel):
    """Provider-independent OHLCV candle observation passed into MarketDataQualityEngine."""

    observation_id: UUID = Field(default_factory=uuid4)
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    exchange_code: str = "NSE"
    segment: str = "NSE_EQ"
    timeframe: str
    open_time_utc: datetime
    exchange_local_timestamp: str | None = None
    open: float | Decimal
    high: float | Decimal
    low: float | Decimal
    close: float | Decimal
    volume: int
    open_interest: int = 0
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PERSONAL_RESTRICTED
    entitlement_reference: str | None = None


class QualityDimensionScores(BaseModel):
    """Individual 0-100 dimension scores contributing to overall quality."""

    price_validity: float = 100.0
    quantity_validity: float = 100.0
    timestamp_validity: float = 100.0
    freshness: float = 100.0
    sequence_integrity: float = 100.0
    duplicate_rate: float = 100.0
    depth_consistency: float = 100.0
    candle_integrity: float = 100.0
    instrument_mapping: float = 100.0
    session_consistency: float = 100.0


class QualityValidationResult(BaseModel):
    """Structured, reproducible validation output for a single observation."""

    observation_id: UUID
    provider_code: str
    instrument_id: int | None = None
    provider_instrument_key: str
    quality_score: float = Field(ge=0.0, le=100.0)
    quality_band: QualityBand
    dimension_scores: QualityDimensionScores
    outcome: ValidationOutcome
    reason_codes: list[QualityReasonCode] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    spread: float | None = None
    session_state: MarketSessionState = MarketSessionState.UNKNOWN
    validation_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PERSONAL_RESTRICTED
    entitlement_reference: str | None = None


class CandleGapRecord(BaseModel):
    """Classified gap between expected candle intervals."""

    instrument_key: str
    timeframe: str
    expected_open_utc: datetime
    classification: GapClassification
    reason: str


class RejectionDiagnostic(BaseModel):
    """Compact diagnostic record for a rejected/duplicate/stale/out-of-order observation."""

    observation_id: UUID
    provider_code: str
    provider_instrument_key: str
    outcome: ValidationOutcome
    reason_codes: list[QualityReasonCode]
    quality_score: float
    warnings: list[str] = Field(default_factory=list)
    validation_timestamp: datetime


class InstrumentStalenessState(BaseModel):
    """Per-instrument feed freshness and connection tracking."""

    provider_code: str
    provider_instrument_key: str
    feed_mode: str = "ltpc"
    is_low_activity: bool = False
    last_received_at: datetime | None = None
    last_valid_quote_at: datetime | None = None
    last_valid_depth_at: datetime | None = None
    is_stale: bool = False
    staleness_reason: str | None = None


class QualityOverviewMetrics(BaseModel):
    """Bounded observability counters and aggregate quality summary."""

    total_received: int = 0
    accepted: int = 0
    accepted_with_warnings: int = 0
    rejected: int = 0
    duplicate: int = 0
    out_of_order: int = 0
    stale_observations: int = 0
    invalid_candles: int = 0
    invalid_depth_snapshots: int = 0
    feed_interruptions: int = 0
    average_validation_latency_ms: float = 0.0
    overall_quality_score: float = 100.0
    per_provider_scores: dict[str, float] = Field(default_factory=dict)
    per_instrument_scores: dict[str, float] = Field(default_factory=dict)
    top_rejection_reasons: dict[str, int] = Field(default_factory=dict)
    extra: dict[str, Any] = Field(default_factory=dict)
