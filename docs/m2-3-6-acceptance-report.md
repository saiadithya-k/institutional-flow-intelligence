# M2.3.6 Acceptance Report — Sector & Market Aggregation Engine

**Review Date:** 2026-12-13  
**Status:** PASS  

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Sector classification & provenance | PASS | Effective-dated registry, conflict/overlap rejection, historical `resolve_as_of`, `UNCLASSIFIED` fallback |
| Weighting & cap controls | PASS | `EQUAL_WEIGHT` & `MARKET_CAP_CAPPED` (`max_company_weight=0.35`, `max_sector_weight=0.40`); no fabricated market caps |
| Breadth & concentration | PASS | Independent `BROAD_BUYING`/`BROAD_SELLING`/`MIXED`/`NARROW_*`/`INSUFFICIENT_DATA`, HHI concentration & dispersion |
| Multi-timeframe reuse | PASS | Aggregates M2.3.5 horizon biases & flags `TIMEFRAME_DISAGREEMENT`, `SHORT_TERM_WITHOUT_LONG_SUPPORT`, `SECTOR_VS_MARKET_CONFLICT` |
| Quality, currency & look-ahead | PASS | Blocks cross-currency, cross-market, future `window_end > evaluation_cutoff`, stale/invalid/unsupported inputs |
| Personal/shared isolation | PASS | `UPSTOX` -> `UNSUPPORTED_PROVIDER`; personal rows isolated in `personal_*_aggregations` & `ifi:personal:*` |
| Alembic upgrade & downgrade | PASS | `0014_mtf_confirmation -> 0015_sec_mkt_agg` upgraded, downgraded, and re-upgraded cleanly |
| Docker & live APIs | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy; `/aggregation/health`, `/sectors`, `/coverage` verified `200 OK` |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **152 passed, 0 failed** (including 3/3 in `tests/test_sector_market_aggregation.py`) |
