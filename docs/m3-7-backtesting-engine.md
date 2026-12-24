# IFI M3.7 — Institutional-Flow Backtesting Engine

## 1. Architecture (`backend/app/backtesting/`)
- `enums.py`, `schemas.py`, `models.py`: Backtest configurations, runs, simulated trades, equity curve points, regime observations, and signal evaluations.
- `validation.py`: Entitlement verification (`DataAccessPolicyService`, `DataPurpose.BACKTESTING`), timestamp ordering, duplicate candle/signal removal, missing-bar coverage calculation, staleness checks, and look-ahead bias prevention (`assert_no_lookahead`, `filter_point_in_time_candles`, `find_next_execution_candle`).
- `execution_simulator.py`: Reuses M3.6 `simulate_order_execution` at `bar.open` on bars where `open_time >= signal_timestamp` (`MARKET`, `LIMIT`, `STOP_LOSS`, partial fills, `TransactionCostConfig` slippage & fees).
- `portfolio.py`: Cash, open positions, realized/unrealized P&L, fees, slippage, and `Equity = Cash + MarketValue` invariant.
- `metrics.py`: Return, risk (max drawdown, duration, volatility, downside deviation, documented 95% historical VaR for >=20 bars), trade, and risk-adjusted (Sharpe, Sortino, Calmar) metrics with explicit `None` and notes on zero denominators or small samples.
- `signal_evaluation.py`: Post-hoc forward-return evaluation labels (`h1`, `h3`, `h5`), directional accuracy, false-positive rate, strength buckets, and regime breakdown.
- `service.py` & `routes.py`: Idempotent run execution, persistence, `EventBackboneService` events (`backtest.run.*`), and REST endpoints under `/api/v1/backtesting/*`.

## 2. Look-Ahead Bias Safeguards
- Signals generated at `candle_i.close_time` never execute at `candle_i.close`; execution is only permitted at `candle_j.open` where `candle_j.open_time >= signal_timestamp`.
- `filter_point_in_time_candles` excludes any candle whose `close_time` or `ingestion_timestamp` is after the decision timestamp.
- Forward returns in `signal_evaluation.py` are strictly post-hoc evaluation labels and never fed back into signal generation or entries.

## 3. Known Limitations
- Local PostgreSQL currently contains 0 ingested historical market candles (`GET /api/v1/backtesting/instruments/coverage` reports `genuine_historical_data_available: false`); automated tests and Docker verification use clearly labelled synthetic fixtures (`is_synthetic: true`).
- Simulated fills do not model exchange order-book queue priority or statutory tax/exchange-fee schedules beyond `TransactionCostConfig`.
