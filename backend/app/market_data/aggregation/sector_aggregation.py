"""Deterministic sector-level aggregation from M2.3.4 scores and M2.3.5 confirmations."""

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
from app.market_data.aggregation.explanations import build_sector_explanation
from app.market_data.aggregation.schemas import (
    AggregationConfig,
    BreadthMetrics,
    CompanyFlowInput,
    ConcentrationMetrics,
    ContributorSummary,
    ExcludedObservation,
    SectorAggregationResult,
    TimeframeAggregationSummary,
)
from app.market_data.aggregation.timeframe_aggregation import aggregate_timeframe_confirmations
from app.market_data.aggregation.weighting import compute_capped_weights


def aggregate_sector(
    *,
    sector_id: str,
    sector_name: str,
    market: str,
    currency: str,
    timeframe: str,
    provider_code: str,
    evaluation_cutoff: datetime,
    expected_company_count: int,
    classified_company_count: int,
    eligible_inputs: list[CompanyFlowInput],
    excluded_observations: list[ExcludedObservation],
    requested_weighting: WeightingMode,
    config: AggregationConfig,
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    entitlement_reference: str | None = None,
) -> SectorAggregationResult:
    """Aggregate eligible companies within a single sector, market, currency, and timeframe."""
    cutoff_utc = (
        evaluation_cutoff
        if evaluation_cutoff.tzinfo is not None
        else evaluation_cutoff.replace(tzinfo=timezone.utc)
    )
    elig_cnt = len(eligible_inputs)
    exp_cnt = max(expected_company_count, elig_cnt, classified_company_count)
    elig_cov = round(elig_cnt / exp_cnt, 4) if exp_cnt > 0 else 0.0
    cls_cov = round(classified_company_count / exp_cnt, 4) if exp_cnt > 0 else 0.0

    reason_codes: list[str] = []
    if elig_cnt == 0:
        if any(e.reason == ExclusionReason.UNSUPPORTED_PROVIDER for e in excluded_observations):
            status = AggregationStatus.UNSUPPORTED_PROVIDER
            reason_codes.append("UNSUPPORTED_PROVIDER")
        elif any(e.reason == ExclusionReason.INVALID_SCORE for e in excluded_observations):
            status = AggregationStatus.INVALID
            reason_codes.append("ALL_INPUTS_INVALID")
        else:
            status = AggregationStatus.INSUFFICIENT_DATA
            reason_codes.append("NO_ELIGIBLE_COMPANIES")
        return SectorAggregationResult(
            aggregation_key=f"{provider_code}:{market}:{sector_id}:{timeframe}:{cutoff_utc.isoformat()}",
            sector_id=sector_id,
            sector_name=sector_name,
            market=market,
            currency=currency,
            timeframe=timeframe,
            provider_code=provider_code,
            evaluation_cutoff=cutoff_utc,
            status=status,
            weighting_mode=WeightingMode.EQUAL_WEIGHT,
            sector_buying_strength=0.0,
            sector_selling_strength=0.0,
            sector_net_directional_bias=0.0,
            sector_activity_intensity=0.0,
            sector_evidence_confidence=0.0,
            sector_confirmation_strength=0.0,
            breadth=BreadthMetrics(),
            concentration=ConcentrationMetrics(),
            timeframe_summary=TimeframeAggregationSummary(),
            expected_company_count=exp_cnt,
            classified_company_count=classified_company_count,
            eligible_company_count=0,
            excluded_company_count=len(excluded_observations),
            eligible_company_coverage=0.0,
            classification_coverage=cls_cov,
            excluded_observations=excluded_observations,
            reason_codes=reason_codes,
            explanation=build_sector_explanation(
                sector_name=sector_name,
                status=status,
                weighting_mode=WeightingMode.EQUAL_WEIGHT,
                buying=0.0,
                selling=0.0,
                net_bias=0.0,
                confidence=0.0,
                coverage=0.0,
                breadth=BreadthMetrics(),
                concentration=ConcentrationMetrics(),
                tf_summary=TimeframeAggregationSummary(),
                pos_contribs=[],
                neg_contribs=[],
                excluded=excluded_observations,
            ),
            calculation_version=config.calculation_version,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

    weights, actual_mode, cap_applied = compute_capped_weights(
        raw_values=[i.market_cap for i in eligible_inputs],
        requested_mode=requested_weighting,
        max_weight=config.max_company_weight,
    )
    if cap_applied:
        reason_codes.append("COMPANY_WEIGHT_CAP_APPLIED")

    buying = 0.0
    selling = 0.0
    intensity = 0.0
    raw_conf = 0.0
    directions: list[EntityDirection] = []
    net_biases: list[float] = []
    weighted_abs: list[float] = []
    contributors: list[ContributorSummary] = []
    confirmations = []
    conf_weights: list[float] = []
    watermarks: list[datetime] = []

    for item, w in zip(eligible_inputs, weights):
        assert item.score is not None
        sc = item.score
        buying += sc.buying_strength * w
        selling += sc.selling_strength * w
        intensity += sc.activity_intensity * w
        raw_conf += sc.evidence_confidence * w

        d = classify_entity_direction(
            buying_strength=sc.buying_strength,
            selling_strength=sc.selling_strength,
            net_bias=sc.net_directional_bias,
            config=config,
        )
        directions.append(d)
        net_biases.append(sc.net_directional_bias)
        w_bias = round(sc.net_directional_bias * w, 2)
        weighted_abs.append(abs(w_bias) if abs(w_bias) > 0 else w * 10.0)
        contributors.append(
            ContributorSummary(
                entity_key=sc.provider_instrument_key,
                entity_name=sc.provider_instrument_key,
                direction=d,
                net_directional_bias=sc.net_directional_bias,
                buying_strength=sc.buying_strength,
                selling_strength=sc.selling_strength,
                weight=round(w, 4),
                weighted_bias_contribution=w_bias,
            )
        )
        if item.confirmation is not None:
            confirmations.append(item.confirmation)
            conf_weights.append(w)
        if sc.source_watermark is not None:
            watermarks.append(sc.source_watermark)

    buying = round(max(0.0, min(100.0, buying)), 2)
    selling = round(max(0.0, min(100.0, selling)), 2)
    net_bias = round(max(-100.0, min(100.0, buying - selling)), 2)
    intensity = round(max(0.0, min(100.0, intensity)), 2)

    concentration = compute_concentration_and_dispersion(
        weighted_abs_contributions=weighted_abs,
        net_biases=net_biases,
    )
    breadth = compute_breadth_metrics(
        directions=directions,
        concentration_score=concentration.concentration_score,
        config=config,
    )
    tf_summary = aggregate_timeframe_confirmations(
        confirmations=confirmations,
        weights=conf_weights,
        activity_intensity=intensity,
        high_activity_threshold=config.high_activity_threshold,
    )

    # Confidence adjusted by coverage and breadth
    cov_factor = min(1.0, max(0.35, elig_cov))
    conf = round(max(0.0, min(100.0, raw_conf * cov_factor)), 2)
    if elig_cnt == 1:
        conf = min(conf, 49.0)
        reason_codes.append("SINGLE_COMPANY_SECTOR_CAP")

    if elig_cov < config.min_data_coverage_for_ready or elig_cnt < config.min_eligible_companies_for_ready:
        status = AggregationStatus.DEGRADED if elig_cnt >= 1 and elig_cov >= 0.1 else AggregationStatus.INSUFFICIENT_DATA
        reason_codes.append("LOW_COMPANY_COVERAGE")
    elif excluded_observations:
        status = AggregationStatus.DEGRADED if elig_cov < 0.70 else AggregationStatus.READY
    else:
        status = AggregationStatus.READY

    pos_contribs = sorted(
        [c for c in contributors if c.net_directional_bias > 0],
        key=lambda c: c.weighted_bias_contribution,
        reverse=True,
    )[:5]
    neg_contribs = sorted(
        [c for c in contributors if c.net_directional_bias < 0],
        key=lambda c: c.weighted_bias_contribution,
    )[:5]

    explanation = build_sector_explanation(
        sector_name=sector_name,
        status=status,
        weighting_mode=actual_mode,
        buying=buying,
        selling=selling,
        net_bias=net_bias,
        confidence=conf,
        coverage=elig_cov,
        breadth=breadth,
        concentration=concentration,
        tf_summary=tf_summary,
        pos_contribs=pos_contribs,
        neg_contribs=neg_contribs,
        excluded=excluded_observations,
    )

    return SectorAggregationResult(
        aggregation_key=f"{provider_code}:{market}:{sector_id}:{timeframe}:{cutoff_utc.isoformat()}",
        sector_id=sector_id,
        sector_name=sector_name,
        market=market,
        currency=currency,
        timeframe=timeframe,
        provider_code=provider_code,
        evaluation_cutoff=cutoff_utc,
        status=status,
        weighting_mode=actual_mode,
        sector_buying_strength=buying,
        sector_selling_strength=selling,
        sector_net_directional_bias=net_bias,
        sector_activity_intensity=intensity,
        sector_evidence_confidence=conf,
        sector_confirmation_strength=tf_summary.aggregated_confirmation_strength,
        breadth=breadth,
        concentration=concentration,
        timeframe_summary=tf_summary,
        expected_company_count=exp_cnt,
        classified_company_count=classified_company_count,
        eligible_company_count=elig_cnt,
        excluded_company_count=len(excluded_observations),
        eligible_company_coverage=elig_cov,
        classification_coverage=cls_cov,
        top_positive_contributors=pos_contribs,
        top_negative_contributors=neg_contribs,
        excluded_observations=excluded_observations,
        reason_codes=reason_codes,
        explanation=explanation,
        source_watermark=max(watermarks) if watermarks else None,
        calculation_version=config.calculation_version,
        data_classification=data_classification,
        entitlement_reference=entitlement_reference,
    )
