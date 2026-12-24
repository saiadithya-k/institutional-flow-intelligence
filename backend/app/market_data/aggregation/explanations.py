"""Deterministic explanation builders for sector and market aggregations."""

from app.market_data.aggregation.enums import AggregationStatus, WeightingMode
from app.market_data.aggregation.schemas import (
    BreadthMetrics,
    ConcentrationMetrics,
    ContributorSummary,
    ExcludedObservation,
    TimeframeAggregationSummary,
)


def build_sector_explanation(
    *,
    sector_name: str,
    status: AggregationStatus,
    weighting_mode: WeightingMode,
    buying: float,
    selling: float,
    net_bias: float,
    confidence: float,
    coverage: float,
    breadth: BreadthMetrics,
    concentration: ConcentrationMetrics,
    tf_summary: TimeframeAggregationSummary,
    pos_contribs: list[ContributorSummary],
    neg_contribs: list[ContributorSummary],
    excluded: list[ExcludedObservation],
) -> str:
    if status in (AggregationStatus.INSUFFICIENT_DATA, AggregationStatus.UNSUPPORTED_PROVIDER, AggregationStatus.INVALID):
        return (
            f"Sector '{sector_name}' aggregation status is {status.value} "
            f"(coverage={coverage:.1%}, excluded={len(excluded)}); directional conclusions suppressed."
        )
    parts = [
        f"Sector '{sector_name}' ({status.value}, weighting={weighting_mode.value}): "
        f"buying={buying:.1f}, selling={selling:.1f}, net_bias={net_bias:+.1f}, confidence={confidence:.1f}/100.",
        f"Breadth is {breadth.breadth_classification.value} ({breadth.positive_count} positive, "
        f"{breadth.negative_count} negative, {breadth.neutral_count} neutral, {breadth.conflicted_count} conflicted).",
        f"Concentration score={concentration.concentration_score:.1f}/100 "
        f"(largest_share={concentration.largest_contributor_share:.1%}, dispersion={concentration.dispersion_score:.1f}).",
    ]
    if pos_contribs:
        parts.append("Top positive: " + ", ".join(f"{c.entity_key} ({c.net_directional_bias:+.1f})" for c in pos_contribs[:3]) + ".")
    if neg_contribs:
        parts.append("Top negative: " + ", ".join(f"{c.entity_key} ({c.net_directional_bias:+.1f})" for c in neg_contribs[:3]) + ".")
    if tf_summary.disagreements:
        parts.append("Timeframe flags: " + ", ".join(tf_summary.disagreements) + ".")
    if excluded:
        parts.append(f"Excluded observations: {len(excluded)}.")
    parts.append("Note: Aggregated metrics reflect observed market-flow activity and do not prove institutional ownership or intent.")
    return " ".join(parts)


def build_market_explanation(
    *,
    market: str,
    status: AggregationStatus,
    weighting_mode: WeightingMode,
    buying: float,
    selling: float,
    net_bias: float,
    confidence: float,
    coverage: float,
    breadth: BreadthMetrics,
    concentration: ConcentrationMetrics,
    tf_summary: TimeframeAggregationSummary,
    pos_sectors: list[ContributorSummary],
    neg_sectors: list[ContributorSummary],
    excluded: list[ExcludedObservation],
) -> str:
    if status in (AggregationStatus.INSUFFICIENT_DATA, AggregationStatus.UNSUPPORTED_PROVIDER, AggregationStatus.INVALID):
        return (
            f"Market '{market}' aggregation status is {status.value} "
            f"(coverage={coverage:.1%}, excluded={len(excluded)}); directional conclusions suppressed."
        )
    parts = [
        f"Market '{market}' ({status.value}, weighting={weighting_mode.value}): "
        f"buying={buying:.1f}, selling={selling:.1f}, net_bias={net_bias:+.1f}, confidence={confidence:.1f}/100.",
        f"Sector breadth is {breadth.breadth_classification.value} ({breadth.positive_count} positive, "
        f"{breadth.negative_count} negative, {breadth.neutral_count} neutral, {breadth.conflicted_count} conflicted).",
        f"Market concentration={concentration.concentration_score:.1f}/100 "
        f"(largest_sector_share={concentration.largest_contributor_share:.1%}, dispersion={concentration.dispersion_score:.1f}).",
    ]
    if pos_sectors:
        parts.append("Leading sectors: " + ", ".join(f"{s.entity_key} ({s.net_directional_bias:+.1f})" for s in pos_sectors[:3]) + ".")
    if neg_sectors:
        parts.append("Lagging sectors: " + ", ".join(f"{s.entity_key} ({s.net_directional_bias:+.1f})" for s in neg_sectors[:3]) + ".")
    if tf_summary.disagreements:
        parts.append("Timeframe flags: " + ", ".join(tf_summary.disagreements) + ".")
    parts.append("Note: Market-wide flow breadth does not represent confirmed institutional investment.")
    return " ".join(parts)
