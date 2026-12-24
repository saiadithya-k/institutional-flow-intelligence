"""Reproducible, no-look-ahead feature normalization for M2.3.4 Flow Strength Scoring."""

from statistics import median

from app.market_data.flow_scoring.schemas import FlowStrengthConfig, NormalizedFeatureSet
from app.market_data.institutional.schemas import DetectionInputContract

FEATURE_DEPENDENCY_MAP: dict[str, str] = {
    "volume_imbalance_norm": "DIRECTIONAL_IMBALANCE",
    "value_imbalance_norm": "DIRECTIONAL_IMBALANCE",
    "cvd_momentum_norm": "CVD_MOMENTUM",
    "volume_zscore_norm": "SIZE_SURGE",
    "volume_surge_norm": "SIZE_SURGE",
    "value_ratio_norm": "SIZE_SURGE",
    "trade_count_norm": "ACTIVITY_FREQUENCY",
    "volume_percentile_norm": "SIZE_SURGE",
}


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _robust_zscore_unit(current_val: float, history_vals: list[float], z_clip: float) -> float | None:
    """Map robust median/MAD z-score clipped to [-z_clip, +z_clip] into [0, 1]."""
    if not history_vals:
        return None
    med = float(median(history_vals))
    abs_devs = [abs(x - med) for x in history_vals]
    mad = float(median(abs_devs)) if abs_devs else 0.0
    if mad <= 1e-12:
        # Fallback to IQR-like range or ratio if MAD is zero
        max_v = max(history_vals)
        if med <= 1e-12 and max_v <= 1e-12:
            return None
        scale = max(abs(med), max_v - min(history_vals), 1e-9)
        z = (current_val - med) / scale
    else:
        # 1.4826 scales MAD to standard-normal sigma
        z = (current_val - med) / (1.4826 * mad)
    z_clipped = _clip(z, -z_clip, z_clip)
    return round((z_clipped + z_clip) / (2.0 * z_clip), 6)


def _historical_percentile(current_val: float, history_vals: list[float]) -> float | None:
    if not history_vals:
        return None
    count_le = sum(1 for v in history_vals if v <= current_val)
    return round(count_le / len(history_vals), 6)


