# IFI Frontend F1-R — Phase A Repository & API Audit

**Date:** 2026-12-14  
**Scope:** Read-only pre-redesign inspection of `frontend/` and live FastAPI `/api/v1/*` contracts (`backend` untouched per directive).

## 1. Component & File Classification Matrix

| File / Module | Current State | Classification | F1-R Action |
|---|---|---|---|
| `frontend/package.json` | React 19, Vite 6.1, TS 5.7, Tailwind 3.4, TanStack Query 5, React Router 7, Lucide React, Vitest 3.0.5 | **Preserve** | Keep zero-cost open-source dependencies; add zero paid libraries. |
| `frontend/src/services/apiClient.ts` | Fetch wrapper with `AbortSignal`, Bearer token injection, `401` refresh retry, `BACKEND_UNAVAILABLE` network error mapping | **Improve** | Preserve core fetch/retry/cancellation; expose typed error codes (`HTTP_403`, `HTTP_500`, network offline) cleanly. |
| `frontend/src/features/auth/AuthContext.tsx` | Manages JWT session, `hasPermission()`, and `ifi_reduced_motion` toggle | **Improve** | Probe `GET /api/v1/auth/me` on mount even without refresh token so `AUTH_ENABLED=false` local owner (`ifi_owner`, `SUPER_ADMIN`) populates permissions seamlessly without forcing a login wall. |
| `frontend/src/features/auth/{LoginPage,RouteGuards}.tsx` | Optional login UI and `RequireAuth`/`RequirePermission` guards | **Improve** | Keep `RequirePermission` functional for permission checks; render `LoginPage` cleanly in shared Obsidian Graphite design on `/login` without blocking local single-user sessions. |
| `frontend/src/styles/index.css` & `tailwind.config.js` | Warm dark surface CSS classes & Google Fonts setup | **Improve** | Replace ad-hoc classes with strict design tokens for graphite layers, hairline borders, amber/copper/cyan/semantic palette, typography scale, tabular numerals, and z-index layers. |
| `frontend/src/lib/motion/*` | *Does not exist yet* (only 1 keyframe `panelEnter` in CSS) | **Create** | Create reusable zero-cost motion primitives (`MotionPrimitives.tsx`, `tokens.ts`) supporting page entrance, panel reveal, tab/drawer/modal transitions, numeric highlight pulse, and `prefers-reduced-motion` / manual `Reduce Motion` respect. |
| `frontend/src/components/layout/{AppShell,navigation}.ts` | Compact collapsible icon-rail shell, top search modal (`⌘+Space`), `/health` status pill | **Improve** | Refine into institutional desktop workstation header + organized sidebar navigation groups (`Research`, `Execution`, `Operations`, `Platform`), add live **Global Search** across modules + live `/instruments` + endpoint directory + recent items, and dual health status (`/health` + `/monitoring/health` warnings). |
| `frontend/src/components/charts/ObsidianCharts.tsx` | Custom SVG area + bar charts (only covers area + bars) | **Improve** | Upgrade with interactive crosshair, hover tooltips, range slicing, smooth transitions, clean zero/empty states, and add a reusable **Drawdown Chart** and **Distribution / Allocation Chart** for Backtesting & Regimes. |
| `frontend/src/components/ui/{Badge,Button,Input,MetricCard,SectionHeader,StatePanels,StatusIndicator,ToastProvider}.tsx` | Base UI primitives + `DataTable` missing | **Improve + Extend** | Unify around structured graphite panels (`rounded-lg`/`rounded-xl`), compact tabular metadata, add institutional `DataTable`, `Tabs`, `DrawerPanel`, and distinct 5-state panels (`Zero`, `No Records`, `API Unavailable`, `Permission Denied`, `Unverified`). |
| `frontend/src/features/dashboard/OverviewPage.tsx` | Asymmetric 2-column dashboard wired to `/health`, `/monitoring/*`, `/backtesting/*`, `/paper/accounts`, `/entitlements` | **Improve** | Keep asymmetric density & zero-fake-data discipline; add live pipeline/quality warning visibility, market availability summary, and clean distinction between synthetic backtest curve vs genuine candle coverage (`0`). |
| `frontend/src/features/institutional-flow/InstitutionalFlowPage.tsx` | Reserved boundary noting `/api/v1/market-flow/*` | **Preserve** | Strictly preserve reserved design per Section 10; apply shared terminal frame/surface tokens only without adding leaderboard or flow charts. |
| `frontend/src/features/dashboard/ModulePlaceholderPage.tsx` | Nonfunctional placeholder showing static endpoint string lists on 12 routes | **Replace** | Replace across all 12 routes (`markets`, `multi-timeframe`, `agents`, `monitoring`, `risk`, `paper-trading`, `backtesting`, `regimes`, `fundamentals`, `evidence`, `providers`, `admin`) with real, working terminal feature workspaces; delete or retire static placeholder use from implemented routes. |
| `frontend/src/features/dashboard/SettingsPage.tsx` | Basic toggle card for `Reduce Motion` | **Improve** | Expand with workspace mode telemetry, live API connection diagnostics, accessibility (`Reduce Motion`), and current session/principal inspection. |
| `frontend/src/test/f1.test.tsx` | 3 Vitest tests covering offline error, sidebar toggle, reduced motion, and `/institutional-flow` | **Improve** | Expand test coverage to cover real module views, global search interaction, empty/unavailable/zero-record states, and `Reduce Motion`. |

