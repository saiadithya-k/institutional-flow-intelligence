# Markets Data Coverage Audit

**Date:** 2026-12-15  
**Scope:** Historical Data Coverage, Provider Operational Telemetry, Personal vs Shared Scope Isolation, and Ingestion/WebSocket Diagnostics on `/markets`.

---

## 1. Live Backend Coverage & Telemetry Snapshot Observed

| Endpoint | Live HTTP Status | Observed Values |
|---|---|---|
| `GET /api/v1/instruments/markets` | `200 OK` | `3` markets (`INDIA`, `UNITED_STATES`, `CRYPTO`) |
| `GET /api/v1/instruments/exchanges` | `200 OK` | `7` exchanges (`BINANCE`, `BSE`, `COINBASE`, `KRAKEN`, `NASDAQ`, `NSE`, `NYSE`) |
| `GET /api/v1/instruments?page=1&page_size=50` | `200 OK` | `items: []`, `total: 0` |
| `GET /api/v1/instruments/discovery-runs` | `200 OK` | `items: []`, `total: 0` |
| `GET /api/v1/backtesting/instruments/coverage` | `200 OK` | `shared_market_candles: 0`, `personal_market_candles: 0`, `shared_flow_signals: 0`, `genuine_historical_data_available: false` |
| `GET /api/v1/market-data/ingestion/status` | `200 OK` | `binance_spot` disabled (`enabled: false`), WS `running: false`, `connected: false`, `stored_candles_total: 0`, `stored_trades_total: 0` |
| `GET /api/v1/market-data/providers/binance/health` | `200 OK` | `enabled: false`, `healthy: false`, `"Binance Spot provider is disabled (BINANCE_ENABLED=false)."` |
| `GET /api/v1/market-data/providers/twelve-data/health` & `/ingestion` | `200 OK` | `enabled: false`, `healthy: false`, `stored_candles: 0`, WS `connected: false` |
| `GET /api/v1/market-data/providers/alpaca/health` & `/ingestion` | `200 OK` | `enabled: false`, `healthy: false`, `feed: "iex"`, `stored_candles: 0`, `stored_quotes: 0`, WS `connected: false` |
| `GET /api/v1/upstox/status` & `/upstox/market-data/status` | `403 Forbidden` | Owner-only personal access mode restriction (`UPSTOX_ACCESS_MODE != "personal"`) |

---

## 2. Coverage Classification Model Enforced

The frontend distinguishes six explicit lifecycle stages via `deriveCoverageStage`:
1. **`Registry Only`**: `0` persisted instruments, `0` verified candles, no active ingestion (`BINANCE`, `BSE`, `COINBASE`, `KRAKEN`, `NASDAQ`, `NSE`, `NYSE` in current live state).
2. **`Instrument Registered`**: Canonical instruments > `0`, `0` verified candles, ingestion idle.
3. **`Data Ingestion Active`**: Discovery run `RUNNING` or WebSocket connecting/connected/receiving with `0` verified candles yet.
4. **`Historical Data Available`**: Persisted candles > `0` at aggregate/provider level without per-exchange attribution (e.g. `alpaca` across `NASDAQ`/`NYSE` or `twelve_data` across `NASDAQ`/`NYSE`/`NSE`).
5. **`Verified Historical Coverage`**: Persisted candles > `0` with unambiguous 1:1 exchange attribution (currently `BINANCE` via `binance_spot`) and healthy/non-degraded feed state.
6. **`Stale or Incomplete Coverage`**: `PARTIAL_FAILURE` / `FAILED` discovery run, or degraded/failed feed while registered instruments or partial candles exist.

**Anti-False-Verification Guarantees:**
- `BINANCE` candles never mark `COINBASE` or `KRAKEN` as verified.
- `APPROVED` entitlement (e.g. `NSE_BSE_PUBLIC`) is never equated with live feed connectivity or historical OHLCV coverage.
- WebSocket `Connected` / `Receiving Events` never claims persisted TimescaleDB candles unless `stored_candles > 0`.

---

## 3. Shared vs Personal Scope Isolation

- **Shared TEAM Scope**: Displays `shared_market_candles` (`0`) and `shared_flow_signals` (`0`) from `/backtesting/instruments/coverage`.
- **Personal Restricted Scope**: Displays `personal_market_candles` (`0`) when `backtesting.read` is held, and handles `403 Forbidden` on `/upstox/status` and `/upstox/market-data/status` as `Isolated (403)` without leaking personal symbols or triggering error alarms.
- Users lacking `backtesting.read` receive `Coverage Restricted (RBAC)` without calling `/backtesting/instruments/coverage`.

---

## 4. Missing Backend Coverage API Contracts (Requires Project-Owner Approval Before Backend Changes)

The following fields requested in the audit are **not exposed by existing backend APIs** and are therefore rendered honestly as `Not exposed by API` / `Not exposed per exchange` rather than fabricated:

1. **Per-Exchange / Per-Market / Per-Asset-Class Candle Aggregates**: `GET /api/v1/backtesting/instruments/coverage` returns only global counts (`shared_market_candles`, `personal_market_candles`, `shared_flow_signals`). Proposed contract: `GET /api/v1/market-data/coverage/summary` returning grouped counts by `(market, exchange_code, asset_class, scope)`.
2. **Earliest & Latest Candle Timestamps & Timeframe Breakdown**: No endpoint returns `MIN(open_time)`, `MAX(close_time)`, or candle counts grouped by `timeframe` per exchange/instrument.
3. **Last Persistence Timestamp (`last_persisted_at`)**: WebSocket endpoints expose `last_message_at` / `last_heartbeat_at` (event receipt time), but not the timestamp of the last committed TimescaleDB candle write.
4. **Automated Freshness & Gap Completeness Score**: `MarketDataQualityEngine` (`/market-data/quality/*`) tracks only personal Upstox staleness (and returns `403` outside local personal mode); no shared historical gap/completeness endpoint exists.
5. **Per-Provider `supported_asset_classes`**: `ProviderCapability` (`backend/app/market_data/providers/contracts.py`) omits `supported_asset_classes` on `/instruments/providers`.

---

## 5. Remaining Operational Data Gaps

- All 4 streaming/historical market-data providers (`binance_spot`, `twelve_data`, `alpaca`, `upstox` in non-personal mode) are disabled or restricted in the active environment.
- PostgreSQL/TimescaleDB holds `0` canonical instruments, `0` discovery runs, `0` shared candles, and `0` personal candles.
- Genuine historical coverage cannot be claimed until provider credentials/flags are enabled by the owner and discovery + historical sync populate TimescaleDB.
