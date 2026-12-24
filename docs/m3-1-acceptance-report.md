# M3.1 — Fundamental Intelligence Data Foundation: Acceptance Report

## 1. Executive Summary
**Status:** ACCEPTED  
**Date:** 2026-12-13  
**Milestone:** M3.1 — Fundamental Intelligence Data Foundation  

All 9 fundamental database entities, Alembic migration `0022_fundamental_core`, zero-cost NSE/BSE provider adapter, versioned `fundamental.*` events via `EventBackboneService`, `/api/v1/fundamentals/` endpoints, Kalyan Jewellers validation, and full regression tests (**173 passed, 0 failed**) have been implemented and verified.

---

## 2. Changed & Created Files
- **Created (`backend/app/fundamental/`):** `__init__.py`, `enums.py`, `schemas.py`, `models.py`, `service.py`, `api/__init__.py`, `api/routes.py`
- **Populated (`backend/app/market_data/providers/nse/`):** `__init__.py`, `constants.py`, `schemas.py`, `gate.py`, `provider.py`
- **Created Migration & Tests:** `backend/alembic/versions/0022_fundamental_core.py`, `backend/tests/test_fundamental_core.py`
- **Modified:** `backend/app/entitlements/registry.py`, `backend/app/agent_framework/events.py`, `backend/app/api/router.py`, `backend/app/main.py`, `backend/app/models/__init__.py`
- **Documentation:** `docs/m3-1-fundamental-core.md`, `docs/m3-1-acceptance-report.md`

---

## 3. Database Migration & Docker Health
- **Alembic Verification:** `0021_historical_replay -> 0022_fundamental_core -> 0021_historical_replay -> 0022_fundamental_core` verified inside `ifi_backend` (exit code `0`).
- **Docker Health:** `ifi_backend`, `ifi_postgres` (TimescaleDB PG16), and `ifi_redis` (Redis 7 Alpine) all `Up` and `healthy`.

---

## 4. Live Provider Probe & Kalyan Jewellers Coverage
- **Live NSE/BSE Probe (`NseBsePublicProvider`):**
  - `NSE` (`https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=KALYANKJIL`): `available=False`, `status_code=301`, `limitation_reason="Unavailable (status=301)"`.
  - `BSE` (`https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?...strScrip=543278...`): `available=False`, `status_code=403`, `limitation_reason="Access restricted (HTTP 403); no anti-bot bypass attempted."`.
  - **Honest Coverage Reporting:** Because direct unauthenticated NSE/BSE endpoints returned HTTP 301/403 in this environment, live automated download of Kalyan Jewellers historical filings was blocked without anti-bot bypass; schema, Instrument Master linkage (`KALYANKJIL`, ISIN `INE303R01014`, BSE `543278`), non-destructive fact revisioning, shareholding, announcements, Redis events, and `/api/v1/fundamentals/*` APIs were verified end-to-end against PostgreSQL and Redis in `test_fundamental_core.py`.
- **Live Docker API Verification:** `GET http://localhost:8000/api/v1/fundamentals/health` and `/companies` returned HTTP 200.

---

## 5. Test & Regression Results
- **M3.1 Focused Suite (`tests/test_fundamental_core.py`):** **3 passed, 0 failed** in 1.88s.
- **Full Regression Suite (`..\.venv\Scripts\python.exe -m pytest -v`):** **173 passed, 0 failed** in 20.34s (up from 170 baseline).

---

## 6. Cost & Safety Verification
- **Zero-Cost-First:** No paid subscriptions, paid APIs, paid LLM calls, or external MCP connectors used.
- **Safety:** `ENABLE_LIVE_TRADING=false` remains enforced; `PERSONAL_RESTRICTED` records remain blocked from `/api/v1/fundamentals/*`.
- **Execution Boundary:** Stopped after M3.1 acceptance (M3.2+ not started).