## 2. Nonfunctional Placeholders Identified
In `frontend/src/App.tsx`, all 12 module routes below currently mount `ModulePlaceholderPage` ("Integration Pending" with raw endpoint strings):
1. `/markets`
2. `/multi-timeframe`
3. `/agents`
4. `/monitoring`
5. `/risk`
6. `/paper-trading`
7. `/backtesting`
8. `/regimes`
9. `/fundamentals`
10. `/evidence`
11. `/providers`
12. `/admin`

And in `frontend/src/components/layout/navigation.ts`, those items carry `status: "Integration Pending"`. After F1-R, all 12 will be live modules (only `/institutional-flow` retains `"Reserved Design"`).

## 3. Live API Verification & Schema Findings (`http://localhost:8000/api/v1`)
Live probing during Phase A revealed actual backend shapes and operational state:
- `GET /api/v1/health`: HTTP `200` — `status: "healthy"`, TimescaleDB `2.32.2` (`4.4ms`), Redis (`0.49ms`).
- `GET /api/v1/monitoring/health`: HTTP `200` — `service_status: "healthy"`, `processing_status: "degraded"`, `warnings: ["inactive_consumers:1"]`. *(Important discrepancy: `/health` alone does not show `inactive_consumers:1`; top shell and Monitoring must surface both).*
- `GET /api/v1/auth/me`: HTTP `200` (with `AUTH_ENABLED=false` in Docker) — returns `username: "ifi_owner"`, `is_super_admin: true`, `roles: ["SUPER_ADMIN"]`, and 17 granular permissions. *(Discrepancy fixed in F1-R: `AuthContext` previously skipped `/auth/me` when no `refresh_token` existed in `sessionStorage`, leaving `user=null`.)*
- `GET /api/v1/monitoring/agents`: HTTP `200` — `total: 6` operational agents (`market_data`, `data_quality`, `provider_health`, `institutional_flow`, `recovery_diagnostics`, `supervisor`), `state: "running"`.
- `GET /api/v1/monitoring/scheduler`: HTTP `200` — `registered_jobs: 5`, `enabled_jobs: 5`, `workers_running: 1`.
- `GET /api/v1/backtesting/instruments/coverage`: HTTP `200` — `shared_market_candles: 0`, `personal_market_candles: 0`, `shared_flow_signals: 0`, `genuine_historical_data_available: false`.
- `GET /api/v1/backtesting/runs`: HTTP `200` — persisted synthetic backtest runs (`is_synthetic: true`, `data_coverage_pct`, `performance`, `drawdown`, `equity-curve`, `regimes`).
- `GET /api/v1/instruments/markets` & `/exchanges`: HTTP `200` — 3 markets (`INDIA`, `UNITED_STATES`, `CRYPTO`), exchanges (`NSE`, `BSE`, `NYSE`, `NASDAQ`, `BINANCE`, `COINBASE`, `KRAKEN`); `GET /api/v1/instruments` currently returns `total: 0`.
- `GET /api/v1/risk/health`: HTTP `200` — `paper_trading_only: true`, `live_trading_enabled: false`, `config_version: "3.6.0"`.
- `GET /api/v1/paper/accounts`: HTTP `200` — `items: []`, `total: 0` (supports `POST /api/v1/paper/accounts` and `POST /api/v1/paper/orders`).
- `GET /api/v1/entitlements`: HTTP `200` — seeded provider entitlements (`ALPACA`, `BINANCE`, `FRANKFURTER`, `FRED`, `SEC_EDGAR`, `TWELVE_DATA`, `UPSTOX`).
- `GET /api/v1/monitoring/providers`: **Returned HTTP `500` Internal Server Error** on live Docker backend. *(Backend untouched per directive; UI Providers & Monitoring pages will rely on working `/entitlements`, `/upstox/status`, `/fx/coverage`, `/macro/health`, `/market-data/ingestion/status` and handle `/monitoring/providers` gracefully with honest error display rather than crashing.)*
- `GET /api/v1/fundamentals/companies`, `/sec/companies`, `/fundamentals/evidence/summary`: HTTP `200` — currently `0` persisted records (`total: 0`, `total_documents: 0`).
- `GET /api/v1/admin/audit-logs`: HTTP `200` — real persisted security audit events.

## 4. Constraints Confirmed
- Backend remains **completely unmodified** during F1-R.
- `ENABLE_LIVE_TRADING=false` remains strictly enforced; paper trading is explicitly simulated only.
- Institutional Flow visualization stays strictly reserved per Section 10.
- Zero paid dependencies or UI templates.
