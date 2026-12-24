"""Detector G: Multi-evidence rule-based accumulation/distribution hypothesis detector."""

from app.market_data.institutional.enums import (
    AccumulationPattern,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)

# Group correlated volume & value anomalies into a single independent category
_INDEPENDENT_GROUP: dict[str, str] = {
    "VOLUME_ANOMALY": "SIZE_SURGE",
    "VALUE_ANOMALY": "SIZE_SURGE",
    "SUSTAINED_FLOW": "SUSTAINED_FLOW",
    "LARGE_TRADE_ACTIVITY": "LARGE_TRADE_ACTIVITY",
    "REPEATED_ACTIVITY": "REPEATED_ACTIVITY",
    "PRICE_FLOW_DIVERGENCE": "PRICE_FLOW_DIVERGENCE",
}


def detect_accumulation_distribution(
    window: DetectionInputContract,
    evidence_records: list[DetectorEvidenceRecord],
    *,
    min_independent_categories: int = 2,
) -> tuple[AccumulationPattern, DetectorEvidenceRecord]:
    """Formulate POSSIBLE_ACCUMULATION / POSSIBLE_DISTRIBUTION hypotheses from >=2 independent categories."""
    triggered = [e for e in evidence_records if e.status == DetectorStatus.TRIGGERED]
    insufficient = [e for e in evidence_records if e.status == DetectorStatus.INSUFFICIENT_DATA]

    buy_groups: set[str] = set()
    sell_groups: set[str] = set()
    for ev in triggered:
        grp = _INDEPENDENT_GROUP.get(ev.evidence_category, ev.evidence_category)
        if ev.direction == DetectionDirection.BUY_SIDE:
            buy_groups.add(grp)
        elif ev.direction == DetectionDirection.SELL_SIDE:
            sell_groups.add(grp)

    if len(buy_groups) >= min_independent_categories and len(buy_groups) > len(sell_groups):
        pattern = AccumulationPattern.POSSIBLE_ACCUMULATION
        direction = DetectionDirection.BUY_SIDE
        status = DetectorStatus.TRIGGERED
        groups = sorted(buy_groups)
        conf = min(0.85, 0.50 + len(buy_groups) * 0.10)
        cat = DetectionConfidenceCategory.HIGH if conf >= 0.75 else DetectionConfidenceCategory.MEDIUM
    elif len(sell_groups) >= min_independent_categories and len(sell_groups) > len(buy_groups):
        pattern = AccumulationPattern.POSSIBLE_DISTRIBUTION
        direction = DetectionDirection.SELL_SIDE
        status = DetectorStatus.TRIGGERED
        groups = sorted(sell_groups)
        conf = min(0.85, 0.50 + len(sell_groups) * 0.10)
        cat = DetectionConfidenceCategory.HIGH if conf >= 0.75 else DetectionConfidenceCategory.MEDIUM
    elif not triggered and len(insufficient) == len(evidence_records):
        pattern = AccumulationPattern.INSUFFICIENT_DATA
        direction = DetectionDirection.UNKNOWN
        status = DetectorStatus.INSUFFICIENT_DATA
        groups = []
        conf = 0.0
        cat = DetectionConfidenceCategory.INSUFFICIENT
    else:
        pattern = AccumulationPattern.NO_CLEAR_PATTERN
        direction = DetectionDirection.NEUTRAL
        status = DetectorStatus.NOT_TRIGGERED
        groups = sorted(buy_groups | sell_groups)
        conf = 0.0
        cat = DetectionConfidenceCategory.INSUFFICIENT

    record = DetectorEvidenceRecord(
        detector_name="accumulation_distribution",
        evidence_category="ACCUMULATION_DISTRIBUTION_HYPOTHESIS",
        status=status,
        direction=direction,
        provider_code=window.provider_code,
        provider_instrument_key=window.provider_instrument_key,
        market=window.market,
        timeframe=window.timeframe,
        observed_metric=float(len(groups)),
        threshold=float(min_independent_categories),
        classification_coverage=window.classification_coverage,
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=[pattern.value],
        metadata={"independent_groups": groups, "is_hypothesis_only": True},
    )
    return pattern, record
