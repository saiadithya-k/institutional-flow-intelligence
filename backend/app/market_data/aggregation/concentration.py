"""Concentration (HHI-scaled) and dispersion metrics for M2.3.6."""

from math import sqrt

from app.market_data.aggregation.schemas import ConcentrationMetrics


def compute_concentration_and_dispersion(
    *,
    weighted_abs_contributions: list[float],
    net_biases: list[float],
) -> ConcentrationMetrics:
    """Compute largest share, top-3 share, concentration_score (0-100), and dispersion_score (0-100)."""
    n = len(weighted_abs_contributions)
    if n == 0:
        return ConcentrationMetrics()

    tot = sum(abs(x) for x in weighted_abs_contributions)
    if tot <= 1e-12:
        shares = [1.0 / n] * n
    else:
        shares = sorted([abs(x) / tot for x in weighted_abs_contributions], reverse=True)

    largest = round(shares[0], 4)
    top3 = round(sum(shares[: min(3, n)]), 4)
    hhi = sum(s * s for s in shares)
    conc_score = round(max(0.0, min(100.0, hhi * 100.0)), 2)

    if len(net_biases) >= 2:
        mean_b = sum(net_biases) / len(net_biases)
        var = sum((b - mean_b) ** 2 for b in net_biases) / len(net_biases)
        std = sqrt(var)
        # Map stddev [0, 100] -> dispersion [0, 100]
        disp_score = round(max(0.0, min(100.0, std)), 2)
    else:
        disp_score = 0.0

    return ConcentrationMetrics(
        largest_contributor_share=largest,
        top_three_contributor_share=top3,
        concentration_score=conc_score,
        dispersion_score=disp_score,
        contributor_count=n,
    )
