# IFI Frontend F1-R2 — Architecture Changes

**Date:** 2026-12-14  
**Constraint Verified:** Zero backend files, database models, or migrations modified (`Get-ChildItem backend/` confirmed zero writes).

## 1. Command Centre Re-Architecture (`OverviewPage.tsx`)
Replaced the consumer fintech card-deck layout with a 6-pillar institutional quantitative workstation layout preserving live API wiring:
- **A. Market Intelligence Summary:** Primary focus (`8 cols`) featuring market/venue/adapter counts, genuine DB candle coverage (`0` vs synthetic flag), WebSocket idle status, and edge-to-edge `ObsidianAreaChart`.
- **B. Institutional Activity:** Preserved reserved `/institutional-flow` entry point alongside real `/market-flow/signals/summary` counts and explicit `Awaiting Verified Trades` boundary state.
- **C. Multi-Timeframe Intelligence:** Live `/market-flow/confirmation` count and unavailable status note when 0 trades are present.
- **D. Market Regime Context:** Live classification, engine version (`3.7.0`), and bar-count explanation from `/backtesting/runs/{id}/regimes`.
- **E. Operational Intelligence:** Agent running counts (`6/6`), worker counts (`1`), scheduler job counts (`5/5`), actionable degraded warning banner linking to `/monitoring`, and sorted duration bars.
- **F. Paper Portfolio:** Non-decorative structured panel with account selector, virtual cash, `Simulated Paper Only` safety indicator, ledger status, account creation modal, and quick navigation to `/risk` and `/paper-trading`.

## 2. Domain Workspace Refinements
- **`MarketsPage.tsx`:** Added `asset_class` filter strip (`EQUITY`, `ETF`, `INDEX`, `CRYPTO_SPOT`, `CRYPTO_PERPETUAL`, `CRYPTO_FUTURE`), provider adapter & entitlement tab (`/instruments/providers` + `/entitlements`), ingestion WebSocket telemetry, and explicit `Registry Only (0 Bars)` labeling.
- **`AgentsPage.tsx`:** Built a 3-column interactive runtime topology reflecting exact wiring from `backend/app/agents/{bootstrap,operational}.py` (`WindowSchedulerService`, `SupervisedStreamWorker`, `MarketDataAgent`, `DataQualityAgent`, `ProviderHealthAgent`, `InstitutionalFlowAgent`, `SupervisorAgent`, `RecoveryDiagnosticsAgent`, `ifi:stream:agent.events`, `ifi:stream:market_flow.events`), explicit 4-category status strip, and widened `8/4` column split eliminating horizontal clipping.
- **`MonitoringPage.tsx`:** Surfaced actionable consumer inactivity details (`/monitoring/consumers`), consumer lag (`/system/events/consumers`), event backbone publish/process/DLQ metrics (`/system/events/health`), scheduler tick timeline, and click-to-inspect drawer.
- **`RiskManagementPage.tsx`:** Added intentional onboarding empty state linking to `/paper-trading`, real configured limits & exposure tables (`/risk/limits/{id}`, `/risk/exposure/{id}`), explainable decision output, and in-session evaluation history.
- **`PaperTradingPage.tsx`:** Prominent `PAPER ONLY EXECUTION MODE` header, `/performance` + `/reconstruct` ledger verification tab, simulated order ticket (`POST /api/v1/paper/orders`), and risk outcome banner.
- **`BacktestingPage.tsx`:** Complete 5-tab workstation (`Curves & Metrics`, `Regimes & Signals`, `Trade Stats`, `Compare Runs`, `Execution Assumptions`) distinguishing genuine history vs `is_synthetic=true` and displaying `var_methodology` explanations whenever Sharpe/VaR are `null`.
- **`SettingsPage.tsx`:** Added `/system/info`, active principal permissions count, and explicit `AUTH_ENABLED=false` local-dev isolation audit panel.

## 3. Shared Component & Motion Refinements
- `AppShell.tsx`: Added `ArrowDown`/`ArrowUp`/`Enter` keyboard navigation to Global Search modal.
- `ObsidianCharts.tsx`: Switched line reveal to `clipPath: inset(0 0 0 0)` triggered only on new data + `motionEnabled`, eliminating stroke-dashoffset partial-render artifacts under `preserveAspectRatio="none"`.
- `Button.tsx`: Added `whitespace-nowrap shrink-0` preventing multi-line label wrapping.
- `types/api.ts`: Extended typed contracts for monitoring consumers, event health, system info, instrument providers, ingestion status, and backtest signal summaries.
