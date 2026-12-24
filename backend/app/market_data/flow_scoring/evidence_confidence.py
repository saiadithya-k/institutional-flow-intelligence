"""Independent EVIDENCE_CONFIDENCE (0-100) and DATA_COVERAGE (0-100) with hard caps."""

from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow_scoring.enums import EvidenceConfidenceBand, ScoreStatus
from app.market_data.flow_scoring.schemas import (
    ComponentContribution,
    FlowScoringInput,
    FlowStrengthConfig,
    NormalizedFeatureSet,
)
from app.market_data.institutional.confidence import _CORRELATED_GROUP
from app.market_data.institutional.enums import DetectorStatus


def classify_confidence_band(
    score: float, config: FlowStrengthConfig
) -> EvidenceConfidenceBand:
    if score >= config.confidence_very_high_min:
        return EvidenceConfidenceBand.VERY_HIGH
    if score >= config.confidence_high_min:
        return EvidenceConfidenceBand.HIGH
    if score >= config.confidence_moderate_min:
        return EvidenceConfidenceBand.MODERATE
    if score >= config.confidence_low_min:
        return EvidenceConfidenceBand.LOW
    return EvidenceConfidenceBand.VERY_LOW


def compute_evidence_confidence(
    *,
    scoring_input: FlowScoringInput,
    features: NormalizedFeatureSet,
    score_status: ScoreStatus,
    config: FlowStrengthConfig,
) -> tuple[float, float, list[str], list[str], list[ComponentContribution]]:
    """Compute EVIDENCE_CONFIDENCE (0-100), DATA_COVERAGE (0-100), independent categories, and hard caps."""
    agg = scoring_input.aggregate
    applied_caps: list[str] = []

    # Independent evidence categories (reuse M2.3.3 correlation grouping)
    independent_cats: set[str] = set()
    detector_qualities: list[float] = []
    for ev in scoring_input.evidence:
        if ev.status == DetectorStatus.TRIGGERED:
            grp = _CORRELATED_GROUP.get(ev.evidence_category, ev.evidence_category)
            independent_cats.add(grp)
            detector_qualities.append(ev.confidence_score)

    cov = max(0.0, min(1.0, agg.classification_coverage))
    src_cov = max(0.0, min(1.0, scoring_input.source_coverage))
    elapsed = max(0.0, min(1.0, agg.elapsed_fraction))
    data_coverage = round(((cov * 0.60) + (src_cov * 0.25) + (elapsed * 0.15)) * 100.0, 2)

    if score_status in (
        ScoreStatus.INVALID,
        ScoreStatus.UNSUPPORTED_PROVIDER,
        ScoreStatus.REBUILDING,
    ):
        applied_caps.append(f"HARD_CAP_ZERO:{score_status.value}")
        return 0.0, data_coverage, sorted(independent_cats), applied_caps, []

    # Component scores in [0, 1]
    c_quality = max(0.0, min(1.0, scoring_input.quality_score))
    c_freshness = 0.25 if (score_status == ScoreStatus.STALE or scoring_input.is_stale) else 1.0
    c_class_conf = max(0.0, min(1.0, scoring_input.classification_confidence))
    c_coverage = cov
    c_unknown = 1.0 - min(1.0, max(0.0, features.unknown_ratio or 0.0))
    c_baseline = min(1.0, features.baseline_sample_count / max(1, config.min_baseline_samples))
    c_completeness = elapsed
    c_breadth = min(1.0, len(independent_cats) / 3.0) if independent_cats else 0.25
    c_detector_q = (sum(detector_qualities) / len(detector_qualities)) if detector_qualities else 0.50

    raw_weights = {
        "SOURCE_QUALITY": 0.18,
        "FRESHNESS": 0.12,
        "CLASSIFICATION_COVERAGE": 0.16,
        "CLASSIFICATION_CONFIDENCE": 0.12,
        "KNOWN_SIDE_RATIO": 0.12,
        "BASELINE_ADEQUACY": 0.12,
        "WINDOW_COMPLETENESS": 0.08,
        "INDEPENDENT_BREADTH": 0.05,
        "DETECTOR_QUALITY": 0.05,
    }
    vals = {
        "SOURCE_QUALITY": c_quality,
        "FRESHNESS": c_freshness,
        "CLASSIFICATION_COVERAGE": c_coverage,
        "CLASSIFICATION_CONFIDENCE": c_class_conf,
        "KNOWN_SIDE_RATIO": c_unknown,
        "BASELINE_ADEQUACY": c_baseline,
        "WINDOW_COMPLETENESS": c_completeness,
        "INDEPENDENT_BREADTH": c_breadth,
        "DETECTOR_QUALITY": c_detector_q,
    }

    contributions: list[ComponentContribution] = []
    raw_conf = 0.0
    for name, w in raw_weights.items():
        contrib = round(vals[name] * w * 100.0, 2)
        raw_conf += contrib
        contributions.append(
            ComponentContribution(
                component_name=f"conf_{name.lower()}",
                feature_group=name,
                target_score="EVIDENCE_CONFIDENCE",
                normalized_value=round(vals[name], 4),
                weight=w,
                weighted_contribution=contrib,
            )
        )

    conf = round(raw_conf, 2)

    # Hard caps
    if score_status == ScoreStatus.STALE or scoring_input.is_stale:
        conf = min(conf, 25.0)
        applied_caps.append("CAP_STALE_DATA_MAX_25")
    if scoring_input.has_quality_failure or scoring_input.quality_score < config.min_quality_score_for_ready:
        conf = min(conf, 35.0)
        applied_caps.append("CAP_QUALITY_FAILURE_MAX_35")
    if agg.aggregate_status in (AggregateStatus.OPEN, AggregateStatus.PROVISIONAL):
        conf = min(conf, 69.0)
        applied_caps.append("CAP_PROVISIONAL_AGGREGATE_MAX_69")
    if cov < config.min_classification_coverage:
        conf = min(conf, 39.0)
        applied_caps.append("CAP_LOW_COVERAGE_MAX_39")
    if (features.unknown_ratio or 0.0) > config.max_unknown_ratio_for_ready:
        conf = min(conf, 54.0)
        applied_caps.append("CAP_HIGH_UNKNOWN_RATIO_MAX_54")
    if not features.baseline_sufficient:
        conf = min(conf, 55.0)
        applied_caps.append("CAP_INSUFFICIENT_BASELINE_MAX_55")
    if score_status == ScoreStatus.INSUFFICIENT_DATA:
        conf = min(conf, 39.0)
        applied_caps.append("CAP_INSUFFICIENT_DATA_MAX_39")

    return (
        round(max(0.0, min(100.0, conf)), 2),
        data_coverage,
        sorted(independent_cats),
        applied_caps,
        contributions,
    )
