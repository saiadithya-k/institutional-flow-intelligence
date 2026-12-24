# F2 — Institutional Flow Workstation Architecture

## 1. Overview & Module Boundaries
The **F2 — STOCK PRO IFI Institutional Flow Workstation** is implemented at `/institutional-flow` (`frontend/src/features/institutional-flow/`) strictly inside the existing React + TypeScript + Vite frontend while leaving **0 files modified in `backend/`**.

### Modular Architecture (`frontend/src/features/institutional-flow/`)
- `flowWorkstation.css`: GPU-composited shaped gradient borders (`mask-composite: exclude`), radial atmospheric melts, frosted pill docks (`backdrop-filter: blur(14px)`), sonar origin pulse, and shimmer gauges (all strictly disabled under `.reduce-motion` / `prefers-reduced-motion`).
- `types.ts`: Strict TypeScript interfaces (`FlowDataMode`, `FlowCanvasMetric`, `FlowTimeframe`, `FlowWorkstationDataset`, `StockFlowItem`, `OptionsFlowRow`, `GateCheckItem`, `FlowSignalRow`, `VerificationStatus`).
- `useInstitutionalFlowData.ts`: Dual-mode React Query data layer:
  - **`live` (default)**: Queries real FastAPI endpoints (`/health`, `/market-flow/classification/summary`, `/market-flow/strength`, `/market-flow/aggregation/sectors`, `/market-flow/signals/active`, `/market-flow/strength/health`, `/market-data/candles`). Never converts `null` into `0`, never generates synthetic stocks, and preserves `UNAVAILABLE` states for missing feeds.
  - **`preview` (explicit operator opt-in)**: Activated only via the `Design Preview (20+20)` header switch or `?preview=1`. Loads `buildIllustrativeFixtureDataset(timeframe)` clearly tagged `ILLUSTRATIVE 20+20 DESIGN FIXTURE`.
- `referenceFixture.ts`: Isolated 20+20 dark design fixture (`HDFCBANK`..`DIVISLAB` buy blocks, `JUBLFOOD`..`CANBK` sell blocks) with deterministic multi-timeframe flow arrays and 13-bar OHLCV candle series.
- `FlowTerminalHeader.tsx`: Terminal header with integrated sub-view controls (`Flow Dashboard`, `Order Blocks`, `Institutional Activity`, `Five-Penalty Model`, `Leaderboards`, `Alerts`), router navigation links (`Overview`, `Multi-Timeframe`), `Live Backend API` / `Design Preview (20+20)` toggle, Market (`ALL`/`INDIA`/`UNITED_STATES`/`CRYPTO`) and Exchange (`ALL`/`NSE`/`BSE`/`NASDAQ`/`BINANCE`) selectors, status/latency pill, and static `PAPER ONLY` badge (`ENABLE_LIVE_TRADING=false`).
- `FlowKpiStrip.tsx`: 8 dark telemetry KPI cards (`Market Status`, `Profit (Buy Flow)`, `Loss (Sell Flow)`, `Net Flow`, `Total Scrips`, `Long Build-Up`, `Short Build-Up`, `Flow Balance`).
- `MarketContextPanel.tsx`: Left column (`Market Context` index tiles, `Institutional Categories` FII/DII cards, clickable `Top Buy Flow` / `Top Sell Flow` lists, `Sector Flow (NET)` horizontal bars).
- `MarketFlowCanvas.tsx`: Interactive SVG butterfly depth histogram (`+4k..-4k`) + diverging emerald/coral Bezier flow ribbons, moving directional flow particles (`requestAnimationFrame`), hover telemetry overlay, crosshair, metric/timeframe switches, and accessible Fullscreen overlay (`ESC` close).
- `StockActivityGrid.tsx`: 4-column `20 Buy + 20 Sell` dark block grid (`#0B221A` / `#231014`) with inline mini histograms, `All` / `Buy Build-Up` / `Sell Build-Up` tabs, ticker search, sector filter, sorting (`strength`, `net_flow`, `change_pct`), and 40/page pagination.
- `StockInspector.tsx`: Right column inspector with symbol/exchange/status header, `localStorage`-persisted favorite star (`ifi_flow_favorites`), detail telemetry modal trigger, 4 dark tabs (`Order Block | Flow | Trades | Profile`), Order Block zone bar (`OB High` / `OB Low` / `Strength`), Long/Short distribution bar, MTF (`1m`–`1d`) table, and dark SVG Intraday Candlestick + Volume chart with crosshair tooltip.
- `LowerAnalyticsRow.tsx`: Bottom 3-column row (`Options Flow & Block Prints`, `Five-Penalty Model & Gates` M2.3.4 readiness badges + score gauge, and clickable `Live Flow Signals` feed).
- `InstitutionalFlowWorkspace.tsx` & `InstitutionalFlowPage.tsx`: Top-level layout orchestrator integrating all workstation zones within `AppShell`'s full-viewport `100dvw × 100dvh` dark canvas (`#080D11`).

## 2. Visual & Theme Guarantees
- Deep dark palette strictly enforced throughout (`#080D11` canvas, `#10191E` panels, `#142127` controls, `#0B221A` / `#20D879` buy blocks, `#231014` / `#F06B72` sell blocks) with zero white or light pastel block surfaces.
- Backend M2.3.4 scoring formulas (`buying_strength`, `selling_strength`, `evidence_confidence`, and readiness gates) remain untouched on the FastAPI backend.
