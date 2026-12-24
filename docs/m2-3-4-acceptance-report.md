# M2.3.4 Acceptance Report — Flow Strength Scoring Engine

**Review Date:** 2026-12-13  
**Status:** ACCEPTED  

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Independent score dimensions | PASS | Separate `BUYING_STRENGTH`, `SELLING_STRENGTH`, `ACTIVITY_INTENSITY`, `EVIDENCE_CONFIDENCE`, `NET_DIRECTIONAL_BIAS`, `DATA_COVERAGE` |
| Feature normalization | PASS | No look-ahead, median/MAD robust z-score, historical percentile, cross-currency isolation |
| Correlation & double-counting controls | PASS | `FEATURE_DEPENDENCY_MAP` & `_CORRELATED_GROUP` prevent double-counting `VOLUME_ANOMALY` + `VALUE_ANOMALY` |
| Confidence hard caps | PASS | `INVALID`/`UNSUPPORTED_PROVIDER`/`REBUILDING` = 0; `STALE` <= 25; quality fail <= 35; insufficient baseline <= 55; `PROVISIONAL` <= 69 |
| Multi-window & stability | PASS | `1m`, `5m`, `15m`, `1h`, `4h`, `1d` scored independently; display smoothing separated and suppressed on quality failure |
| Entitlement & Upstox isolation | PASS | `UPSTOX` returns `UNSUPPORTED_PROVIDER`; personal scores isolated in `personal_market_flow_strength_scores` & `ifi:personal:*` |
| Alembic & Docker health | PASS | Migration `0012_institutional_activity -> 0013_flow_strength_scoring` applied; containers healthy |
| Live API endpoints | PASS | `GET /api/v1/market-flow/strength/health` and `GET /api/v1/market-flow/strength` verified `200 OK` |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **144 passed, 0 failed** (including 5/5 in `tests/test_flow_strength_scoring.py`) |
