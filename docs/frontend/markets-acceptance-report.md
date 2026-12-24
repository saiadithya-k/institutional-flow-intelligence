# Markets Page — Final Acceptance Report

**Date:** 2026-12-15  
**Scope:** STOCK PRO — IFI `/markets` (`MarketsPage.tsx`)  
**Status:** COMPLETE — AWAITING PROJECT-OWNER REVIEW (No backend files or `/institutional-flow` modified)

---

## 1. Existing Functionality Verified

- Static market & exchange metadata endpoints (`GET /api/v1/instruments/markets` returning `3` markets, `GET /api/v1/instruments/exchanges` returning all `7` configured exchanges: `BINANCE`, `BSE`, `COINBASE`, `KRAKEN`, `NASDAQ`, `NSE`, `NYSE`).
- Provider registry (`GET /api/v1/instruments/providers` returning `5` adapters: `alpaca`, `binance_spot`, `nse_bse_public`, `twelve_data`, `upstox`) and entitlements (`GET /api/v1/entitlements` returning `8` records).
- Honest zero-data separation: `Registry Loaded · 0 History` badge, `0` persisted instruments (`GET /api/v1/instruments`), `0` genuine DB candles (`GET /api/v1/backtesting/instruments/coverage`).

## 2. Missing Functionality Identified

- **API Contract Mismatches**: `MarketsPage.tsx` sent `exchange_code` instead of `exchange` and `limit=50` instead of `page`/`page_size` to `GET /instruments`; `InstrumentItem` referenced non-existent `canonical_symbol`/`exchange_code`/`sector` fields.
- **Registry Filter & Attribution Gaps**: Exchange dropdown and search did not filter the Exchange Registry; currency and timezone filters were absent; `Operational Feed` marked all active exchanges `"Verified"` whenever global `totalCandles > 0`.
- **Instrument Explorer Gaps**: Lacked server-side pagination controls, column sorting, currency filtering, structured canonical metadata drawer, and per-tab Retry recovery.
- **Provider & Diagnostics Gaps**: Conflated entitlement status with operational readiness; lacked separated `Configured`, `Enabled`, `Authorized`, `Connected`, `Receiving Data`, and `Persisting Verified Data` states; lacked multi-provider 8-state WebSocket/Ingestion diagnostics (`Idle`, `Connecting`, `Connected`, `Receiving Events`, `Persisting Events`, `Degraded`, `Disconnected`, `Failed`); lacked 6-stage Coverage Lifecycle classification and Shared vs Personal scope isolation breakdown.
- **Schema Safety**: Lacked defensive parsing for `null`, malformed arrays, or unexpected object shapes.

## 3. Changes Implemented

- [api.ts](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/frontend/src/types/api.ts): Aligned `InstrumentItem`, `EntitlementItem`, `DiscoveryRunItem`, and typed provider health/ingestion/Upstox status schemas.
- [marketsHelpers.ts](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/frontend/src/features/modules/marketsHelpers.ts): Implemented defensive parsers, instrument normalization & sorting, 8-state ingestion diagnostics classifier, 6-state provider operational builder, and 6-stage coverage lifecycle calculator.
- [MarketsPage.tsx](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/frontend/src/features/modules/MarketsPage.tsx): Added Refresh & Retry controls, malformed-payload alerts, unified Market/Exchange/Currency/Timezone/Asset-Class/Search filtering with auto-reset consistency, paginated & sortable Instrument Explorer with structured Detail Drawer, 5-tab layout (**Exchange Registry**, **Instrument Explorer**, **Provider Adapters & Entitlements**, **Historical Data Coverage**, **Ingestion & WebSocket**), and clean `403` isolation for personal-mode/RBAC endpoints.
- [SectionHeader.tsx](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/frontend/src/components/ui/SectionHeader.tsx): Added `flex-wrap` and `min-w-0` for narrow viewport wrapping.
- [markets.test.tsx](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/frontend/src/test/markets.test.tsx): Added 8 comprehensive unit & integration tests covering all Section 8 scenarios.

