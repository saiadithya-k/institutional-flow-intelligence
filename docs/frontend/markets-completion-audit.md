# Markets Page — Completion Audit

**Date:** 2026-12-15  
**Scope:** `/markets` (`frontend/src/features/modules/MarketsPage.tsx`, `frontend/src/features/modules/marketsHelpers.ts`, `frontend/src/types/api.ts`, `frontend/src/components/ui/SectionHeader.tsx`)  
**Constraint:** Zero backend modifications; zero modifications to Institutional Flow (`/institutional-flow`) or other unrelated modules.

---

## 1. Existing Functionality Verified (Pre-Pass Baseline)

Inspected against live backend (`http://localhost:8000/api/v1`) and frontend source:
- **Static Registry Endpoints**: `GET /instruments/markets` (`3` markets: `INDIA`, `UNITED_STATES`, `CRYPTO`), `GET /instruments/exchanges` (`7` exchanges: `BINANCE`, `BSE`, `COINBASE`, `KRAKEN`, `NASDAQ`, `NSE`, `NYSE`), and `GET /instruments/providers` (`5` adapters: `alpaca`, `binance_spot`, `nse_bse_public`, `twelve_data`, `upstox`) all return `200 OK`.
- **Entitlements & Coverage Endpoints**: `GET /entitlements` (`8` seeded records) and `GET /backtesting/instruments/coverage` (`shared_market_candles: 0`, `personal_market_candles: 0`, `shared_flow_signals: 0`, `genuine_historical_data_available: false`) return `200 OK`.
- **Registry vs History Separation**: Baseline UI displayed `REGISTRY LOADED · 0 HISTORY` and avoided fabricating instruments or candles.

---

## 2. Missing Functionality & Contract Bugs Identified

1. **Instrument Explorer API Contract Mismatches**:
   - `MarketsPage.tsx` previously sent `exchange_code=` instead of `exchange=`, and `limit=50` instead of `page=` + `page_size=` to `GET /instruments` (`backend/app/market_data/api/routes.py`).
   - `InstrumentItem` in `frontend/src/types/api.ts` expected non-existent `canonical_symbol`, `exchange_code`, `sector`, and `is_active` fields instead of backend `InstrumentResponse` fields (`symbol`, `trading_symbol`, `exchange: { exchange_code }`, `currency`, `status`, `isin`, `exchange_instrument_id`, `lot_size`, `tick_size`, `first_seen_at`, `last_seen_at`).
2. **Exchange Registry Filtering Gaps & False Verification Risk**:
   - `selectedExchange` dropdown and `search` input did not filter the Exchange Registry table.
   - Currency and timezone filters were missing, and incompatible `selectedExchange` values were not reset when switching market/asset class.
   - `Operational Feed` column previously evaluated `totalCandles > 0 ? "Verified" : "Registry Only (0 Bars)"` globally across *every* active exchange — meaning candles for Binance would falsely mark NYSE/NSE/Coinbase/Kraken as `"Verified"`.
3. **Instrument Explorer Missing Controls**:
   - Lacked server-side pagination (`page`, `page_size`), column sorting (`symbol`, `exchange`, `asset_class`), `currency` filter forwarding, structured detail drawer fields, and per-tab Retry recovery.
4. **Provider Adapters & Entitlements State Conflation**:
   - Only showed `authorization_status` and `is_enabled`; omitted `Configured`, `Connected`, `Receiving Data`, `Persisting Verified Data`, access scope (`TEAM` vs `PERSONAL`), data classification, limitation notes, and telemetry timestamps.
   - Did not query provider-specific health/ingestion endpoints (`/market-data/providers/{binance,twelve-data,alpaca}/{health,ingestion}`, `/upstox/{status,market-data/status}`).
5. **Missing Coverage & Ingestion Diagnostics Views**:
   - No per-exchange Historical Data Coverage breakdown, no Coverage Lifecycle stage classification, no Shared vs Personal scope isolation summary, and no multi-provider 8-state WebSocket/Ingestion diagnostics tab.
6. **Defensive Parsing & Retry Gaps**:
   - Lacked schema-safe parsers for `null`, non-array, or malformed API responses and lacked explicit Refresh/Retry actions.

---

## 3. Changes Implemented

