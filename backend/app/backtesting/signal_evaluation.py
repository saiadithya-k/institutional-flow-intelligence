"""Institutional-flow signal evaluation using forward returns (evaluation labels only)."""

from datetime import datetime, timezone
from typing import Any

from app.backtesting.enums import SignalDirection
from app.backtesting.schemas import (
    HistoricalCandleInput,
    HistoricalSignalInput,
    SignalEvaluationSummary,
)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _strength_bucket(score: float) -> str:
    if score >= 70.0:
        return "70_100"
    if score >= 50.0:
        return "50_69"
    return "0_49"


def evaluate_institutional_signals(
    *,
    signals_by_symbol: dict[str, list[HistoricalSignalInput]],
    candles_by_symbol: dict[str, list[HistoricalCandleInput]],
    regimes_by_symbol_ts: dict[tuple[str, datetime], str],
    horizons: list[int] | None = None,
) -> tuple[list[dict[str, Any]], SignalEvaluationSummary]:
    """
    Evaluate institutional-flow signals against subsequent price horizons.

    Forward returns are strictly post-hoc evaluation labels and are never fed back into signals.
    """
    hz = sorted(set(horizons or [1, 3, 5]))
    eval_rows: list[dict[str, Any]] = []
    horizon_rets: dict[str, list[float]] = {f"h{h}": [] for h in hz}
    bucket_stats: dict[str, dict[str, Any]] = {}
    regime_stats: dict[str, dict[str, Any]] = {}
    hits = 0
    directional_total = 0

    for sym, sigs in signals_by_symbol.items():
        bars = candles_by_symbol.get(sym, [])
        if not bars:
            continue
        for sig in sigs:
            sig_ts = _utc(sig.signal_timestamp)
            # Entry reference bar: first bar with open_time >= signal_timestamp
            entry_idx = next((i for i, b in enumerate(bars) if _utc(b.open_time) >= sig_ts), None)
            if entry_idx is None:
                continue
            entry_px = float(bars[entry_idx].open)
            fwd: dict[str, float | None] = {}
            for h in hz:
                target_idx = entry_idx + h - 1
                if target_idx < len(bars) and entry_px > 0:
                    ret = round((float(bars[target_idx].close) - entry_px) / entry_px, 6)
                    fwd[f"h{h}"] = ret
                    horizon_rets[f"h{h}"].append(ret)
                else:
                    fwd[f"h{h}"] = None

            # Directional hit evaluated at first available horizon
            first_h_ret = fwd.get(f"h{hz[0]}")
            hit: bool | None = None
            if first_h_ret is not None and sig.direction != SignalDirection.NEUTRAL:
                directional_total += 1
                if sig.direction == SignalDirection.BULLISH:
                    hit = first_h_ret > 0
                else:
                    hit = first_h_ret < 0
                if hit:
                    hits += 1

            # The regime known when the signal came: only bars that had already closed count.
            reg_label = "INSUFFICIENT_DATA"
            for b in reversed(bars[: entry_idx + 1]):
                key = (sym, _utc(b.close_time))
                if key[1] <= sig_ts and key in regimes_by_symbol_ts:
                    reg_label = regimes_by_symbol_ts[key]
                    break

            bucket = _strength_bucket(sig.strength_score)
            b_rec = bucket_stats.setdefault(bucket, {"count": 0, "evaluated": 0, "hits": 0})
            b_rec["count"] += 1
            b_rec["evaluated"] += hit is not None
            if hit:
                b_rec["hits"] += 1

            r_rec = regime_stats.setdefault(reg_label, {"count": 0, "evaluated": 0, "hits": 0})
            r_rec["count"] += 1
            r_rec["evaluated"] += hit is not None
            if hit:
                r_rec["hits"] += 1

            eval_rows.append(
                {
                    "symbol": sym,
                    "signal_timestamp": sig_ts,
                    "direction": sig.direction.value,
                    "strength_score": sig.strength_score,
                    "confidence": sig.confidence,
                    "regime": reg_label,
                    "forward_returns": fwd,
                    "directional_hit": hit,
                }
            )

    avg_fwd = {
        k: (round(sum(v) / len(v), 6) if v else None)
        for k, v in horizon_rets.items()
    }
    dir_acc = round(hits / directional_total, 4) if directional_total > 0 else None
    fp_rate = round(1.0 - dir_acc, 4) if dir_acc is not None else None

    for rec in bucket_stats.values():
        rec["hit_rate"] = round(rec["hits"] / rec["evaluated"], 4) if rec["evaluated"] > 0 else None
    for rec in regime_stats.values():
        rec["hit_rate"] = round(rec["hits"] / rec["evaluated"], 4) if rec["evaluated"] > 0 else None

    summary = SignalEvaluationSummary(
        total_signals=len(eval_rows),
        directional_hits=hits,
        directional_accuracy=dir_acc,
        avg_forward_returns_by_horizon=avg_fwd,
        false_positive_rate=fp_rate,
        by_strength_bucket=bucket_stats,
        by_regime=regime_stats,
    )
    return eval_rows, summary
