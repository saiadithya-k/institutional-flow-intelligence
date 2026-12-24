# IFI M3.7 — Market Regime Context

## 1. Deterministic Regime Classifier (`backend/app/backtesting/regimes.py`)
`classify_regime_at_bar(candles_up_to_bar, config)` classifies each bar using ONLY candles with `close_time <= current_bar.close_time` (zero look-ahead):
1. `INSUFFICIENT_DATA`: Fewer than `max(long_ma_window, volatility_window + 1)` closed bars.
2. `HIGH_VOLATILITY_UNCERTAIN`: Annualized/bar realized volatility >= `high_volatility_threshold` (default `0.035`).
3. `STRONG_BULLISH`: `trend_spread >= strong_trend_pct` (`0.03`) and positive window return.
4. `WEAK_BULLISH`: `trend_spread >= weak_trend_pct` (`0.005`).
5. `STRONG_BEARISH`: `trend_spread <= -strong_trend_pct` and negative window return.
6. `WEAK_BEARISH`: `trend_spread <= -weak_trend_pct`.
7. `SIDEWAYS_CONSOLIDATION`: Trend spread within `[-weak_trend_pct, +weak_trend_pct]`.

## 2. Auditability & Regime-Aware Performance
- Every observation persists `symbol`, `timestamp`, `regime`, `config_version`, `inputs` (`short_ma`, `long_ma`, `trend_spread_pct`, `window_return_pct`, `realized_volatility`), and `explanation`.
- Regime labels describe historical state only and do not claim predictive power over future direction.
- `compute_regime_grouped_performance` reports `trade_count`, `observation_count`, `total_pnl`, `win_rate`, `profit_factor`, `max_drawdown_pct`, and `volatility` per regime.
