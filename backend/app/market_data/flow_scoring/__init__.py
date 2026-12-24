"""M2.3.4 Flow Strength Scoring Engine package."""

from app.market_data.flow_scoring.activity_intensity import (
    classify_activity_intensity_band,
    compute_activity_intensity,
)
from app.market_data.flow_scoring.directional_pressure import (
    classify_strength_band,
    compute_directional_pressures,
)
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.flow_scoring.evidence_confidence import (
    classify_confidence_band,
    compute_evidence_confidence,
)
from app.market_data.flow_scoring.explanations import build_score_explanation
from app.market_data.flow_scoring.models import (
    MarketFlowStrengthScore,
    MarketFlowStrengthScoreHistory,
    PersonalMarketFlowStrengthScore,
)
from app.market_data.flow_scoring.normalization import (
    FEATURE_DEPENDENCY_MAP,
    normalize_flow_features,
)
from app.market_data.flow_scoring.schemas import (
    ComponentContribution,
    FlowScoringInput,
    FlowStrengthConfig,
    FlowStrengthMetrics,
    FlowStrengthScoreResult,
    NormalizedFeatureSet,
)
from app.market_data.flow_scoring.scoring import FlowStrengthScoringEngine
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.flow_scoring.stability import ScoreStabilityTracker

__all__ = [
    "ActivityIntensityBand",
    "ComponentContribution",
    "EvidenceConfidenceBand",
    "FEATURE_DEPENDENCY_MAP",
    "FlowScoringInput",
    "FlowStrengthConfig",
    "FlowStrengthMetrics",
    "FlowStrengthScoreResult",
    "FlowStrengthScoringEngine",
    "FlowStrengthScoringService",
    "MarketFlowStrengthScore",
    "MarketFlowStrengthScoreHistory",
    "NormalizedFeatureSet",
    "PersonalMarketFlowStrengthScore",
    "ScoreStabilityTracker",
    "ScoreStatus",
    "StrengthBand",
    "build_score_explanation",
    "classify_activity_intensity_band",
    "classify_confidence_band",
    "classify_strength_band",
    "compute_activity_intensity",
    "compute_directional_pressures",
    "compute_evidence_confidence",
    "normalize_flow_features",
]
