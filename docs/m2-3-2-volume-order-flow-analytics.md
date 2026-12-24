# M2.3.2 — Volume & Order-Flow Analytics Engine

**Status:** Implemented (Backend + Tests + Migration `0011_volume_order_flow_analytics`)

## 1. Architecture & Eligibility Rules

`OrderFlowAnalyticsService` (`backend/app/market_data/flow/analytics_service.py`) and `VolumeOrderFlowAggregator` (`aggregation.py`) consume **only** eligible M2.3.1 `TradeFlowClassificationResult` observations:
- `BUY_INITIATED` contributes positively to buyer volume/value and signed delta.
- `SELL_INITIATED` contributes positively to seller volume/value and negatively to signed delta.
- `UNKNOWN` is tracked separately (`unknown_quantity`, `unknown_trade_value`, `unknown_ratio`) and never included in the directional imbalance denominator or signed delta.
- Providers without verified trade-level executions (including `UPSTOX` Market Feed V3 snapshots/LTP/depth) are excluded from trade-level directional aggregation.
- **Important:** These metrics describe classified execution flow and do **not** prove institutional identity or intent.

---

## 2. Formulas & Reset Policy

- **Volume Delta:** `Buy Quantity - Sell Quantity`
- **Trade-Value Delta:** `Buy Trade Value - Sell Trade Value`
- **Volume Imbalance:** `(Buy Quantity - Sell Quantity) / (Buy Quantity + Sell Quantity)` in `[-1, +1]`; returns `None` (`NULL`) when `Buy + Sell == 0`.
- **Unknown Ratio:** `Unknown Quantity / Total Eligible Quantity`; returns `None` (`NULL`) when `Total == 0`.
- **Cumulative Volume Delta (CVD):** `CVD(t) = CVD(t-1) + Volume Delta(t)` per instrument/timeframe.
  - `SESSION`: Resets at exchange trading-session boundary (`Asia/Kolkata` for Indian markets, never at midnight UTC, never invented when session is `UNKNOWN`).
  - `CONTINUOUS`: Carries forward across sessions.
- **Volume Surge:** Normalizes partial current windows by elapsed fraction (`[0.05, 1.0]`) and compares against prior completed windows only (zero look-ahead bias), returning `INSUFFICIENT_BASELINE` or `ZERO_BASELINE` when applicable.

---

## 3. Persistence, Events & APIs

- **Tables (`0011_volume_order_flow_analytics`):** `market_flow_aggregates`, `personal_market_flow_aggregates` (isolated), `market_flow_cvd_state`, `market_flow_volume_baselines`.
- **Events:** `market_flow.aggregate_updated.v1`, `market_flow.cvd_updated.v1`, `market_flow.volume_surge_detected.v1` (plus isolated `personal.market_flow.*` streams).
- **Read-Only APIs:** `GET /api/v1/market-flow/aggregates`, `/instruments/{instrument_key}/aggregates`, `/delta`, `/cvd`, `/imbalance`, `/volume-surge`, `/aggregation/health`.
