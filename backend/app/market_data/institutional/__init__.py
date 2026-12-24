"""M2.3.3 Institutional Activity Detection Engine package."""

from app.market_data.institutional.models import (
    InstitutionalActivityCandidate,
    InstitutionalActivityEvidence,
    InstitutionalActivityHistory,
    PersonalInstitutionalActivityCandidate,
)
from app.market_data.institutional.accumulation_distribution import (
    detect_accumulation_distribution,
)
from app.market_data.institutional.confidence import compute_detection_confidence
from app.market_data.institutional.engine import InstitutionalActivityEngine
from app.market_data.institutional.enums import (
    AccumulationPattern,
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
    DivergenceCategory,
)
from app.market_data.institutional.large_trade import detect_large_trades
from app.market_data.institutional.price_flow_divergence import (
    detect_price_flow_divergence,
)
from app.market_data.institutional.repeated_activity import (
    DirectionalBurst,
    detect_repeated_activity,
    segment_directional_bursts,
)
from app.market_data.institutional.schemas import (
    CandidateHistoryEntry,
    DetectionInputContract,
    DetectorEvidenceRecord,
    InstitutionalActivityCandidateSchema,
    InstitutionalDetectionMetrics,
)
from app.market_data.institutional.service import InstitutionalActivityService
from app.market_data.institutional.sustained_flow import detect_sustained_flow
from app.market_data.institutional.value_anomaly import detect_value_anomaly
from app.market_data.institutional.volume_anomaly import detect_volume_anomaly

__all__ = [
    "AccumulationPattern",
    "CandidateHistoryEntry",
    "CandidateLifecycleStatus",
    "CandidateType",
    "DetectionConfidenceCategory",
    "DetectionDirection",
    "DetectionInputContract",
    "DetectorEvidenceRecord",
    "DetectorStatus",
    "DirectionalBurst",
    "DivergenceCategory",
    "InstitutionalActivityCandidate",
    "InstitutionalActivityCandidateSchema",
    "InstitutionalActivityEngine",
    "InstitutionalActivityEvidence",
    "InstitutionalActivityHistory",
    "InstitutionalActivityService",
    "InstitutionalDetectionMetrics",
    "PersonalInstitutionalActivityCandidate",
    "compute_detection_confidence",
    "detect_accumulation_distribution",
    "detect_large_trades",
    "detect_price_flow_divergence",
    "detect_repeated_activity",
    "detect_sustained_flow",
    "detect_value_anomaly",
    "detect_volume_anomaly",
    "segment_directional_bursts",
]
