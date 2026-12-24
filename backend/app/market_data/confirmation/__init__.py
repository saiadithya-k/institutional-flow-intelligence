"""M2.3.5 Multi-Timeframe Confirmation Engine package."""

from app.market_data.confirmation.agreement import compute_agreement_metrics
from app.market_data.confirmation.alignment import align_timeframe_scores
from app.market_data.confirmation.confidence import compute_confirmation_confidence
from app.market_data.confirmation.conflict import detect_conflicts
from app.market_data.confirmation.direction import classify_timeframe_direction
from app.market_data.confirmation.engine import MultiTimeframeConfirmationEngine
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    ConflictSeverity,
    ConflictType,
    TimeframeDirection,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.confirmation.explanations import build_confirmation_explanation
from app.market_data.confirmation.lifecycle import ConfirmationLifecycleTracker
from app.market_data.confirmation.models import (
    MarketFlowConfirmation,
    MarketFlowConfirmationHistory,
    PersonalMarketFlowConfirmation,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    ConfirmationLifecycleEntry,
    ConfirmationMetrics,
    ConflictRecord,
    MultiTimeframeConfirmationResult,
    TimeframeGroupBias,
    TimeframeScoreEvaluation,
)
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.confirmation.timeframe_groups import (
    GROUP_WEIGHTS,
    SUPPORTED_TIMEFRAMES,
    TIMEFRAME_GROUPS,
    TIMEFRAME_SECONDS,
    TIMEFRAME_TO_GROUP,
)

__all__ = [
    "ConfirmationCategory",
    "ConfirmationConfig",
    "ConfirmationLifecycleEntry",
    "ConfirmationLifecycleStatus",
    "ConfirmationLifecycleTracker",
    "ConfirmationMetrics",
    "ConflictRecord",
    "ConflictSeverity",
    "ConflictType",
    "GROUP_WEIGHTS",
    "MarketFlowConfirmation",
    "MarketFlowConfirmationHistory",
    "MultiTimeframeConfirmationEngine",
    "MultiTimeframeConfirmationResult",
    "MultiTimeframeConfirmationService",
    "PersonalMarketFlowConfirmation",
    "SUPPORTED_TIMEFRAMES",
    "TIMEFRAME_GROUPS",
    "TIMEFRAME_SECONDS",
    "TIMEFRAME_TO_GROUP",
    "TimeframeDirection",
    "TimeframeEligibility",
    "TimeframeGroup",
    "TimeframeGroupBias",
    "TimeframeScoreEvaluation",
    "align_timeframe_scores",
    "build_confirmation_explanation",
    "classify_timeframe_direction",
    "compute_agreement_metrics",
    "compute_confirmation_confidence",
    "detect_conflicts",
]
