# IFI M3.7 — Initial Repository & Data Audit

**Date:** 2026-12-13  
**Verified Baseline:**  
- Regression suite: `187 passed, 0 failed`  
- Alembic head: `0024_risk_and_paper_trading`  
- Docker services: `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy  
- `ENABLE_LIVE_TRADING=false`  

## 1. Existing Reusable Components
| Domain | Existing Module / Model | Reuse in M3.7 |
|---|---|---|
| Market Candles | `backend/app/market_data/timeseries/models.py` (`MarketCandle`), `backend/app/market_data/personal/models.py` (`PersonalMarketCandle`) | Source candle schemas & `open_time`/`close_time`/`ingestion_timestamp` semantics |
| Instrument Master | `backend/app/market_data/instruments/models.py` (`Exchange`, `Instrument`) | Instrument & exchange provenance |
| Institutional Flow Signals & Scores | `backend/app/market_data/signals/models.py` (`MarketFlowSignal`, `PersonalFlowSignal`), `backend/app/market_data/flow_scoring/models.py` (`MarketFlowStrengthScore`) | Signal evaluation inputs (`category`, `direction`, `evidence_confidence`, `data_coverage`, `evaluation_timestamp`) |
| Entitlements & Isolation | `backend/app/entitlements/policy.py` (`DataAccessPolicyService`) | Fail-closed provider & scope validation (`BACKTESTING` purpose) |
| Risk & Cost Assumptions | `backend/app/risk/engine.py`, `backend/app/paper_trading/schemas.py` (`TransactionCostConfig`) | Configurable risk limits, slippage (`slippage_bps`), and fee (`fee_bps`) models |
| Events & Monitoring | `backend/app/agent_framework/events.py`, `backend/app/events_backbone/service.py`, `backend/app/monitoring/service.py` | Versioned backtesting events & non-private telemetry counters |
| Agent Framework | `backend/app/agent_framework/types.py` (`AgentRole.BACKTESTING`) | Reserved role available; backtesting runs deterministically via `BacktestingService` without adding redundant scheduled jobs |

## 2. Actual Historical Data Coverage in PostgreSQL (`ifi_db`)
Direct inspection of `ifi_postgres` shows:
- `market_candles`: **0 rows**
- `market_trades`: **0 rows**
- `market_quotes`: **0 rows**
- `personal_market_candles`: **0 rows**
- `market_flow_signals`: **0 rows**
- `market_flow_strength_scores`: **0 rows**
- `instruments`: **0 rows**

**Coverage Limitation:** No genuine historical market candles or signals are currently persisted in the local database. Therefore, automated tests and Docker runtime verification will use clearly labelled synthetic datasets (`is_synthetic=True`), and `GET /api/v1/backtesting/instruments/coverage` will report actual DB row counts honestly without fabricating historical coverage.

## 3. Signal & Candle Timestamp Semantics (No Look-Ahead Bias)
- `MarketCandle` exposes `open_time`, `close_time`, and `ingestion_timestamp`.
- `MarketFlowSignal` exposes `evaluation_timestamp`, `direction` (`BULLISH`/`BEARISH`/`NEUTRAL`), `evidence_confidence`, and `data_coverage`.
- **Look-Ahead Safeguard:** Any signal with `signal_timestamp <= candle_i.close_time` may only execute on a subsequent bar `candle_j` where `candle_j.open_time >= signal_timestamp` (default: next bar `open`), never retroactively at `candle_i.close`.

## 4. Proposed Architecture (`backend/app/backtesting/`) & Migration (`0025_backtesting_and_regimes`)
- `enums.py`, `schemas.py`, `models.py`
- `validation.py`: Timestamp ordering, duplicate detection, missing-bar detection, staleness checks, entitlement enforcement, and strict no-lookahead slicing.
- `execution_simulator.py` & `portfolio.py`: Deterministic next-bar execution (`MARKET`, `LIMIT`, `STOP_LOSS`, partial fills, fees, slippage) and equity/cash/position accounting (`Equity = Cash + MarketValue`).
- `metrics.py` & `performance.py`: Return, risk, trade, and risk-adjusted metrics with explicit zero-denominator and small-sample `None`/unavailable handling.
- `regimes.py`: Deterministic point-in-time market-regime classifier (6 regimes) + regime-grouped performance breakdown.
- `signal_evaluation.py`: Forward-return signal evaluation (evaluation labels only, never used as signal inputs).
- `engine.py`, `service.py`, `routes.py`: Run lifecycle, persistence, idempotency, API endpoints, and `EventBackboneService` / `PipelineMonitoringService` integration.
- **Migration `0025_backtesting_and_regimes`:** Adds `backtest_configurations`, `backtest_runs`, `backtest_trades`, `backtest_equity_points`, `backtest_regime_observations`, and `backtest_signal_evaluations`.

## 5. Known Limitations
- Local DB currently has zero ingested historical bars; genuine historical backtests require ingesting authorized market data first.
- Simulated fills do not model exchange order-book queue priority or statutory tax/exchange-fee schedules beyond configurable `TransactionCostConfig`.
- Authentication/RBAC (deferred to M3.8) is not yet implemented; account-scoped operations remain fail-closed unless an explicit authorized context is provided, and no unauthenticated account-level PII is exposed.
