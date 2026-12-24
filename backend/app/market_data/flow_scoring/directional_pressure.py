"""Independent BUYING_STRENGTH, SELLING_STRENGTH, and NET_DIRECTIONAL_BIAS computation."""

from app.market_data.flow_scoring.enums import StrengthBand
from app.market_data.flow_scoring.schemas import (
    ComponentContribution,
    FlowStrengthConfig,
    NormalizedFeatureSet,
)
from app.market_data.institutional.enums import DetectionDirection, DetectorStatus
from app.market_data.institutional.schemas import DetectorEvidenceRecord


def classify_strength_band(score: float, config: FlowStrengthConfig) -> StrengthBand:
    if score >= config.strength_very_strong_min:
        return StrengthBand.VERY_STRONG
    if score >= config.strength_strong_min:
        return StrengthBand.STRONG
    if score >= config.strength_moderate_min:
        return StrengthBand.MODERATE
    if score >= config.strength_weak_min:
        return StrengthBand.WEAK
    return StrengthBand.VERY_WEAK


def _clamp_100(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def _detector_group_directional_signal(
    evidence: list[DetectorEvidenceRecord],
    target_dir: DetectionDirection,
    categories: set[str],
) -> float | None:
    """Take max confidence within a correlated detector group for target_dir (prevents double-counting)."""
    matching = [
        e.confidence_score
        for e in evidence
        if e.status == DetectorStatus.TRIGGERED
        and e.evidence_category in categories
        and e.direction == target_dir
    ]
    if matching:
        return max(matching)
    evaluated = [
        e
        for e in evidence
        if e.status in (DetectorStatus.TRIGGERED, DetectorStatus.NOT_TRIGGERED)
        and e.evidence_category in categories
    ]
    return 0.0 if evaluated else None


def compute_directional_pressures(
    *,
    features: NormalizedFeatureSet,
    evidence: list[DetectorEvidenceRecord],
    config: FlowStrengthConfig,
) -> tuple[float, float, float, list[ComponentContribution], dict[str, float]]:
    """Compute independent BUYING_STRENGTH, SELLING_STRENGTH, and NET_DIRECTIONAL_BIAS.

    Correlated inputs (e.g. volume_imbalance + trade_value_imbalance, or VOLUME_ANOMALY + VALUE_ANOMALY)
    are combined within their dependency group before applying group weights so they are never
    double-counted.
    """
    if features.directional_volume <= 0.0 and not any(
        e.status == DetectorStatus.TRIGGERED for e in evidence
    ):
        return 0.0, 0.0, 0.0, [], {}

    weights = {
        "DIRECTIONAL_IMBALANCE": config.weight_directional_imbalance,
        "CVD_MOMENTUM": config.weight_cvd_momentum,
        "SIZE_SURGE": config.weight_size_surge,
        "SUSTAINED_FLOW": config.weight_sustained_flow,
        "MICROSTRUCTURE_BURST": config.weight_microstructure_burst,
    }

    contributions: list[ComponentContribution] = []

    def _score_side(side: DetectionDirection) -> float:
        sign = 1.0 if side == DetectionDirection.BUY_SIDE else -1.0
        target_label = "BUYING_STRENGTH" if side == DetectionDirection.BUY_SIDE else "SELLING_STRENGTH"

        # Group 1: DIRECTIONAL_IMBALANCE (average of volume & value imbalance if both present -> no 2x weight)
        imb_vals: list[float] = []
        if features.volume_imbalance_norm is not None:
            imb_vals.append(max(0.0, sign * features.volume_imbalance_norm))
        if features.value_imbalance_norm is not None:
            imb_vals.append(max(0.0, sign * features.value_imbalance_norm))
        g_imb = sum(imb_vals) / len(imb_vals) if imb_vals else None

        # Group 2: CVD_MOMENTUM
        g_cvd = (
            max(0.0, sign * features.cvd_momentum_norm)
            if features.cvd_momentum_norm is not None
            else None
        )

        # Group 3: SIZE_SURGE (modulated by directional dominance so balanced surges don't inflate both sides)
        det_surge = _detector_group_directional_signal(
            evidence, side, {"VOLUME_ANOMALY", "VALUE_ANOMALY"}
        )
        feat_surge = features.volume_surge_norm or features.volume_zscore_norm
        if det_surge is not None and feat_surge is not None and g_imb is not None:
            g_surge = max(det_surge, feat_surge * g_imb)
        elif det_surge is not None:
            g_surge = det_surge
        elif feat_surge is not None and g_imb is not None:
            g_surge = feat_surge * g_imb
        else:
            g_surge = None

        # Group 4: SUSTAINED_FLOW
        g_sust = _detector_group_directional_signal(
            evidence, side, {"SUSTAINED_FLOW", "ACCUMULATION_DISTRIBUTION"}
        )

        # Group 5: MICROSTRUCTURE_BURST (LARGE_TRADE + REPEATED_ACTIVITY grouped to avoid double-counting)
        g_burst = _detector_group_directional_signal(
            evidence, side, {"LARGE_TRADE", "REPEATED_ACTIVITY"}
        )

        group_values: dict[str, float | None] = {
            "DIRECTIONAL_IMBALANCE": g_imb,
            "CVD_MOMENTUM": g_cvd,
            "SIZE_SURGE": g_surge,
            "SUSTAINED_FLOW": g_sust,
            "MICROSTRUCTURE_BURST": g_burst,
        }

        active_weight_sum = sum(weights[k] for k, v in group_values.items() if v is not None)
        if active_weight_sum <= 0.0:
            return 0.0

        total = 0.0
        for grp, val in group_values.items():
            if val is None:
                continue
            eff_w = weights[grp] / active_weight_sum
            contrib = round(val * eff_w * 100.0, 2)
            total += contrib
            contributions.append(
                ComponentContribution(
                    component_name=f"{grp.lower()}_{'buy' if sign > 0 else 'sell'}",
                    feature_group=grp,
                    target_score=target_label,
                    normalized_value=round(val, 4),
                    weight=round(eff_w, 4),
                    weighted_contribution=contrib,
                )
            )
        return _clamp_100(total)

    buying = _score_side(DetectionDirection.BUY_SIDE)
    selling = _score_side(DetectionDirection.SELL_SIDE)
    net_bias = round(max(-100.0, min(100.0, buying - selling)), 2)
    return buying, selling, net_bias, contributions, weights
