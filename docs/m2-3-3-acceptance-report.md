# M2.3.3 Acceptance Report — Institutional Activity Detection Engine

**Review Date:** 2026-12-12  
**Status:** ACCEPTED (Migration `0012_institutional_activity` applied; live Docker endpoints verified)

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| 7 deterministic detectors | PASS | Volume, Value, Sustained Flow, Large Trade, Repeated Activity, Divergence, Accumulation/Distribution |
| Evidence & confidence framework | PASS | Independent category grouping (no correlated double-counting), hard-failure cap |
| Candidate lifecycle | PASS | `DETECTED -> ACTIVE / STRENGTHENING / WEAKENING -> RESOLVED / INVALIDATED`, deduplicated keys |
| Entitlement, quality & isolation | PASS | `UPSTOX` quote-only excluded; `personal_institutional_activity_candidates` & `ifi:personal:*` isolated |
| Alembic & Docker health | PASS | `0011_volume_order_flow_analytics -> 0012_institutional_activity`; `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **139 passed, 0 failed** (including 6/6 in `tests/test_institutional_activity.py`) |
