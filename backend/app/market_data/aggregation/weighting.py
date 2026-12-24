"""Deterministic weighting with single-entity caps and no fabricated market caps."""

from app.market_data.aggregation.enums import WeightingMode


def compute_capped_weights(
    *,
    raw_values: list[float | None],
    requested_mode: WeightingMode,
    max_weight: float,
) -> tuple[list[float], WeightingMode, bool]:
    """Compute normalized weights summing to 1.0, enforcing `max_weight` when feasible.

    If `requested_mode == MARKET_CAP_CAPPED` but any entity lacks a valid positive market cap,
    falls back cleanly to `EQUAL_WEIGHT` rather than fabricating missing market-cap values.
    Returns `(weights, actual_mode_used, cap_applied)`.
    """
    n = len(raw_values)
    if n == 0:
        return [], WeightingMode.EQUAL_WEIGHT, False

    if requested_mode == WeightingMode.MARKET_CAP_CAPPED and all(
        v is not None and v > 0.0 for v in raw_values
    ):
        total = sum(float(v) for v in raw_values if v is not None)
        weights = [float(v) / total for v in raw_values if v is not None]
        actual_mode = WeightingMode.MARKET_CAP_CAPPED
    else:
        weights = [1.0 / n] * n
        actual_mode = WeightingMode.EQUAL_WEIGHT

    if n * max_weight < 1.0 - 1e-9:
        # Mathematically impossible to cap all n items below max_weight and still sum to 1.0;
        # use equal weight (1/n) so no single entity exceeds another.
        return [1.0 / n] * n, actual_mode, False

    cap_applied = False
    # Iterative water-filling redistribution to enforce w_i <= max_weight
    for _ in range(n + 2):
        excess = 0.0
        under_indices: list[int] = []
        for i, w in enumerate(weights):
            if w > max_weight + 1e-12:
                excess += w - max_weight
                weights[i] = max_weight
                cap_applied = True
            elif w < max_weight - 1e-12:
                under_indices.append(i)
        if excess <= 1e-12 or not under_indices:
            break
        under_sum = sum(weights[i] for i in under_indices)
        for i in under_indices:
            share = (weights[i] / under_sum) if under_sum > 0 else (1.0 / len(under_indices))
            weights[i] += excess * share

    s = sum(weights)
    if s > 0:
        weights = [round(w / s, 6) for w in weights]
    return weights, actual_mode, cap_applied
