"""Per-timeframe direction classification from M2.3.4 scores."""

from app.market_data.confirmation.enums import (
    TimeframeDirection,
    TimeframeEligibility,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    TimeframeScoreEvaluation,
)


def classify_timeframe_direction(
    ev: TimeframeScoreEvaluation,
    config: ConfirmationConfig,
) -> TimeframeScoreEvaluation:
    """Classify a single aligned timeframe into BUY, SELL, NEUTRAL, CONFLICTED, or UNKNOWN."""
    if ev.eligibility != TimeframeEligibility.ELIGIBLE:
        return ev.model_copy(update={"direction": TimeframeDirection.UNKNOWN})

    if (
        ev.buying_strength is None
        or ev.selling_strength is None
        or ev.net_directional_bias is None
    ):
        return ev.model_copy(
            update={
                "direction": TimeframeDirection.UNKNOWN,
                "reason_codes": ev.reason_codes + ["MISSING_DIRECTIONAL_SCORES"],
            }
        )

    buy_s = ev.buying_strength
    sell_s = ev.selling_strength
    bias = ev.net_directional_bias
    reasons = list(ev.reason_codes)

    if (
        buy_s >= config.conflict_dual_side_min
        and sell_s >= config.conflict_dual_side_min
        and abs(bias) < config.direction_net_bias_threshold
    ):
        direction = TimeframeDirection.CONFLICTED
        reasons.append("DUAL_SIDE_HIGH_PRESSURE_CONFLICT")
    elif bias >= config.direction_net_bias_threshold and buy_s >= config.direction_min_side_strength:
        direction = TimeframeDirection.BUY
        reasons.append("BUY_PRESSURE_DOMINANT")
    elif bias <= -config.direction_net_bias_threshold and sell_s >= config.direction_min_side_strength:
        direction = TimeframeDirection.SELL
        reasons.append("SELL_PRESSURE_DOMINANT")
    else:
        direction = TimeframeDirection.NEUTRAL
        reasons.append("BALANCED_OR_WEAK_DIRECTIONAL_BIAS")

    if (ev.activity_intensity or 0.0) >= config.high_activity_threshold and direction == TimeframeDirection.NEUTRAL:
        reasons.append("HIGH_ACTIVITY_NEUTRAL_DIRECTION")

    return ev.model_copy(update={"direction": direction, "reason_codes": reasons})
