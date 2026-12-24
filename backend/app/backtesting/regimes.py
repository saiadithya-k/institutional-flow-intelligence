"""Deterministic point-in-time market regime classifier and regime-grouped performance."""

import math
from typing import Any

from app.backtesting.enums import MarketRegimeLabel
from app.backtesting.schemas import (
    HistoricalCandleInput,
    RegimeConfig,
    RegimePerformanceGroup,
)


def classify_regime_at_bar(
    candles_up_to_bar: list[HistoricalCandleInput],
    config: RegimeConfig | None = None,
) -> tuple[MarketRegimeLabel, dict[str, Any], str]:
    """
    Classify the market regime using ONLY candles available up to the current bar.

    Never uses future candles and never claims to predict future direction.
    """
    cfg = config or RegimeConfig()
    min_bars = max(cfg.long_ma_window, cfg.volatility_window + 1)
    if len(candles_up_to_bar) < min_bars:
        return (
            MarketRegimeLabel.INSUFFICIENT_DATA,
            {"bars_available": len(candles_up_to_bar), "required_bars": min_bars},
            f"Insufficient historical bars ({len(candles_up_to_bar)} < {min_bars}) for regime classification.",
        )

    closes = [float(c.close) for c in candles_up_to_bar]
    short_ma = sum(closes[-cfg.short_ma_window :]) / cfg.short_ma_window
    long_ma = sum(closes[-cfg.long_ma_window :]) / cfg.long_ma_window
    trend_spread = (short_ma - long_ma) / long_ma if long_ma > 0 else 0.0

    # Realized volatility over volatility_window returns
    recent = closes[-(cfg.volatility_window + 1) :]
    rets = [(recent[i] - recent[i - 1]) / recent[i - 1] for i in range(1, len(recent)) if recent[i - 1] > 0]
    if len(rets) >= 2:
        m = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))
    else:
        vol = 0.0

    # Window return
    window_ret = (closes[-1] - closes[-cfg.long_ma_window]) / closes[-cfg.long_ma_window]

    inputs = {
        "short_ma": round(short_ma, 6),
        "long_ma": round(long_ma, 6),
        "trend_spread_pct": round(trend_spread, 6),
        "window_return_pct": round(window_ret, 6),
        "realized_volatility": round(vol, 6),
    }

    if vol >= cfg.high_volatility_threshold:
        return (
            MarketRegimeLabel.HIGH_VOLATILITY_UNCERTAIN,
            inputs,
            f"Realized volatility {vol:.4f} >= threshold {cfg.high_volatility_threshold:.4f}.",
        )

    if trend_spread >= cfg.strong_trend_pct and window_ret > 0:
        return (
            MarketRegimeLabel.STRONG_BULLISH,
            inputs,
            f"Short MA exceeds Long MA by {trend_spread:.2%} with positive window return {window_ret:.2%}.",
        )
    if trend_spread >= cfg.weak_trend_pct:
        return (
            MarketRegimeLabel.WEAK_BULLISH,
            inputs,
            f"Mild upward trend spread ({trend_spread:.2%}).",
        )
    if trend_spread <= -cfg.strong_trend_pct and window_ret < 0:
        return (
            MarketRegimeLabel.STRONG_BEARISH,
            inputs,
            f"Short MA below Long MA by {trend_spread:.2%} with negative window return {window_ret:.2%}.",
        )
    if trend_spread <= -cfg.weak_trend_pct:
        return (
            MarketRegimeLabel.WEAK_BEARISH,
            inputs,
            f"Mild downward trend spread ({trend_spread:.2%}).",
        )

    return (
        MarketRegimeLabel.SIDEWAYS_CONSOLIDATION,
        inputs,
        f"Trend spread ({trend_spread:.2%}) within sideways consolidation band.",
    )


def compute_regime_grouped_performance(
    *,
    closed_trades: list[dict[str, Any]],
    equity_curve: list[dict[str, Any]],
) -> list[RegimePerformanceGroup]:
    """Group trade & equity observations by MarketRegimeLabel."""
    trades_by_regime: dict[MarketRegimeLabel, list[dict[str, Any]]] = {}
    for t in closed_trades:
        reg = MarketRegimeLabel(t.get("regime_at_entry", MarketRegimeLabel.INSUFFICIENT_DATA.value))
        trades_by_regime.setdefault(reg, []).append(t)

    eq_by_regime: dict[MarketRegimeLabel, list[float]] = {}
    for p in equity_curve:
        reg = MarketRegimeLabel(p.get("regime", MarketRegimeLabel.INSUFFICIENT_DATA.value))
        eq_by_regime.setdefault(reg, []).append(float(p["equity"]))

    all_regimes = sorted(
        set(trades_by_regime.keys()) | set(eq_by_regime.keys()),
        key=lambda r: r.value,
    )
    groups: list[RegimePerformanceGroup] = []
    for reg in all_regimes:
        t_list = trades_by_regime.get(reg, [])
        eqs = eq_by_regime.get(reg, [])
        pnls = [float(t["realized_pnl"]) for t in t_list]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        gross_loss = abs(sum(losses))
        win_rate = round(len(wins) / len(t_list), 4) if t_list else None
        pf = round(sum(wins) / gross_loss, 4) if gross_loss > 0 else None

        max_dd = 0.0
        if eqs:
            pk = eqs[0]
            for e in eqs:
                pk = max(pk, e)
                if pk > 0:
                    max_dd = max(max_dd, (pk - e) / pk)

        vol: float | None = None
        if len(eqs) >= 3:
            rets = [(eqs[i] - eqs[i - 1]) / eqs[i - 1] for i in range(1, len(eqs)) if eqs[i - 1] > 0]
            if len(rets) >= 2:
                m = sum(rets) / len(rets)
                vol = round(math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1)), 6)

        groups.append(
            RegimePerformanceGroup(
                regime=reg,
                trade_count=len(t_list),
                observation_count=len(eqs),
                total_pnl=round(sum(pnls), 4),
                win_rate=win_rate,
                profit_factor=pf,
                max_drawdown_pct=round(max_dd * 100.0, 4),
                volatility=vol,
            )
        )
    return groups
