"""Independent direction-agnostic ACTIVITY_INTENSITY computation (0-100)."""

from app.market_data.flow_scoring.enums import ActivityIntensityBand
from app.market_data.flow_scoring.schemas import (
    ComponentContribution,
    FlowStrengthConfig,
    NormalizedFeatureSet,
)
from app.market_data.institutional.enums import DetectorStatus
from app.market_data.institutional.schemas import DetectorEvidenceRecord


def classify_activity_intensity_band(
    score: float, config: FlowStrengthConfig
) -> ActivityIntensityBand:
    if score >= config.intensity_very_high_min:
        return ActivityIntensityBand.VERY_HIGH
    if score >= config.intensity_high_min:
        return ActivityIntensityBand.HIGH
    if score >= config.intensity_moderate_min:
        return ActivityIntensityBand.MODERATE
    if score >= config.intensity_low_min:
        return ActivityIntensityBand.LOW
    return ActivityIntensityBand.VERY_LOW


def compute_activity_intensity(
    *,
    features: NormalizedFeatureSet,
    evidence: list[DetectorEvidenceRecord],
    config: FlowStrengthConfig,
    unknown_eligible: bool = True,
) -> tuple[float, bool, float | None, list[ComponentContribution]]:
    """Compute direction-agnostic ACTIVITY_INTENSITY (0-100).

    High balanced buying + selling produces high intensity.
    Low total volume with high directional imbalance produces low intensity.
    Unknown-side volume contributes only when `unknown_eligible` is True and is explicitly disclosed.
    """
    if features.total_volume <= 0.0 and features.total_trade_count <= 0:
        return 0.0, False, None, []

    unk_share: float | None = None
    unk_disclosed = False
    if features.unknown_volume > 0.0 and features.total_volume > 0.0:
        unk_share = round(features.unknown_volume / features.total_volume, 4)
        unk_disclosed = unknown_eligible

    # 1. Volume surge / z-score (direction-agnostic)
    vol_signals = [
        v
        for v in (features.volume_surge_norm, features.volume_zscore_norm, features.volume_percentile_norm)
        if v is not None
    ]
    g_vol = max(vol_signals) if vol_signals else None

    # 2. Trade value ratio
    g_val = features.value_ratio_norm

    # 3. Trade count anomaly
    g_cnt = features.trade_count_norm

    # 4. Burst/persistence detector intensity (direction-agnostic)
    burst_scores = [
        e.confidence_score
        for e in evidence
        if e.status == DetectorStatus.TRIGGERED
        and e.evidence_category in {"LARGE_TRADE", "REPEATED_ACTIVITY", "SUSTAINED_FLOW"}
    ]
    if burst_scores:
        g_burst: float | None = max(burst_scores)
    elif any(
        e.evidence_category in {"LARGE_TRADE", "REPEATED_ACTIVITY", "SUSTAINED_FLOW"}
        for e in evidence
    ):
        g_burst = 0.0
    else:
        g_burst = None

    # Adjust effective volume signal if unknown-side volume is ineligible
    if not unknown_eligible and features.total_volume > 0.0 and g_vol is not None:
        dir_ratio = features.directional_volume / features.total_volume
        g_vol = round(g_vol * dir_ratio, 6)

    weights = {
        "VOLUME_SURGE": config.weight_intensity_volume_surge,
        "TRADE_VALUE_RATIO": config.weight_intensity_value_ratio,
        "TRADE_COUNT_ANOMALY": config.weight_intensity_trade_count,
        "BURST_EVENTS": config.weight_intensity_burst_events,
    }
    group_values: dict[str, float | None] = {
        "VOLUME_SURGE": g_vol,
        "TRADE_VALUE_RATIO": g_val,
        "TRADE_COUNT_ANOMALY": g_cnt,
        "BURST_EVENTS": g_burst,
    }

    active_weight_sum = sum(weights[k] for k, v in group_values.items() if v is not None)
    if active_weight_sum <= 0.0:
        return 0.0, unk_disclosed, unk_share, []

    total = 0.0
    contributions: list[ComponentContribution] = []
    for grp, val in group_values.items():
        if val is None:
            continue
        eff_w = weights[grp] / active_weight_sum
        contrib = round(val * eff_w * 100.0, 2)
        total += contrib
        contributions.append(
            ComponentContribution(
                component_name=f"intensity_{grp.lower()}",
                feature_group=grp,
                target_score="ACTIVITY_INTENSITY",
                normalized_value=round(val, 4),
                weight=round(eff_w, 4),
                weighted_contribution=contrib,
                notes=(
                    f"Includes eligible unknown-side volume share={unk_share:.2%}"
                    if grp == "VOLUME_SURGE" and unk_disclosed and unk_share is not None
                    else None
                ),
            )
        )

    score = round(max(0.0, min(100.0, total)), 2)
    return score, unk_disclosed, unk_share, contributions
