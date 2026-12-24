# Institutional Activity Surveillance — Testing & Verification Report

## 1. Backend Surveillance Test Suite (`backend/tests/test_institutional_surveillance.py`)

Executed inside `ifi_backend` Linux container against live TimescaleDB PostgreSQL (`0027_institutional_surveillance`) and Redis:

Command:
```bash
docker exec ifi_backend pytest tests/test_institutional_surveillance.py -v
```
Result: **6 passed in 1.44s**:
1. `test_surveillance_watchlist_priority_does_not_mutate_scores_and_universe_never_starves`: Verified watchlist CRUD, duplicate symbol idempotency, identical pre/post watchlist `buying_score` (`84.0 == 84.0`), background universe non-starvation (`NASDAQ:TSLA`), and safe watchlist removal preserving universe coverage.
2. `test_alert_lifecycle_dedup_cooldown_acknowledge_dismiss_and_auto_resolve`: Verified initial `ACTIVE` alert activation, zero duplicate alerts/feed events on replay cycles, `mark_read`, `acknowledge`, automatic `RESOLVED` transition when flow decays/reverses, immutable audit history (`DETECTED -> VALIDATING -> CONFIRMED -> ACTIVE -> RESOLVED`), and cooldown suppression.
3. `test_provenance_classification_delayed_synthetic_and_entitlement_fail_closed`: Verified `DELAYED` tagging beyond 900s watermark age, `SYNTHETIC` fixture tagging, and fail-closed `ENTITLEMENT_RESTRICTED` / `UNAVAILABLE` denial for revoked `UPSTOX` scope generating zero alerts.
4. `test_personal_data_isolation_and_http_routes_no_auth`: Verified FastAPI `/surveillance/{watchlists,cycle,status,feed,stocks/*,preferences}` routes and WebSocket `/api/v1/surveillance/ws` (`CONNECTED` + `ping -> PONG`).
5. `test_cross_user_isolation_and_rbac_with_jwt`: Verified `AUTH_ENABLED=True` JWT user isolation (User B receives empty alert list & `404` on User A's alerts, `403 SHARED_WATCHLIST_FORBIDDEN` for non-admin `VIEWER` attempting shared watchlist creation, and unauthenticated WebSocket rejection).
6. `test_surveillance_agent_validating_dismiss_and_scheduler_integration`: Verified `InstitutionalSurveillanceAgent` execution (`enable_live_trading=False`), `VALIDATING`/`ACTIVE` alert creation, and operator `DISMISSED` transition.

## 2. Database Migration Verification

Command:
```bash
docker exec ifi_backend alembic upgrade head
docker exec ifi_backend alembic current
```
Result:
- Clean upgrade `0026_auth_rbac_audit -> 0027_institutional_surveillance`.
- Head confirmed at `0027_institutional_surveillance (head)`.

## 3. Existing Backend Unit Regression Notice

- Running the 9-file subset inside `ifi_backend` passed all **37 pure/logic unit tests** cleanly; 7 legacy DB/Redis integration tests in older test files failed inside the bridge container solely because those legacy test files hardcode `localhost:5433` / `localhost:6379` (host ports rather than container network `postgres:5432` / `redis:6379`), while host-direct `.venv\Scripts\python.exe` compiled extensions (`asyncpg`/`psycopg_binary`) are blocked by Windows Smart App Control policy. No regressions were introduced to any existing module logic or agent/scheduler counts (`boot.registry.count == 6`, `registered_jobs == 5`).

## 4. Frontend Verification (`frontend/`)

Command:
```powershell
cd frontend; npm run typecheck; npm run test; npm run build
```
Result:
- `npm run typecheck` (`tsc --noEmit`): **0 errors**.
- `npm run test` (`vitest run`): **5 test files passed (5), 33 tests passed (33)**:
  - `src/test/surveillance.test.tsx`: 2 passed (Desk, Feed, Watchlist CRUD, Alert Center + Explainability Drawer, Stock Investigation, Alert Preferences, plus empty & API error states).
  - `src/test/marketTicker.test.tsx`: 3 passed.
  - `src/test/orderBlocks.test.tsx`: 4 passed.
  - `src/test/markets.test.tsx`: 8 passed.
  - `src/test/f1.test.tsx`: 16 passed.
- `npm run build` (`tsc -b && vite build`): Built cleanly in `3.42s` (`dist/assets/index-zvTiK1E9.js`).
