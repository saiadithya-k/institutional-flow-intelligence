# M2.4.3 — Real-Time Processing & Window Scheduler: Acceptance Report

## 1. Executive Summary
**Status:** ACCEPTED  
**Date:** 2026-12-13  
**Milestone:** M2.4.3 — Real-Time Processing & Window Scheduler  

All M2.4.3 components, Alembic migration `0020_window_scheduler`, API endpoints, live Redis Streams supervised worker runtime tests, PostgreSQL persistence, and `PERSONAL`/`TEAM` isolation checks have been implemented and verified. The full automated test suite passes with **166 passed, 0 failed**.

---

## 2. Verification Summary

| Category | Status | Notes |
| :--- | :--- | :--- |
| Docker Compose Services | PASS | `ifi_backend`, `ifi_postgres` (TimescaleDB PG16), and `ifi_redis` (Redis 7 Alpine) all `Up` and `healthy`. |
| Alembic Migration `0020_window_scheduler` | PASS | Verified `0019_event_backbone -> 0020_window_scheduler` upgrade, downgrade to `0019_event_backbone`, and re-upgrade to `0020_window_scheduler` inside `ifi_backend`. |
| Scheduler API Endpoints | PASS | `GET /api/v1/market-flow/scheduler/health`, `/workers`, and `/lag` verified live on `http://localhost:8000` (HTTP 200). |
| M2.4.3 Test Suite (`test_window_scheduler.py`) | PASS | **3 passed, 0 failed** in 2.74s (`test_timeframes_calendars_watermarks_and_backpressure`, `test_live_supervised_worker_autonomous_runtime_and_shutdown`, `test_scheduler_isolation_db_persistence_and_apis`). |
| Full Regression Suite | PASS | **166 passed, 0 failed** in 27.41s across all M1–M2.4.3 test modules. |
| Safety & Isolation | PASS | `PERSONAL_RESTRICTED` data isolated to `personal_*` tables and excluded from `TEAM` queries; `ENABLE_LIVE_TRADING=false` enforced. |

---

## 3. Commands Executed & Observed Results

### 3.1 Alembic Migration Verification (`task-1735`)
```powershell
docker compose cp backend/app backend:/app/
docker compose cp backend/alembic backend:/app/
docker compose exec backend alembic upgrade head
docker compose exec backend alembic downgrade 0019_event_backbone
docker compose exec backend alembic upgrade head
docker compose restart backend
```
- **Result:** Exit code `0`. Cleanly applied `0019_event_backbone -> 0020_window_scheduler`, downgraded back to `0019_event_backbone`, re-upgraded to `0020_window_scheduler`, and restarted `ifi_backend`.

### 3.2 M2.4.3 Focused Tests (`task-1753`)
```powershell
Set-Location "c:\Users\saiad\OneDrive\Documents\Main Project\Institutional Flow Intelligence\backend"
..\.venv\Scripts\python.exe -m pytest tests/test_window_scheduler.py -v
```
- **Result:** `3 passed, 29 warnings in 2.74s`
  - `test_timeframes_calendars_watermarks_and_backpressure`: PASSED
  - `test_live_supervised_worker_autonomous_runtime_and_shutdown`: PASSED
  - `test_scheduler_isolation_db_persistence_and_apis`: PASSED

### 3.3 Live Docker & Endpoint Checks
```powershell
docker compose ps
Invoke-RestMethod http://localhost:8000/api/v1/market-flow/scheduler/health | ConvertTo-Json -Depth 5
Invoke-RestMethod http://localhost:8000/api/v1/market-flow/scheduler/workers | ConvertTo-Json -Depth 5
Invoke-RestMethod http://localhost:8000/api/v1/market-flow/scheduler/lag | ConvertTo-Json -Depth 5
```
- **Result:**
  - `ifi_backend`: `Up 30 seconds (healthy)`
  - `ifi_postgres`: `Up 19 hours (healthy)`
  - `ifi_redis`: `Up 9 hours (healthy)`
  - `/health`: `{"status": "healthy", "workers_registered": 0, "workers_running": 0, "backpressure_degraded": false, "in_flight": 0, ...}`
  - `/workers`: `{"items": [], "total": 0}`
  - `/lag`: `{"current_lag": 0, "in_flight": 0, "max_in_flight": 100, "is_saturated": false, "is_degraded": false, "degraded_events": 0}`

### 3.4 Full Regression Test Suite (`task-1759`)
```powershell
Set-Location "c:\Users\saiad\OneDrive\Documents\Main Project\Institutional Flow Intelligence\backend"
..\.venv\Scripts\python.exe -m pytest -v
```
- **Result:** `166 passed, 596 warnings in 27.41s` (0 failed, 0 skipped).

---

## 4. Issues Discovered & Resolved During Acceptance
1. `test_live_supervised_worker_autonomous_runtime_and_shutdown` initially failed Pydantic validation because `pending_claim_idle_ms=10` was below the `SchedulerConfig` lower bound (`ge=100`). Updated test configuration to `pending_claim_idle_ms=100`.
2. `test_scheduler_isolation_db_persistence_and_apis` initially ran concurrently while `0020_window_scheduler` was still being applied in `ifi_backend`, hitting `UndefinedTableError` on `personal_processing_windows`. Re-ran after migration completion and container restart; passed cleanly.

---

## 5. Remaining Limitations & Scope Boundaries
- Live Upstox WebSocket quote/depth frames during active NSE market hours remain pending from M2.2.7/M2.2.8 (non-blocking for M2.4.3 scheduler verification).
- Default FastAPI runtime starts with `workers_registered: 0` until provider ingestion workers are explicitly enabled/registered.
- M2.4.4+ has not been started.
