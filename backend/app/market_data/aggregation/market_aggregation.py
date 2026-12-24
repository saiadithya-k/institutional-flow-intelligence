"""Deterministic market-level aggregation across eligible sectors."""

from datetime import datetime, timezone

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.breadth import (
    classify_entity_direction,
    compute_breadth_metrics,
)
from app.market_data.aggregation.concentration import compute_concentration_and_dispersion
from app.market_data.aggregation.enums import (
    AggregationStatus,
    EntityDirection,
    ExclusionReason,
    WeightingMode,
)
from app.market_data.aggregation.explanations import build_market_explanation
from app.market_data.aggregation.schemas import (
    AggregationConfig,
    BreadthMetrics,
    ConcentrationMetrics,
    ContributorSummary,
    ExcludedObservation,
    MarketAggregationResult,
    SectorAggregationResult,
    TimeframeAggregationSummary,
)
from app.market_data.aggregation.weighting import compute_capped_weights
from app.market_data.confirmation.enums import TimeframeDirection


def aggregate_market(
    *,
    market: str,
    currency: str,
    timeframe: str,
    provider_code: str,
    evaluation_cutoff: datetime,
    sector_results: list[SectorAggregationResult],
    expected_instrument_count: int,
    classified_instrument_count: int,
    eligible_instrument_count: int,
    exclusion_counts: dict[str, int],
    excluded_observations: list[ExcludedObservation],
    config: AggregationConfig,
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    entitlement_reference: str | None = None,
) -> MarketAggregationResult:
    """Aggregate eligible sector results into an independent market-level summary."""
    cutoff_utc = (
        evaluation_cutoff
        if evaluation_cutoff.tzinfo is not None
        else evaluation_cutoff.replace(tzinfo=timezone.utc)
    )
    eligible_sectors = [
        s
        for s in sector_results
        if s.status in (AggregationStatus.READY, AggregationStatus.DEGRADED)
        and s.eligible_company_count > 0
    ]

    exp_inst = max(expected_instrument_count, eligible_instrument_count)
    cls_cov = round(classified_instrument_count / exp_inst, 4) if exp_inst > 0 else 0.0
    data_cov = round(eligible_instrument_count / exp_inst, 4) if exp_inst > 0 else 0.0
    reason_codes: list[str] = []

    if not eligible_sectors:
        if exclusion_counts.get("unsupported", 0) > 0 and eligible_instrument_count == 0:
            status = AggregationStatus.UNSUPPORTED_PROVIDER
            reason_codes.append("UNSUPPORTED_PROVIDER")
        elif exclusion_counts.get("invalid", 0) > 0 and eligible_instrument_count == 0:
            status = AggregationStatus.INVALID
            reason_codes.append("ALL_INPUTS_INVALID")
        else:
            status = AggregationStatus.INSUFFICIENT_DATA
            reason_codes.append("NO_ELIGIBLE_SECTORS")
        return MarketAggregationResult(
            aggregation_key=f"{provider_code}:{market}:{timeframe}:{cutoff_utc.isoformat()}",
            market=market,
            currency=currency,
            timeframe=timeframe,
            provider_code=provider_code,
            evaluation_cutoff=cutoff_utc,
            status=status,
            weighting_mode=WeightingMode.EQUAL_WEIGHT,
            market_buying_strength=0.0,
            market_selling_strength=0.0,
            market_net_directional_bias=0.0,
            market_activity_intensity=0.0,
            market_evidence_confidence=0.0,
            market_confirmation_strength=0.0,
            breadth=BreadthMetrics(),
            concentration=ConcentrationMetrics(),
            timeframe_summary=TimeframeAggregationSummary(),
            expected_instrument_count=exp_inst,
            classified_instrument_count=classified_instrument_count,
            eligible_instrument_count=eligible_instrument_count,
            missing_instrument_count=exclusion_counts.get("missing", 0),
            stale_instrument_count=exclusion_counts.get("stale", 0),
            invalid_instrument_count=exclusion_counts.get("invalid", 0),
            unsupported_instrument_count=exclusion_counts.get("unsupported", 0),
            eligible_sector_count=0,
            classification_coverage=cls_cov,
            data_coverage=data_cov,
            sector_results=sector_results,
            excluded_observations=excluded_observations,
            reason_codes=reason_codes,
            explanation=build_market_explanation(
                market=market,
                status=status,
                weighting_mode=WeightingMode.EQUAL_WEIGHT,
                buying=0.0,
                selling=0.0,
                net_bias=0.0,
                confidence=0.0,
                coverage=data_cov,
                breadth=BreadthMetrics(),
                concentration=ConcentrationMetrics(),
                tf_summary=TimeframeAggregationSummary(),
                pos_sectors=[],
                neg_sectors=[],
                excluded=excluded_observations,
            ),
            calculation_version=config.calculation_version,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

    # Weight sectors by eligible company count (capped by max_sector_weight)
    weights, actual_mode, cap_applied = compute_capped_weights(
        raw_values=[float(s.eligible_company_count) for s in eligible_sectors],
        requested_mode=WeightingMode.MARKET_CAP_CAPPED,
        max_weight=config.max_sector_weight,
    )
    # Report EQUAL_WEIGHT cleanly since raw_values are eligible counts rather than market caps
    actual_mode = WeightingMode.EQUAL_WEIGHT
    if cap_applied:
        reason_codes.append("SECTOR_WEIGHT_CAP_APPLIED")

    buying = 0.0
    selling = 0.0
    intensity = 0.0
    raw_conf = 0.0
    conf_str = 0.0
    directions: list[EntityDirection] = []
    net_biases: list[float] = []
    weighted_abs: list[float] = []
    sector_contribs: list[ContributorSummary] = []
    watermarks: list[datetime] = []

    for sec, w in zip(eligible_sectors, weights):
        buying += sec.sector_buying_strength * w
        selling += sec.sector_selling_strength * w
        intensity += sec.sector_activity_intensity * w
        raw_conf += sec.sector_evidence_confidence * w
        conf_str += sec.sector_confirmation_strength * w

        d = classify_entity_direction(
            buying_strength=sec.sector_buying_strength,
            selling_strength=sec.sector_selling_strength,
            net_bias=sec.sector_net_directional_bias,
            config=config,
        )
        directions.append(d)
        net_biases.append(sec.sector_net_directional_bias)
        w_bias = round(sec.sector_net_directional_bias * w, 2)
        weighted_abs.append(abs(w_bias) if abs(w_bias) > 0 else w * 10.0)
        sector_contribs.append(
            ContributorSummary(
                entity_key=sec.sector_id,
                entity_name=sec.sector_name,
                direction=d,
                net_directional_bias=sec.sector_net_directional_bias,
                buying_strength=sec.sector_buying_strength,
                selling_strength=sec.sector_selling_strength,
                weight=round(w, 4),
                weighted_bias_contribution=w_bias,
            )
        )
        if sec.source_watermark is not None:
            watermarks.append(sec.source_watermark)

    buying = round(max(0.0, min(100.0, buying)), 2)
    selling = round(max(0.0, min(100.0, selling)), 2)
    net_bias = round(max(-100.0, min(100.0, buying - selling)), 2)
    intensity = round(max(0.0, min(100.0, intensity)), 2)
    conf_str = round(max(0.0, min(100.0, conf_str)), 2)

    concentration = compute_concentration_and_dispersion(
        weighted_abs_contributions=weighted_abs,
        net_biases=net_biases,
    )
    breadth = compute_breadth_metrics(
        directions=directions,
        concentration_score=concentration.concentration_score,
        config=config,
    )

    # Aggregate timeframe flags across sectors + detect sector vs market conflict
    disagreements: list[str] = []
    for sec in eligible_sectors:
        for flag in sec.timeframe_summary.disagreements:
            if flag not in disagreements:
                disagreements.append(flag)
    mkt_dir = EntityDirection.POSITIVE if net_bias >= config.positive_bias_threshold else (
        EntityDirection.NEGATIVE if net_bias <= config.negative_bias_threshold else EntityDirection.NEUTRAL
    )
    if mkt_dir in (EntityDirection.POSITIVE, EntityDirection.NEGATIVE):
        opposing = [
            d for d in directions
            if d in (EntityDirection.POSITIVE, EntityDirection.NEGATIVE) and d != mkt_dir
        ]
        if opposing:
            disagreements.append("SECTOR_VS_MARKET_CONFLICT")

    st_dirs = [s.timeframe_summary.short_term_direction for s in eligible_sectors]
    mt_dirs = [s.timeframe_summary.medium_term_direction for s in eligible_sectors]
    lt_dirs = [s.timeframe_summary.long_term_direction for s in eligible_sectors]
    from app.market_data.aggregation.timeframe_aggregation import _majority_direction

    tf_summary = TimeframeAggregationSummary(
        short_term_direction=_majority_direction(st_dirs),
        medium_term_direction=_majority_direction(mt_dirs),
        long_term_direction=_majority_direction(lt_dirs),
        aggregated_confirmation_strength=conf_str,
        disagreements=disagreements,
    )

    cov_factor = min(1.0, max(0.35, data_cov))
    conf = round(max(0.0, min(100.0, raw_conf * cov_factor)), 2)
    if len(eligible_sectors) < config.min_eligible_sectors_for_ready:
        conf = min(conf, 55.0)
        reason_codes.append("SINGLE_SECTOR_MARKET_CAP")

    if data_cov < config.min_data_coverage_for_ready or cls_cov < config.min_classification_coverage_for_ready:
        status = AggregationStatus.INSUFFICIENT_DATA
        reason_codes.append("INSUFFICIENT_COVERAGE")
    elif len(eligible_sectors) < config.min_eligible_sectors_for_ready or excluded_observations:
        status = AggregationStatus.DEGRADED if data_cov < 0.70 or len(eligible_sectors) < config.min_eligible_sectors_for_ready else AggregationStatus.READY
    else:
        status = AggregationStatus.READY

    pos_sectors = sorted(
        [s for s in sector_contribs if s.net_directional_bias > 0],
        key=lambda c: c.weighted_bias_contribution,
        reverse=True,
    )[:5]
    neg_sectors = sorted(
        [s for s in sector_contribs if s.net_directional_bias < 0],
        key=lambda c: c.weighted_bias_contribution,
    )[:5]

    explanation = build_market_explanation(
        market=market,
        status=status,
        weighting_mode=actual_mode,
        buying=buying,
        selling=selling,
        net_bias=net_bias,
        confidence=conf,
        coverage=data_cov,
        breadth=breadth,
        concentration=concentration,
        tf_summary=tf_summary,
        pos_sectors=pos_sectors,
        neg_sectors=neg_sectors,
        excluded=excluded_observations,
    )

    return MarketAggregationResult(
        aggregation_key=f"{provider_code}:{market}:{timeframe}:{cutoff_utc.isoformat()}",
        market=market,
        currency=currency,
        timeframe=timeframe,
        provider_code=provider_code,
        evaluation_cutoff=cutoff_utc,
        status=status,
        weighting_mode=actual_mode,
        market_buying_strength=buying,
        market_selling_strength=selling,
        market_net_directional_bias=net_bias,
        market_activity_intensity=intensity,
        market_evidence_confidence=conf,
        market_confirmation_strength=conf_str,
        breadth=breadth,
        concentration=concentration,
        timeframe_summary=tf_summary,
        expected_instrument_count=exp_inst,
        classified_instrument_count=classified_instrument_count,
        eligible_instrument_count=eligible_instrument_count,
        missing_instrument_count=exclusion_counts.get("missing", 0),
        stale_instrument_count=exclusion_counts.get("stale", 0),
        invalid_instrument_count=exclusion_counts.get("invalid", 0),
        unsupported_instrument_count=exclusion_counts.get("unsupported", 0),
        eligible_sector_count=len(eligible_sectors),
        classification_coverage=cls_cov,
        data_coverage=data_cov,
        top_positive_sectors=pos_sectors,
        top_negative_sectors=neg_sectors,
        sector_results=sector_results,
        excluded_observations=excluded_observations,
        reason_codes=reason_codes,
        explanation=explanation,
        source_watermark=max(watermarks) if watermarks else None,
        calculation_version=config.calculation_version,
        data_classification=data_classification,
        entitlement_reference=entitlement_reference,
    )
