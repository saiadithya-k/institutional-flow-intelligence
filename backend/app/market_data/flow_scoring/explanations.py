"""Deterministic, evidence-backed explanation builder (no institutional identity claims)."""

from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)


def build_score_explanation(
    *,
    score_status: ScoreStatus,
    buying_strength: float,
    selling_strength: float,
    activity_intensity: float,
    net_bias: float,
    evidence_confidence: float,
    buying_band: StrengthBand,
    selling_band: StrengthBand,
    intensity_band: ActivityIntensityBand,
    confidence_band: EvidenceConfidenceBand,
    reason_codes: list[str],
    applied_caps: list[str],
    missing_evidence: list[str],
    unknown_disclosed: bool,
    unknown_share: float | None,
) -> str:
    """Generate a deterministic, non-LLM explanation strictly from calculation inputs."""
    if score_status == ScoreStatus.UNSUPPORTED_PROVIDER:
        return (
            "Flow strength scoring is unavailable because the provider does not support "
            "genuine trade-level execution data (quote/LTP/depth updates are excluded)."
        )
    if score_status in (ScoreStatus.INVALID, ScoreStatus.REBUILDING):
        return (
            f"Flow strength score is {score_status.value} due to aggregate/quality status "
            f"({', '.join(reason_codes) or 'eligibility gate failed'}); directional scores are suppressed."
        )
    if score_status == ScoreStatus.STALE:
        return (
            "Flow strength score is marked STALE because source observations exceeded the "
            "freshness threshold; confidence is capped."
        )
    if score_status == ScoreStatus.INSUFFICIENT_DATA:
        return (
            "Directional flow strength cannot be reliably scored due to insufficient eligible "
            f"data ({', '.join(missing_evidence) or 'missing directional inputs'})."
        )

    parts: list[str] = []
    if net_bias >= 15.0:
        parts.append(
            f"Buying pressure is {buying_band.value.lower().replace('_', ' ')} "
            f"({buying_strength:.1f}/100) and exceeds selling pressure ({selling_strength:.1f}/100), "
            f"yielding a positive net directional bias of +{net_bias:.1f}."
        )
    elif net_bias <= -15.0:
        parts.append(
            f"Selling pressure is {selling_band.value.lower().replace('_', ' ')} "
            f"({selling_strength:.1f}/100) and exceeds buying pressure ({buying_strength:.1f}/100), "
            f"yielding a negative net directional bias of {net_bias:.1f}."
        )
    else:
        parts.append(
            f"Directional pressure is balanced or mixed (buying {buying_strength:.1f}/100, "
            f"selling {selling_strength:.1f}/100, net bias {net_bias:+.1f})."
        )

    parts.append(
        f"Market activity intensity is {intensity_band.value.lower().replace('_', ' ')} "
        f"({activity_intensity:.1f}/100)."
    )

    if unknown_disclosed and unknown_share is not None:
        parts.append(
            f"Unknown-side volume ({unknown_share:.1%} of observed volume) is excluded from "
            "directional pressure and disclosed in activity intensity."
        )

    conf_desc = f"Evidence confidence is {confidence_band.value.lower().replace('_', ' ')} ({evidence_confidence:.1f}/100)"
    if applied_caps:
        conf_desc += f" with caps applied ({', '.join(applied_caps)})"
    if missing_evidence:
        conf_desc += f"; missing inputs: {', '.join(missing_evidence)}"
    parts.append(conf_desc + ".")

    if score_status == ScoreStatus.PROVISIONAL:
        parts.append("Score status is PROVISIONAL pending final window closure.")

    return " ".join(parts)
