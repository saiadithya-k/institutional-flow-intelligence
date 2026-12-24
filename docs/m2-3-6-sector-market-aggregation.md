# M2.3.6 — Sector & Market Aggregation Engine

**Calculation Version:** `2.3.6`  
**Status:** Implemented & Accepted  

> **Important Semantic Boundary:** Sector and market aggregations summarize observed company-level flow strength, breadth, and concentration. They **do not** prove institutional investment, ownership, or intent.

---

## 1. Architecture

Package: `backend/app/market_data/aggregation/`

- `enums.py`: `AggregationStatus`, `WeightingMode` (`EQUAL_WEIGHT`, `MARKET_CAP_CAPPED`), `BreadthClassification` (`BROAD_BUYING`, `BROAD_SELLING`, `MIXED`, `NARROW_BUYING`, `NARROW_SELLING`, `INSUFFICIENT_DATA`), `EntityDirection`, `ExclusionReason`.
- `classification.py`: `SectorClassificationRegistry` — effective-dated, market-scoped instrument-to-sector mapping with provenance, overlap/conflict rejection, historical `resolve_as_of` lookup, and `UNCLASSIFIED` fallback (never inferred from symbol/name).
- `weighting.py`: `compute_capped_weights` — equal-weight and capped market-cap weighting (`max_company_weight=0.35`, `max_sector_weight=0.40`). Falls back cleanly to `EQUAL_WEIGHT` if any entity lacks a verified positive market cap.
- `breadth.py` & `concentration.py`: Independent participation ratios, advancing-vs-declining spread, `BreadthClassification`, largest/top-3 share, HHI-scaled `concentration_score` (`0–100`), and `dispersion_score` (`0–100`).
- `quality.py`: Fail-closed eligibility filtering enforcing market, currency, timeframe, provider trade-level capability, score finality, and strict no-look-ahead (`window_end <= evaluation_cutoff`).
- `timeframe_aggregation.py`: Reuses M2.3.5 `MultiTimeframeConfirmationResult` horizon biases across `1m`, `5m`, `15m`, `1h`, `4h`, `1d` and detects `TIMEFRAME_DISAGREEMENT`, `SHORT_TERM_WITHOUT_LONG_SUPPORT`, `HIGH_ACTIVITY_WEAK_DIRECTIONAL_AGREEMENT`, and `SECTOR_VS_MARKET_CONFLICT`.
- `sector_aggregation.py`, `market_aggregation.py`, `engine.py`, `explanations.py`, `models.py`, `service.py`: Independent sector & market aggregation, deterministic explanations, isolated DB persistence, and versioned Redis Streams publishing.

---

## 2. Formulas, Coverage, & Exclusions

- **Weighted Strengths & Intensity:** `sum(w_i * metric_i)` over eligible entities only, where `sum(w_i) = 1.0`. `net_directional_bias = buying_strength - selling_strength` (`-100` to `+100`).
- **Concentration Score:** `HHI * 100 = sum(share_i^2) * 100` (`0–100`), where `share_i` is each contributor's share of total weighted absolute bias.
- **Dispersion Score:** Standard deviation of constituent `net_directional_bias` values (`0–100`).
- **Coverage:** `eligible_company_coverage = eligible / expected`, `classification_coverage = classified / expected`, `data_coverage = eligible_in_sectors / expected`. Returns `INSUFFICIENT_DATA` when coverage `< 0.30` or `0` eligible entities.
- **Exclusions:** `UNCLASSIFIED_SECTOR`, `MISSING_SCORE`, `STALE_SCORE`, `INVALID_SCORE`, `REBUILDING_SCORE`, `INSUFFICIENT_DATA`, `UNSUPPORTED_PROVIDER`, `FUTURE_LOOKAHEAD`, `CURRENCY_MISMATCH`, `TIMEFRAME_MISMATCH`, `MARKET_MISMATCH` are excluded from eligible denominators and counted explicitly.

---

## 3. Persistence, Events, & APIs

- **Alembic Migration:** `0015_sec_mkt_agg` (`market_sector_classifications`, `market_sector_aggregations`, `personal_sector_aggregations`, `market_market_aggregations`, `personal_market_aggregations`, `market_aggregation_history`).
- **Redis Events:** `market_flow.sector_aggregation_updated.v1`, `market_flow.market_aggregation_updated.v1`, `market_flow.aggregation_degraded.v1`, `market_flow.aggregation_invalidated.v1`, and `personal.*` equivalents on `ifi:personal:*`.
- **Read-only API Endpoints:**
  - `GET /api/v1/market-flow/aggregation/health`
  - `GET /api/v1/market-flow/aggregation/markets`
  - `GET /api/v1/market-flow/aggregation/sectors`
  - `GET /api/v1/market-flow/aggregation/sectors/{sector_id}`
  - `GET /api/v1/market-flow/aggregation/markets/{market_id}`
  - `GET /api/v1/market-flow/aggregation/coverage`
  - `GET /api/v1/market-flow/aggregation/history`

---

## 4. Known Limitations

- `UPSTOX` remains excluded (`UNSUPPORTED_PROVIDER`) from execution-flow aggregation because its Market Feed V3 provides quote/LTP/depth updates rather than genuine individual trade executions.
- Sector classification relies on explicitly registered provenance-backed records; unregistered instruments remain `UNCLASSIFIED`.
