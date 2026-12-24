"""Reuses M2.3.5 multi-timeframe confirmation outputs at sector and market levels."""

from app.market_data.aggregation.schemas import TimeframeAggregationSummary
from app.market_data.confirmation.enums import TimeframeDirection
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult


def _majority_direction(dirs: list[TimeframeDirection]) -> TimeframeDirection:
    valid = [d for d in dirs if d != TimeframeDirection.UNKNOWN]
    if not valid:
        return TimeframeDirection.UNKNOWN
    buy_c = sum(1 for d in valid if d == TimeframeDirection.BUY)
    sell_c = sum(1 for d in valid if d == TimeframeDirection.SELL)
    conf_c = sum(1 for d in valid if d == TimeframeDirection.CONFLICTED)
    if (buy_c > 0 and sell_c > 0) or conf_c > len(valid) / 2.0:
        return TimeframeDirection.CONFLICTED
    if buy_c > sell_c and buy_c >= len(valid) / 2.0:
        return TimeframeDirection.BUY
    if sell_c > buy_c and sell_c >= len(valid) / 2.0:
        return TimeframeDirection.SELL
    return TimeframeDirection.NEUTRAL


def aggregate_timeframe_confirmations(
    *,
    confirmations: list[MultiTimeframeConfirmationResult],
    weights: list[float],
    activity_intensity: float,
    high_activity_threshold: float = 60.0,
) -> TimeframeAggregationSummary:
    """Aggregate existing M2.3.5 horizon biases without duplicating M2.3.5 logic."""
    if not confirmations:
        return TimeframeAggregationSummary()

    st_dirs = [c.short_term_bias.direction for c in confirmations]
    mt_dirs = [c.medium_term_bias.direction for c in confirmations]
    lt_dirs = [c.long_term_bias.direction for c in confirmations]

    st_dir = _majority_direction(st_dirs)
    mt_dir = _majority_direction(mt_dirs)
    lt_dir = _majority_direction(lt_dirs)

    if len(weights) == len(confirmations) and sum(weights) > 0:
        w_sum = sum(weights)
        conf_str = round(
            sum(c.overall_confirmation_strength * (w / w_sum) for c, w in zip(confirmations, weights)),
            2,
        )
    else:
        conf_str = round(
            sum(c.overall_confirmation_strength for c in confirmations) / len(confirmations),
            2,
        )

    disagreements: list[str] = []
    if (
        (st_dir == TimeframeDirection.BUY and lt_dir == TimeframeDirection.SELL)
        or (st_dir == TimeframeDirection.SELL and lt_dir == TimeframeDirection.BUY)
        or st_dir == TimeframeDirection.CONFLICTED
        or lt_dir == TimeframeDirection.CONFLICTED
    ):
        disagreements.append("TIMEFRAME_DISAGREEMENT")

    if st_dir in (TimeframeDirection.BUY, TimeframeDirection.SELL) and lt_dir in (
        TimeframeDirection.NEUTRAL,
        TimeframeDirection.UNKNOWN,
    ) and mt_dir in (TimeframeDirection.NEUTRAL, TimeframeDirection.UNKNOWN):
        disagreements.append("SHORT_TERM_WITHOUT_LONG_SUPPORT")

    if activity_intensity >= high_activity_threshold and st_dir in (
        TimeframeDirection.NEUTRAL,
        TimeframeDirection.CONFLICTED,
    ):
        disagreements.append("HIGH_ACTIVITY_WEAK_DIRECTIONAL_AGREEMENT")

    return TimeframeAggregationSummary(
        short_term_direction=st_dir,
        medium_term_direction=mt_dir,
        long_term_direction=lt_dir,
        aggregated_confirmation_strength=conf_str,
        disagreements=disagreements,
    )
