# M2.2.6 Acceptance Report — Provider Entitlement & Data Access-Control Framework

**Review Date:** 2026-12-12  
**Status:** ACCEPTED (Hardened fail-closed enforcement verified; 106 passing tests; Alembic `0007_provider_entitlements` at head; live Docker endpoints verified)

## 1. Enforcement Gaps Discovered & Fixed

1. **Optional `policy_service` Bypass:** Initially, ingestion services skipped entitlement checks when `policy_service is None`. **Fixed:** Added `enforce_shared_pipeline_access()` and `enforce_derived_output_access()` in `backend/app/entitlements/policy.py`; all 6 ingestion services (`BinanceIngestionService`, `TwelveDataIngestionService`, `AlpacaIngestionService`, `FxIngestionService`, `MacroIngestionService`, `SecIngestionService`) now fail closed (`DataAccessDeniedError`) whenever `policy_service` is `None` or denied.
2. **Unchecked Secondary Ingestion & Redis Publishers:** `BinanceIngestionService.sync_trades`, `AlpacaIngestionService.sync_latest_quotes`, `FxIngestionService.refresh_currencies`, `SecIngestionService.sync_filings` / `sync_ownership_for_cik`, and all 4 Redis Stream publishers (`BinanceEventPublisher`, `FxEventPublisher`, `MacroEventPublisher`, `SecEventPublisher`) lacked fail-closed gates. **Fixed:** Enforced `enforce_shared_pipeline_access()` and `derived_sources` lineage validation on every ingestion method and Redis publisher, plus `BinanceEventPublisher(..., policy_service=data_access_policy_service)` in `app/main.py` lifespan.
3. **API Route Enforcement:** Sync routes and Binance team dashboard read routes (`GET /api/v1/market-data/candles`, `GET /api/v1/market-data/trades`) were not wired to `data_access_policy_service`. **Fixed:** Wired `request.app.state.data_access_policy_service` into all sync routes and added `DASHBOARD_DISPLAY` (`TEAM` scope) enforcement to Binance candle/trade endpoints.
4. **Provider Alias Normalization:** `BinanceEventPublisher` defaults `source_agent_id="binance_spot_provider"`. **Fixed:** Added `"BINANCE_SPOT_PROVIDER": "BINANCE"` to `_PROVIDER_ALIASES` in `backend/app/entitlements/registry.py`.

## 2. Seeded Provider Status & Operational Impact

| Provider | Status | Classification | Operational Impact |
| :--- | :--- | :--- | :--- |
| `FRANKFURTER` | `APPROVED` | `PUBLIC` | Permitted for shared ingestion, storage, analytics, and internal team display (`redistribution=False`, `commercial_use=False`). |
| `SEC_EDGAR` | `APPROVED` | `PUBLIC` | Permitted for shared ingestion, storage, analytics, and internal team display (`redistribution=False`, `commercial_use=False`). |
| `BINANCE` | `UNVERIFIED` | `LICENSED_RESTRICTED` | Shared ingestion, Redis publishing, and team dashboard display remain **blocked (403)** pending formal authorization evidence. |
| `FRED` | `UNVERIFIED` | `LICENSED_RESTRICTED` | Shared ingestion and Redis publishing remain **blocked (403)** pending API credential & series-level copyright review. |
| `TWELVE_DATA` | `UNVERIFIED` | `LICENSED_RESTRICTED` | Shared ingestion remains **blocked (403)** pending formal commercial/team license verification. |
| `ALPACA` | `UNVERIFIED` | `LICENSED_RESTRICTED` | Shared ingestion remains **blocked (403)** pending Basic IEX team-display/redistribution verification. |
| `UPSTOX` | `UNVERIFIED` | `PERSONAL_RESTRICTED` | Disabled seed (`PERSONAL` scope only); **permanently blocked** from shared pipelines, Redis streams, and team display. |

*Note: Blocking unverified providers is an intentional fail-closed compliance control, not a proven licensing violation.*

## 3. Verification Matrix

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Full pytest suite | PASS | `106 passed` in `6.32s` (`..\.venv\Scripts\python.exe -m pytest -v`) |
| Alembic migration | PASS | `0007_provider_entitlements (head)` via `docker compose exec backend alembic current` |
| Docker Compose services | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy |
| Live entitlement & blocked endpoints | PASS | `GET /api/v1/entitlements` (200), `GET /api/v1/entitlements/upstox/status` (200), `GET /api/v1/market-data/candles?symbol=BTCUSDT` (403 `data_access_denied`) |

## 4. Remaining Limitations

1. **No Admin Authentication / RBAC Layer:** No HTTP mutation endpoints (`POST`/`PATCH`/`DELETE`) are exposed on `/api/v1/entitlements`.
2. **In-Memory Runtime Registry Seeded at Lifespan:** `app.state.entitlement_registry` is seeded at startup while PostgreSQL tables (`provider_entitlements`, `entitlement_audit_log`) are provisioned by migration `0007`.