## 4. Backend API Limitations

- `GET /api/v1/monitoring/providers` returns HTTP `500` on backend (`ProviderRegistry` lacks `.list_all()`); omitted cleanly.
- `GET /api/v1/instruments` does not support server-side sorting (orders by `Instrument.id ASC`); sorting operates on the current server page.
- `GET /api/v1/instruments/providers` (`ProviderCapability`) omits `supported_asset_classes`.
- `GET /api/v1/backtesting/instruments/coverage` exposes only global totals (`shared_market_candles`, `personal_market_candles`, `shared_flow_signals`) — per-exchange candle counts, earliest/latest candle timestamps, per-timeframe counts, `last_persisted_at`, and gap/freshness scores are **Not exposed by API** and documented in [markets-data-coverage-audit.md](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/markets-data-coverage-audit.md).
- `nse_bse_public` exposes no REST health/ingestion telemetry endpoint.

## 5. Tests and Build Results

Executed post-final-edit in `frontend/`:
- **`npm run typecheck`** (`tsc --noEmit`): Passed (`0` errors).
- **`npm run test`** (`vitest run`): **`2` test files passed (`24` tests passed)** in `12.36s`:
  - `src/test/markets.test.tsx`: **`8 passed (8)`** (filtering & consistency, pagination/params/sorting/drawer, 6-state provider & 403 isolation, 8-state ingestion & 6-stage coverage logic, anti-false-attribution, malformed payloads, network outage + Retry, personal vs shared isolation).
  - `src/test/f1.test.tsx`: **`16 passed (16)`** (all existing terminal regression checks intact).
- **`npm run build`** (`tsc -b && vite build`): Passed in `6.23s` (`1699` modules; `dist/assets/index-CJNYe9K4.css` `73.68 kB`, `dist/assets/index-DEUQFpxx.js` `614.56 kB`).
- **Backend Integrity**: `0` backend files modified; `/institutional-flow` untouched.

## 6. Screenshots Inspected

Live `/markets` page (`http://localhost:3000/markets` connected to `http://localhost:8000/api/v1`) captured via headless Edge (`msedge --headless=new`) and visually inspected:
- [markets-desktop.png](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/screenshots/markets-desktop.png) (`1440×900`): Full-viewport edge-to-edge layout, 4 KPI cards aligned on 1 row, filter toolbar & 5 tabs on clean rows, all 7 exchanges rendered with `REGISTRY ONLY (0 BARS)`, zero clipping or horizontal overflow.
- [markets-tablet.png](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/screenshots/markets-tablet.png) (`768×1024`): Clean 2×2 KPI grid, wrapping filter controls and tabs, horizontally scrollable `DataTable`.
- [markets-mobile.png](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/screenshots/markets-mobile.png) (`390×844`): KPI cards stack cleanly in 1 column, `SectionHeader` action controls wrap cleanly below the subtitle, and filter pills wrap cleanly; note that `AppShell.tsx`'s global top header (`min-w-[200px]` search trigger + utility buttons beside the `70px` sidebar) introduces minor shell-level horizontal clipping below `~430px` (kept untouched outside `/markets` scope).

## 7. Remaining Operational Data Gaps

- All 7 exchanges remain `Registry Only` (`0` persisted canonical instruments, `0` shared candles, `0` personal candles, `0` discovery runs) until provider flags/credentials are enabled and discovery + TimescaleDB historical ingestion are executed.
- Per-exchange historical coverage breakdown, candle min/max timestamps, and persistence timestamps await project-owner approval of the backend contracts listed in [markets-data-coverage-audit.md](file:///c:/Users/saiad/OneDrive/Documents/Main%20Project/Institutional%20Flow%20Intelligence/docs/frontend/markets-data-coverage-audit.md).

**Next Action:** Stopped after Markets page completion pass. Awaiting project-owner review.
