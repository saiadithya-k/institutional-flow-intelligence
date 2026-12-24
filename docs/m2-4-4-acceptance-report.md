# M2.4.4 — Historical Replay & Recovery Engine: Acceptance Report

## 1. Verdict
**Verdict:** **PASS**  
**Date:** 2026-12-13  
**Milestone:** M2.4.4 — Historical Replay & Recovery Engine  

All M2.4.4 modules, Alembic migration `0021_historical_replay`, API routes, event contracts, real PostgreSQL + Redis persistence and isolation, crash-and-resume recovery tests, and full regression tests (**170 passed, 0 failed**) passed.

---

## 2. Files Created & Modified
- **Created (`backend/app/market_data/replay/`):** `enums.py`, `schemas.py`, `ordering.py`, `reproducibility.py`, `dependency.py`, `comparison.py`, `resource_control.py`, `models.py`, `service.py`, `__init__.py`
- **Created API & Migration:** `backend/app/market_data/api/replay_routes.py`, `backend/alembic/versions/0021_historical_replay.py`
- **Modified:** `backend/app/agent_framework/events.py`, `backend/app/api/router.py`, `backend/app/main.py`, `backend/app/models/__init__.py`
- **Created Tests & Docs:** `backend/tests/test_historical_replay.py`, `docs/m2-4-4-historical-replay-recovery.md`, `docs/m2-4-4-acceptance-report.md`

---

## 3. Verification Matrix

| Area | Status | Evidence |
| :--- | :--- | :--- |
| Replay Modes (all 7) | PASS | `EVENT_REPLAY`, `WINDOW_REBUILD`, `INSTRUMENT_REPLAY`, `MARKET_REPLAY`, `SECTOR_REPLAY`, `PIPELINE_RECOVERY`, `DEPENDENCY_REBUILD` verified in `test_replay_modes_and_deterministic_ordering`. |
| Deterministic Ordering | PASS | Verified `(source_timestamp, exchange_timestamp, provider_sequence, event_id)`, duplicate skipping, out-of-order tracking, missing sequence ambiguity, missing timestamp rejection, and cross-market rejection. |
| Crash & Resume Recovery | PASS | Verified simulated crash during processing (`processed_count=2`, 1 checkpoint) and crash during checkpoint persistence (`0` checkpoints), both resuming cleanly to `COMPLETED` (`processed_count=5`). |
| Reproducibility (`AS_WAS` / `LATEST_VERSION`) | PASS | Verified `AS_WAS` with valid manifest succeeds and unavailable manifest marks `NON_REPRODUCIBLE` without silent fallback. |
| Dependency Rebuild | PASS | Verified `DEPENDENCY_REBUILD` from `ORDER_FLOW_ANALYTICS` skips upstream `TRADE_CLASSIFICATION` and includes downstream `FLOW_STRENGTH_SCORING`..`SIGNAL_GENERATION`. |
| Output Comparison | PASS | Verified `EXACT_MATCH`, `NUMERICALLY_EQUIVALENT`, and `MISSING_OUTPUT` in `compare_job_outputs`. |
| Resource & Live Priority Controls | PASS | Verified `throttle_sleeps >= 1` and `live_priority_yields >= 1` under saturated live `BackpressureController`. |
| Alembic Migration `0021_historical_replay` | PASS | Verified `0020_window_scheduler -> 0021_historical_replay -> 0020_window_scheduler -> 0021_historical_replay` in `ifi_backend`. |
| Live Docker & APIs | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` all `healthy`; live `GET /api/v1/market-flow/replay/health`, `/jobs`, `/coverage` returned HTTP 200; FastAPI `TestClient` verified `/health`, `/jobs`, `/checkpoints`, `/coverage`, `404` on personal job from `TEAM` scope, and `403` on unauthorized `UPSTOX` `TEAM` job creation. |
| Personal/Shared Isolation | PASS | Real PostgreSQL (`market_replay_jobs` vs `personal_replay_jobs`) and real Redis (`ifi:replay.binance` vs `ifi:personal:replay.upstox`) verified; entitlement revocation blocks resume; personal-to-team promotion raises `DataAccessDeniedError`. |
| Full Pytest Regression | PASS | **170 passed, 0 failed** in 25.27s (`..\.venv\Scripts\python.exe -m pytest -v`). |
