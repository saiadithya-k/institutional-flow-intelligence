# M2.3.5 — Multi-Timeframe Confirmation Engine

**Calculation Version:** `2.3.5`  
**Status:** Implemented & Accepted  

> **Important Semantic Boundary:** Multi-timeframe confirmation identifies agreement in observed market-flow metrics; it **does not** prove institutional participation or predict guaranteed price movement.

---

## 1. Architecture

Package: `backend/app/market_data/confirmation/`

- `enums.py`: `TimeframeGroup`, `TimeframeDirection`, `TimeframeEligibility`, `ConfirmationCategory`, `ConfirmationLifecycleStatus`, `ConflictType`, `ConflictSeverity`.
- `timeframe_groups.py`: Canonical grouping (`SHORT_TERM`: `1m, 5m`; `MEDIUM_TERM`: `15m, 1h`; `LONG_TERM`: `4h, 1d`) and horizon weights (`0.25`, `0.35`, `0.40`).
- `alignment.py`: Deterministic event-time alignment against `evaluation_cutoff` with UTC persistence, `Asia/Kolkata` session/holiday validation via `IndianMarketSessionValidator`, per-timeframe age tolerances, and strict no-look-ahead (`window_end <= evaluation_cutoff`).
- `direction.py`: Classifies each eligible timeframe into `BUY`, `SELL`, `NEUTRAL`, `CONFLICTED`, or `UNKNOWN`.
- `agreement.py`: Computes `BUY_AGREEMENT` and `SELL_AGREEMENT` (`0–100%`) using **only eligible aligned timeframes** in the denominator (never counting `MISSING` or `UNSUPPORTED`; `NEUTRAL` and `CONFLICTED` participate in the eligible denominator).
- `conflict.py`: Detects `SHORT_BUY_VS_LONG_SELL`, `SHORT_SELL_VS_LONG_BUY`, `ISOLATED_1M_SPIKE`, `STRENGTH_UP_CONFIDENCE_DOWN`, `HIGH_ACTIVITY_NEUTRAL_DIRECTION`, `INVALID_OR_STALE_HIGH_BIAS`, and `CONTRADICTORY_TIMEFRAMES`.
- `confidence.py`: Computes confirmation `EVIDENCE_CONFIDENCE` (`0–100`) separately from strength with group-level correlation controls and hard caps.
- `lifecycle.py`: Temporal persistence (`DETECTED`, `DEVELOPING`, `CONFIRMED`, `STRENGTHENING`, `WEAKENING`, `CONFLICTED`, `INVALIDATED`, `EXPIRED`).
- `explanations.py`: Deterministic explanation builder.
- `engine.py`, `models.py`, `service.py`: `MultiTimeframeConfirmationEngine`, ORM persistence (`market_flow_confirmations`, `personal_market_flow_confirmations`, `market_flow_confirmation_history`), and fail-closed `DataAccessPolicyService` + Redis Streams publishing.

---

## 2. Alignment Rules & Tolerances

- **No look-ahead:** Scores with `window_end > evaluation_cutoff` are rejected (`FUTURE_LOOKAHEAD`).
- **Late-arriving scores:** Among non-future scores, the latest observation by `(window_end, scored_at)` is selected deterministically.
- **Per-timeframe max age (`evaluation_cutoff - window_end`):** `1m: 180s`, `5m: 600s`, `15m: 1800s`, `1h: 7200s`, `4h: 28800s`, `1d: 172800s`.
- **Indian markets (`INDIA` / `NSE` / `BSE`):** Validated in `Asia/Kolkata` via `IndianMarketSessionValidator` (`HOLIDAY`, `CLOSED`, or `UNKNOWN` when verified calendar is required -> `SESSION_CLOSED_OR_HOLIDAY`).

---

## 3. Direction, Agreement, Strength, & Confidence Formulas

- **Direction (`direction.py`):** `BUY` if `net_bias >= 15.0` and `buying_strength >= 35.0`; `SELL` if `net_bias <= -15.0` and `selling_strength >= 35.0`; `CONFLICTED` if both sides `>= 55.0` with `|net_bias| < 15.0`; otherwise `NEUTRAL`.
- **Agreement (`agreement.py`):** `BUY_AGREEMENT = (eligible BUY / eligible total) * 100`, `SELL_AGREEMENT = (eligible SELL / eligible total) * 100`.
- **Confirmation Strength (`engine.py`):** Weighted sum of directional agreement (`0.30`), eligible breadth (`0.20`), group-weighted magnitude (`0.20` using `SHORT_TERM: 0.25`, `MEDIUM_TERM: 0.35`, `LONG_TERM: 0.40`), and horizon alignment/persistence (`0.30`). Single-timeframe signals are capped at `45.0`; single-group signals with `< 3` timeframes are capped at `58.0`.
- **Strong Confirmation Gate:** Requires `eligible_count >= 3`, directional agreement across `>= 2` horizon groups, `strength >= 70.0`, `agreement >= 65.0`, and no `SEVERE` conflict.
- **Evidence Confidence (`confidence.py`):** `0.65 * mean(group_confidences) + 20 * breadth_factor + 15 * group_breadth_factor - sum(conflict_impacts)`. Hard caps: `INVALID`/`UNSUPPORTED_PROVIDER` = `0.0`; `STALE` ≤ `25.0`; single timeframe ≤ `39.0`; `< 3` eligible timeframes ≤ `55.0`; severe conflict ≤ `49.0`; partial stale ≤ `69.0`.

---

## 4. Persistence, Events, & APIs

- **Alembic Migration:** `0014_mtf_confirmation` (`market_flow_confirmations`, `personal_market_flow_confirmations`, `market_flow_confirmation_history`).
- **Redis Events:** `market_flow.confirmation_updated.v1`, `market_flow.confirmation_conflicted.v1`, `market_flow.confirmation_invalidated.v1`, `market_flow.confirmation_expired.v1` (and `personal.*` equivalents on `ifi:personal:*`).
- **Read-only API Endpoints:**
  - `GET /api/v1/market-flow/confirmation`
  - `GET /api/v1/market-flow/confirmation/health`
  - `GET /api/v1/market-flow/confirmation/{instrument_key}`
  - `GET /api/v1/market-flow/confirmation/{instrument_key}/history`
  - `GET /api/v1/market-flow/confirmation/{instrument_key}/timeframes`
  - `GET /api/v1/market-flow/confirmation/{instrument_key}/conflicts`

---

## 5. Known Limitations

- `UPSTOX` remains excluded (`UNSUPPORTED_PROVIDER`) from execution-flow confirmation because its Market Feed V3 provides quote/LTP/depth updates rather than genuine individual trade executions.
