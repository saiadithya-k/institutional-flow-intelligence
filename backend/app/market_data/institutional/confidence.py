"""Explainable detection-evidence confidence calculation (never institutional probability)."""

from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectorStatus,
)
from app.market_data.institutional.schemas import DetectorEvidenceRecord

_CORRELATED_GROUP: dict[str, str] = {
    "VOLUME_ANOMALY": "SIZE_SURGE",
    "VALUE_ANOMALY": "SIZE_SURGE",
}


def compute_detection_confidence(
    evidence_records: list[DetectorEvidenceRecord],
    *,
    classification_coverage: float = 1.0,
    unknown_ratio: float = 0.0,
    has_quality_failure: bool = False,
) -> tuple[float, DetectionConfidenceCategory, list[str]]:
    """Compute aggregate evidence confidence without double-counting correlated detectors."""
    if has_quality_failure or classification_coverage < 0.40:
        return 0.0, DetectionConfidenceCategory.INSUFFICIENT, []

    triggered = [e for e in evidence_records if e.status == DetectorStatus.TRIGGERED]
    if not triggered:
        return 0.0, DetectionConfidenceCategory.INSUFFICIENT, []

    independent_groups: dict[str, float] = {}
    for ev in triggered:
        grp = _CORRELATED_GROUP.get(ev.evidence_category, ev.evidence_category)
        # Take max score within a correlated group rather than summing correlated scores
        independent_groups[grp] = max(independent_groups.get(grp, 0.0), ev.confidence_score)

    base = sum(independent_groups.values()) / len(independent_groups)
    breadth_bonus = min(0.20, max(0, len(independent_groups) - 1) * 0.08)
    coverage_factor = min(1.0, max(0.4, classification_coverage))
    unknown_penalty = min(0.25, max(0.0, unknown_ratio) * 0.40)

    score = round(max(0.0, min(0.95, (base + breadth_bonus) * coverage_factor - unknown_penalty)), 4)
    if score >= 0.72 and len(independent_groups) >= 2:
        cat = DetectionConfidenceCategory.HIGH
    elif score >= 0.45:
        cat = DetectionConfidenceCategory.MEDIUM
    elif score > 0.0:
        cat = DetectionConfidenceCategory.LOW
    else:
        cat = DetectionConfidenceCategory.INSUFFICIENT

    return score, cat, sorted(independent_groups.keys())
