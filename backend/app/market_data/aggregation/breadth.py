"""Breadth and directional participation metrics for sectors and markets."""

from app.market_data.aggregation.enums import (
    BreadthClassification,
    EntityDirection,
)
from app.market_data.aggregation.schemas import AggregationConfig, BreadthMetrics


def classify_entity_direction(
    *,
    buying_strength: float,
    selling_strength: float,
    net_bias: float,
    config: AggregationConfig,
) -> EntityDirection:
    if (
        buying_strength >= config.conflicted_dual_side_min
        and selling_strength >= config.conflicted_dual_side_min
        and abs(net_bias) < config.positive_bias_threshold
    ):
        return EntityDirection.CONFLICTED
    if net_bias >= config.positive_bias_threshold:
        return EntityDirection.POSITIVE
    if net_bias <= config.negative_bias_threshold:
        return EntityDirection.NEGATIVE
    return EntityDirection.NEUTRAL


def compute_breadth_metrics(
    *,
    directions: list[EntityDirection],
    concentration_score: float,
    config: AggregationConfig,
) -> BreadthMetrics:
    """Compute participation ratios and BreadthClassification from eligible entities only."""
    n = len(directions)
    if n == 0:
        return BreadthMetrics(breadth_classification=BreadthClassification.INSUFFICIENT_DATA)

    pos = sum(1 for d in directions if d == EntityDirection.POSITIVE)
    neg = sum(1 for d in directions if d == EntityDirection.NEGATIVE)
    neu = sum(1 for d in directions if d == EntityDirection.NEUTRAL)
    conf = sum(1 for d in directions if d == EntityDirection.CONFLICTED)

    pos_r = round(pos / n, 4)
    neg_r = round(neg / n, 4)
    neu_r = round(neu / n, 4)
    conf_r = round(conf / n, 4)
    spread = round(pos_r - neg_r, 4)

    if n < 2:
        if pos == 1:
            b_cls = BreadthClassification.NARROW_BUYING
        elif neg == 1:
            b_cls = BreadthClassification.NARROW_SELLING
        else:
            b_cls = BreadthClassification.MIXED
    elif pos_r >= config.broad_participation_min_ratio and concentration_score < config.high_concentration_threshold:
        b_cls = BreadthClassification.BROAD_BUYING
    elif neg_r >= config.broad_participation_min_ratio and concentration_score < config.high_concentration_threshold:
        b_cls = BreadthClassification.BROAD_SELLING
    elif pos_r > neg_r and pos_r >= 0.40:
        b_cls = BreadthClassification.NARROW_BUYING
    elif neg_r > pos_r and neg_r >= 0.40:
        b_cls = BreadthClassification.NARROW_SELLING
    else:
        b_cls = BreadthClassification.MIXED

    return BreadthMetrics(
        positive_count=pos,
        negative_count=neg,
        neutral_count=neu,
        conflicted_count=conf,
        eligible_count=n,
        positive_ratio=pos_r,
        negative_ratio=neg_r,
        neutral_ratio=neu_r,
        conflicted_ratio=conf_r,
        advancing_vs_declining_spread=spread,
        breadth_classification=b_cls,
    )
