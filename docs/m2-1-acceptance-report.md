# M2.1 Acceptance Report — Provider-Independent Market Data Architecture & Instrument Master

**Date:** 2026-12-10  
**Scope:** M2.1 Provider-Independent Market Data Architecture and Instrument Master  
**Status:** **PASS — All M2.1 Implementation, Migration, API, and Regression Checks Verified**

---

## 1. Confirmation of Scope & M1 Preservation

- **No external market providers connected:** Zero live NSE, NYSE, NASDAQ, or Crypto provider connections or API keys were added.
- **M1 functionality intact:** All 38 M1 tests, `/api/v1/health*`, `/api/v1/system/info`, `/docs`, PostgreSQL/TimescaleDB, Redis, and Docker Compose services remain operational and healthy.

---

## 2. Files Created and Modified

### Created
- `backend/app/market_data/__init__.py`
- `backend/app/market_data/interfaces.py`
- `backend/app/market_data/domain/__init__.py`, `enums.py`, `identifiers.py`, `entities.py`
- `backend/app/market_data/exchanges/__init__.py`, `registry.py`
- `backend/app/market_data/providers/__init__.py`, `base.py`, `contracts.py`, `registry.py`
- `backend/app/market_data/instruments/__init__.py`, `models.py`, `schemas.py`, `repository.py`, `discovery.py`, `service.py`
- `backend/app/market_data/api/__init__.py`, `routes.py`
- `backend/alembic/versions/0001_instrument_master.py`
- `backend/tests/test_market_data_domain.py`, `test_market_data_providers.py`, `test_market_data_db_and_discovery.py`, `test_market_data_api.py`
- `docs/m2-market-data-architecture.md`
- `docs/m2-1-acceptance-report.md`

### Modified
- `backend/app/models/__init__.py` (exported `Exchange`, `Instrument`, `ProviderInstrumentMapping`, `InstrumentDiscoveryRun`)
- `backend/app/api/router.py` (included `/instruments` router under `/api/v1`)
- `backend/app/core/config.py` (added `DISCOVERY_DEFAULT_PAGE_SIZE`, `DISCOVERY_MAX_BATCH_SIZE`, `DISABLED_PROVIDERS`)
- `backend/app/agent_framework/events.py` (compatibly added 4 instrument discovery events without altering the original 10)
- `backend/tests/test_agent_framework.py` (updated event contract test to assert all 10 core events + 4 discovery events)

---

## 3. Database Schema & Migration Details

- **Migration:** `0001_instrument_master` applied cleanly via `docker compose exec backend alembic upgrade head`.
- **Tables Created (standard relational reference tables, no hypertables):**
  - `exchanges`, `instruments`, `provider_instrument_mappings`, `instrument_discovery_runs` (+ `alembic_version`).
- **Key Constraints & Indexes Verified in PostgreSQL (`\dt`, `\di`):**
  - `uq_instruments_exchange_symbol_asset_class` (`exchange_id`, `symbol`, `asset_class`)
  - `uq_instruments_exchange_ext_id` (partial unique `WHERE exchange_instrument_id IS NOT NULL`)
  - `uq_instruments_exchange_isin_asset` (partial unique `WHERE isin IS NOT NULL`)
  - `uq_provider_mapping_active_ext` (partial unique `WHERE is_active IS TRUE`)
  - `uq_provider_mapping_active_inst` (partial unique `WHERE is_active IS TRUE`)

---

## 4. Commands Executed & Results

1. **Alembic Migration:**
   - `docker cp backend/alembic/. ifi_backend:/app/alembic/; docker compose exec backend alembic upgrade head; docker compose exec backend alembic current`
   - Result: `0001_instrument_master (head)` applied cleanly.
2. **PostgreSQL Schema Inspection:**
   - `docker exec ifi_postgres psql -U ifi_user -d ifi_db -c "\dt" -c "\di"`
   - Result: All 5 tables and 26 indexes/constraints present.
3. **Complete Pytest Suite:**
   - `Push-Location backend; ..\.venv\Scripts\python.exe -m pytest -v; Pop-Location`
   - Result: **49 passed in 0.97s** (38 M1 + agent framework tests + 11 M2.1 domain/provider/DB/discovery/API tests).
4. **Live Docker & HTTP Endpoint Verification:**
   - `docker compose ps` → `ifi_backend`, `ifi_postgres`, `ifi_redis` all **Up (healthy)**.
   - Verified `HTTP 200` on `/api/v1/health`, `/api/v1/health/database`, `/api/v1/health/redis`, `/api/v1/system/info`, `/api/v1/instruments/markets`, `/api/v1/instruments/exchanges`, `/api/v1/instruments/providers`, `/api/v1/instruments`, `/api/v1/instruments/discovery-runs`, and `/docs`.

---

## 5. Known Limitations

- **Docker Image Rebuild:** `docker compose up --build` failed on the local network due to an external TLS proxy (`x509: certificate signed by unknown authority` fetching `python:3.12-slim` metadata). The running `ifi_backend` container uses the already-built image with `./backend/app` volume-mounted and `alembic/` synced via `docker cp`.
- **Windows Host `psycopg` DLL:** Windows Application Control blocks `.venv` `psycopg_binary` (`libpq`), so Alembic runs inside `ifi_backend` (`docker compose exec backend alembic ...`), while async PostgreSQL tests run on the host via `asyncpg`.
- **No Live Providers:** `ProviderRegistry` starts empty by design until M2.2+ adapters are implemented.