- **`frontend/src/types/api.ts`**:
  - Aligned `InstrumentItem` with `InstrumentResponse` (while keeping optional compatibility aliases `canonical_symbol`, `exchange_code`), expanded `EntitlementItem`, and added `DiscoveryRunItem`, `ProviderWebSocketStatus`, `BinanceHealthResponse`, `TwelveDataHealthResponse`, `TwelveDataIngestionResponse`, `AlpacaHealthResponse`, `AlpacaIngestionResponse`, `UpstoxStatusResponse`, and `UpstoxMarketDataStatusResponse`.
- **`frontend/src/features/modules/marketsHelpers.ts`**:
  - Added strict defensive parsers (`parseMarketsResponse`, `parseExchangesResponse`, `parseProvidersResponse`, `parseEntitlementsResponse`, `parseInstrumentsResponse`, `parseDiscoveryRunsResponse`, `parseCoverageResponse`).
  - Added `sortInstruments`, `getInstrumentSymbol`, `getInstrumentExchangeCode`, `normalizeProviderKey`.
  - Implemented 8-state `deriveIngestionState` (`Idle`, `Connecting`, `Connected`, `Receiving Events`, `Persisting Events`, `Degraded`, `Disconnected`, `Failed`).
  - Implemented 6-state `buildProviderOperationalRows` (`Configured`, `Enabled`, `Authorized`, `Connected`, `Receiving Data`, `Persisting Verified Data`).
  - Implemented 6-stage `deriveCoverageStage` & `buildExchangeCoverageRows` (`Registry Only`, `Instrument Registered`, `Data Ingestion Active`, `Historical Data Available`, `Verified Historical Coverage`, `Stale or Incomplete Coverage`) with strict anti-false-attribution rules.
- **`frontend/src/features/modules/MarketsPage.tsx`**:
  - Added **Refresh** button with last-refreshed timestamp, malformed-payload warning banner, and Retry buttons on registry and instrument errors.
  - Added Currency and Timezone dropdown filters, unified Search/Market/Exchange/Asset-Class filtering with incompatible-selection auto-reset and Reset button.
  - Fixed `GET /instruments` query params (`exchange`, `currency`, `page`, `page_size`), added server-side pagination controls (`25`/`50`/`100` rows/page, Previous/Next), client-side page sorting (`Symbol`, `Exchange`, `Asset Class`), and structured Instrument Detail Drawer.
  - Expanded to 5 tabs: **Exchange Registry**, **Instrument Explorer**, **Provider Adapters & Entitlements** (with clickable Provider Detail Drawer), **Historical Data Coverage**, and **Ingestion & WebSocket**.
  - Handled `403 Forbidden` cleanly on `/upstox/*` and `/backtesting/instruments/coverage` (`RBAC` / personal-mode isolation) without failing the page.
- **`frontend/src/components/ui/SectionHeader.tsx`**:
  - Added responsive `flex-wrap` and `min-w-0` so narrow viewports wrap header actions cleanly without clipping.

---

## 4. Backend API Limitations (No Backend Files Modified)

1. **`GET /api/v1/monitoring/providers` returns `500 Internal Server Error`**: `PipelineMonitoringService.list_providers()` calls `self.provider_registry.list_all()`, which does not exist on `ProviderRegistry` (`list_capabilities()`). Excluded cleanly; Markets uses working `/instruments/providers`, `/entitlements`, and provider health/ingestion endpoints instead.
2. **`GET /api/v1/instruments` lacks server-side sorting**: `InstrumentRepository.list_instruments()` orders strictly by `Instrument.id.asc()`. Sorting is performed on the currently fetched page and explicitly disclosed when `total > page_size`.
3. **`ProviderCapability` omits `supported_asset_classes`**: `/instruments/providers` does not return `supported_asset_classes` on the serialized `ProviderCapability` schema (`contracts.py`). UI states `Asset classes per adapter: Not exposed by /instruments/providers`.
4. **`nse_bse_public` exposes no REST health/ingestion endpoint**: Only capabilities and entitlement metadata are exposed via HTTP.
5. **Coverage & persistence telemetry granularity**: Documented in detail in [markets-data-coverage-audit.md](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/markets-data-coverage-audit.md).