def normalize_flow_features(
    *,
    current: DetectionInputContract,
    historical_windows: list[DetectionInputContract],
    config: FlowStrengthConfig,
) -> NormalizedFeatureSet:
    """Normalize current window against strictly prior same-instrument, same-timeframe, same-currency history."""
    dir_vol = float(current.buy_quantity + current.sell_quantity)
    unk_vol = float(current.unknown_quantity)
    tot_vol = dir_vol + unk_vol
    tot_val = float(current.buy_trade_value + current.sell_trade_value + current.unknown_trade_value)
    tot_cnt = int(current.buy_trade_count + current.sell_trade_count + current.unknown_trade_count)

    missing_features: list[str] = []
    notes: list[str] = []
    cross_currency_blocked = 0

    eligible_history: list[DetectionInputContract] = []
    for w in historical_windows:
        if (
            w.provider_instrument_key != current.provider_instrument_key
            or w.timeframe != current.timeframe
            or w.provider_code != current.provider_code
        ):
            continue
        # Strict no-look-ahead: historical window must end at or before current window starts
        if w.window_end > current.window_start:
            continue
        if w.currency != current.currency:
            cross_currency_blocked += 1
            continue
        eligible_history.append(w)

    if cross_currency_blocked > 0:
        notes.append(f"Blocked {cross_currency_blocked} cross-currency historical window(s) from baseline.")

    baseline_count = max(len(eligible_history), current.baseline_sample_count)
    baseline_sufficient = len(eligible_history) >= config.min_baseline_samples or (
        current.baseline_sample_count >= config.min_baseline_samples and current.volume_surge_ratio is not None
    )

    hist_vols = [float(w.buy_quantity + w.sell_quantity + w.unknown_quantity) for w in eligible_history]
    hist_vals = [
        float(w.buy_trade_value + w.sell_trade_value + w.unknown_trade_value)
        for w in eligible_history
    ]
    hist_cnts = [
        float(w.buy_trade_count + w.sell_trade_count + w.unknown_trade_count)
        for w in eligible_history
    ]

    baseline_zero = bool(eligible_history) and all(v <= 0.0 for v in hist_vols)
    if baseline_zero:
        notes.append("Historical baseline volume is zero; surge and z-score normalization suppressed.")

    vol_imb = float(current.volume_imbalance) if current.volume_imbalance is not None else None
    if vol_imb is None:
        if dir_vol > 0.0:
            vol_imb = float(current.buy_quantity - current.sell_quantity) / dir_vol
        else:
            missing_features.append("volume_imbalance")
    else:
        vol_imb = _clip(vol_imb, -1.0, 1.0)

    val_imb = float(current.trade_value_imbalance) if current.trade_value_imbalance is not None else None
    dir_val = float(current.buy_trade_value + current.sell_trade_value)
    if val_imb is None:
        if dir_val > 0.0:
            val_imb = float(current.buy_trade_value - current.sell_trade_value) / dir_val
        else:
            missing_features.append("trade_value_imbalance")
    else:
        val_imb = _clip(val_imb, -1.0, 1.0)

    # CVD momentum: relative to recent directional volume or baseline median volume
    cvd_mom: float | None = None
    if dir_vol > 0.0:
        if eligible_history:
            prev_cvd = float(eligible_history[-1].cumulative_volume_delta)
            cvd_step = float(current.cumulative_volume_delta) - prev_cvd
            scale_v = max(float(median([v for v in hist_vols if v > 0.0] or [dir_vol])), dir_vol, 1e-9)
            cvd_mom = round(_clip(cvd_step / scale_v, -1.0, 1.0), 6)
        else:
            cvd_mom = round(_clip(float(current.volume_delta) / dir_vol, -1.0, 1.0), 6)
    else:
        missing_features.append("cvd_momentum")

    vol_z_norm: float | None = None
    vol_pct_norm: float | None = None
    val_ratio_norm: float | None = None
    cnt_norm: float | None = None
    surge_norm: float | None = None

    if len(eligible_history) >= config.min_baseline_samples and not baseline_zero:
        vol_z_norm = _robust_zscore_unit(tot_vol, hist_vols, config.zscore_clip)
        vol_pct_norm = _historical_percentile(tot_vol, hist_vols)

        pos_vals = [v for v in hist_vals if v > 0.0]
        if pos_vals:
            med_val = float(median(pos_vals))
            val_ratio_norm = round(_clip((tot_val / med_val) / 4.0, 0.0, 1.0), 6)
        else:
            missing_features.append("value_ratio")

        pos_cnts = [c for c in hist_cnts if c > 0.0]
        if pos_cnts:
            cnt_norm = _robust_zscore_unit(float(tot_cnt), hist_cnts, config.zscore_clip)
        else:
            missing_features.append("trade_count_norm")
    elif not baseline_zero and current.volume_surge_ratio is not None and current.baseline_sample_count >= config.min_baseline_samples:
        pass
    else:
        if not baseline_sufficient:
            notes.append(
                f"Insufficient baseline ({len(eligible_history)}/{config.min_baseline_samples} prior windows)."
            )
            missing_features.extend(["volume_zscore", "volume_percentile", "value_ratio", "trade_count_norm"])

    if not baseline_zero:
        if current.volume_surge_ratio is not None:
            surge_norm = round(_clip((float(current.volume_surge_ratio) - 0.5) / 3.5, 0.0, 1.0), 6)
        elif len(eligible_history) >= config.min_baseline_samples:
            pos_vols = [v for v in hist_vols if v > 0.0]
            if pos_vols:
                med_v = float(median(pos_vols))
                surge_norm = round(_clip(((tot_vol / med_v) - 0.5) / 3.5, 0.0, 1.0), 6)
            else:
                missing_features.append("volume_surge")
        else:
            missing_features.append("volume_surge")

    unk_ratio = float(current.unknown_ratio) if current.unknown_ratio is not None else (
        round(unk_vol / tot_vol, 6) if tot_vol > 0.0 else None
    )

    return NormalizedFeatureSet(
        total_volume=tot_vol,
        directional_volume=dir_vol,
        unknown_volume=unk_vol,
        total_trade_value=tot_val,
        total_trade_count=tot_cnt,
        baseline_sample_count=baseline_count,
        baseline_sufficient=baseline_sufficient,
        baseline_zero=baseline_zero,
        currency=current.currency,
        cross_currency_blocked_count=cross_currency_blocked,
        volume_imbalance_norm=round(vol_imb, 6) if vol_imb is not None else None,
        value_imbalance_norm=round(val_imb, 6) if val_imb is not None else None,
        cvd_momentum_norm=cvd_mom,
        volume_zscore_norm=vol_z_norm,
        volume_percentile_norm=vol_pct_norm,
        value_ratio_norm=val_ratio_norm,
        trade_count_norm=cnt_norm,
        volume_surge_norm=surge_norm,
        unknown_ratio=unk_ratio,
        feature_dependency_map=dict(FEATURE_DEPENDENCY_MAP),
        missing_features=sorted(set(missing_features)),
        normalization_notes=notes,
    )
