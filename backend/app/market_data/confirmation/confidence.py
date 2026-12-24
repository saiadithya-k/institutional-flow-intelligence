"""Confirmation evidence confidence calculation with correlation controls and hard caps."""

from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConflictSeverity,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    ConflictRecord,
    TimeframeScoreEvaluation,
)


def compute_confirmation_confidence(
    *,
    evaluations: list[TimeframeScoreEvaluation],
    conflicts: list[ConflictRecord],
    category: ConfirmationCategory,
    config: ConfirmationConfig,
) -> tuple[float, list[str]]:
    """Compute independent confirmation EVIDENCE_CONFIDENCE (0-100) with hard caps."""
    applied_caps: list[str] = []
    if category in (
        ConfirmationCategory.INVALID,
        ConfirmationCategory.UNSUPPORTED_PROVIDER,
    ):
        applied_caps.append(f"HARD_CAP_ZERO:{category.value}")
        return 0.0, applied_caps

    eligible = [e for e in evaluations if e.eligibility == TimeframeEligibility.ELIGIBLE]
    if not eligible:
        if category == ConfirmationCategory.STALE:
            applied_caps.append("CAP_STALE_MAX_25")
            return 25.0, applied_caps
        applied_caps.append("CAP_NO_ELIGIBLE_TIMEFRAMES")
        return 0.0, applied_caps

    # Group-level confidence (prevents 1m+5m nested correlation from inflating certainty)
    group_confs: list[float] = []
    for grp in (TimeframeGroup.SHORT_TERM, TimeframeGroup.MEDIUM_TERM, TimeframeGroup.LONG_TERM):
        vals = [e.evidence_confidence for e in eligible if e.group == grp and e.evidence_confidence is not None]
        if vals:
            group_confs.append(sum(vals) / len(vals))

    base_score_conf = (sum(group_confs) / len(group_confs)) if group_confs else 0.0
    breadth_factor = min(1.0, len(eligible) / 4.0)
    group_breadth_factor = min(1.0, len(group_confs) / 2.5)
    conflict_penalty = sum(c.confidence_impact for c in conflicts)

    raw = (
        base_score_conf * 0.65
        + (breadth_factor * 100.0) * 0.20
        + (group_breadth_factor * 100.0) * 0.15
        - conflict_penalty
    )
    conf = round(max(0.0, min(100.0, raw)), 2)

    # Hard caps
    if category == ConfirmationCategory.STALE:
        conf = min(conf, 25.0)
        applied_caps.append("CAP_STALE_MAX_25")
    if len(eligible) < 2:
        conf = min(conf, 39.0)
        applied_caps.append("CAP_SINGLE_TIMEFRAME_MAX_39")
    elif len(eligible) < config.min_eligible_for_confirmed:
        conf = min(conf, 55.0)
        applied_caps.append("CAP_INSUFFICIENT_BREADTH_MAX_55")

    if any(c.severity == ConflictSeverity.SEVERE for c in conflicts):
        conf = min(conf, 49.0)
        applied_caps.append("CAP_SEVERE_CONFLICT_MAX_49")

    if any(e.eligibility == TimeframeEligibility.STALE for e in evaluations):
        conf = min(conf, 69.0)
        applied_caps.append("CAP_PARTIAL_STALE_MAX_69")

    return round(max(0.0, min(100.0, conf)), 2), applied_caps
