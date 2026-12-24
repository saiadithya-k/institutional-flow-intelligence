"""Provider-independent Market Data Validation & Quality Engine package."""

from app.market_data.quality.candle_validator import CandleValidator
from app.market_data.quality.depth_validator import DepthValidationReport, validate_market_depth
from app.market_data.quality.duplicate_detector import DuplicateDetector
from app.market_data.quality.enums import (
    GapClassification,
    MarketSessionState,
    QualityBand,
    QualityReasonCode,
    ValidationOutcome,
)
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.market_data.quality.schemas import (
    CandleGapRecord,
    InstrumentStalenessState,
    NormalizedCandleObservation,
    NormalizedDepthLevel,
    NormalizedQuoteObservation,
    QualityDimensionScores,
    QualityOverviewMetrics,
    QualityValidationResult,
    RejectionDiagnostic,
)
from app.market_data.quality.scoring import classify_quality_band, compute_quality_score
from app.market_data.quality.sequence_tracker import SequenceTracker
from app.market_data.quality.session_validator import (
    IndianMarketSessionValidator,
    SpecialSession,
)
from app.market_data.quality.staleness_monitor import StalenessMonitor

__all__ = [
    "CandleGapRecord",
    "CandleValidator",
    "DepthValidationReport",
    "DuplicateDetector",
    "GapClassification",
    "IndianMarketSessionValidator",
    "InstrumentStalenessState",
    "MarketDataQualityEngine",
    "MarketSessionState",
    "NormalizedCandleObservation",
    "NormalizedDepthLevel",
    "NormalizedQuoteObservation",
    "QualityBand",
    "QualityDimensionScores",
    "QualityOverviewMetrics",
    "QualityReasonCode",
    "QualityValidationResult",
    "RejectionDiagnostic",
    "SequenceTracker",
    "SpecialSession",
    "StalenessMonitor",
    "ValidationOutcome",
    "classify_quality_band",
    "compute_quality_score",
    "validate_market_depth",
]
