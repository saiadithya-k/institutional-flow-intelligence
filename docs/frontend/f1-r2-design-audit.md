# IFI Frontend F1-R2 — Pre-Modification Design & Functionality Audit

**Date:** 2026-12-14  
**Baseline Reviewed:** 8 desktop screenshots (`1440×940`) from F1-R (`overview.png`, `markets.png`, `agents.png`, `monitoring.png`, `risk.png`, `paper-trading.png`, `backtesting.png`, `settings.png`) + full source inspection of `frontend/src/` and `backend/app/agents/{bootstrap,operational}.py`.

## 1. Visual & Functional Deficiencies Observed in F1-R Baseline

### Overview (`OverviewPage.tsx` / `overview.png`)
- **Primary Visual Focus Misaligned:** The right column features a bright copper `Paper Accounts` decorative card deck + `IFI PAPER` balance card and large CTA `Explore Institutional Flow` spotlight card—making paper wallet decoration dominate over institutional market intelligence.
- **Missing Command Centre Structure:** Does not organize sections cleanly around the 6 institutional command-centre pillars (Market Intelligence Summary, Institutional Activity entry/state, Multi-Timeframe Intelligence, Market Regime context, Operational Intelligence, Paper Portfolio).
- **Unnecessary Visual Flourish:** Oversized decorative 3D metallic rings artwork and multi-layer translucent VISA-style card mockups resemble a fintech wallet app rather than an institutional quantitative research terminal.

### Markets (`MarketsPage.tsx` / `markets.png`)
- **Registry vs Operational Verification Blurred:** Currently lists exchanges (`BINANCE`, `BSE`, `COINBASE`, `KRAKEN`, `NASDAQ`, `NSE`, `NYSE`) as `ACTIVE` in the exchange registry without clearly separating static exchange registration from actual provider ingestion / historical candle verification (`0` instruments, `0` genuine DB candles).
- **Missing Controls & Coverage Context:** Missing explicit asset-class filter pills (`EQUITY`, `ETF`, `INDEX`, `CRYPTO_SPOT`, etc.), provider capability/entitlement strip (`/instruments/providers` + `/entitlements`), and live ingestion/staleness status (`/market-data/ingestion/status`).

### Agents (`AgentsPage.tsx` / `agents.png`)
- **No Topology Visualization:** Renders a flat 6-row table and a duration bar chart (`last_duration_ms`), with truncated X-axis label `institution...`.
- **Missing 4-State Semantics:** Does not distinguish *Agent Running*, *Agent Healthy*, *Processing Events*, and *Processing Verified Market Data*.
- **Fix Plan:** Inspecting `backend/app/agents/bootstrap.py` and `operational.py` confirmed exact topology:
  - `WindowSchedulerService` (`ifi:lock:scheduler_cycle`) triggers 5 scheduler jobs executing `DataQualityAgent`, `ProviderHealthAgent`, `InstitutionalFlowAgent`, `MarketDataAgent`, and `SupervisorAgent`.
  - Agents emit typed events onto `ifi:stream:agent.events` (personal: `ifi:personal:agent.events`) and `ifi:stream:market_flow.events`.
  - `SupervisedStreamWorker` (`ifi-market-raw-worker`) consumes `ifi:stream:market.raw` (`ifi-workers` group) into `WindowSchedulerService` and `PipelineMonitoringService`.
  - `RecoveryDiagnosticsAgent` reads `PipelineMonitoringService.evaluate_alerts()` on-demand (explaining `0` periodic executions).

### Monitoring (`MonitoringPage.tsx` / `monitoring.png`)
- **Non-Actionable Warning Banner:** Shows raw text `Warning: inactive_consumers:1` without revealing which consumer (`ifi-market-raw-worker`), on which stream (`ifi:stream:market.raw`), exact `last_activity_at`, `inactivity_seconds` (`>31,794s`), or root cause (`0` messages published to `ifi:stream:market.raw`).
- **Missing Details:** Needs scheduler job list/timeline, `/monitoring/consumers` table, `/system/events/consumers` lag breakdown, `/system/events/health` delivery telemetry (`messages_published`, `messages_processed`, `dlq_count`), and clickable diagnostic drawer.

### Risk Management (`RiskManagementPage.tsx` / `risk.png`)
- **Crude Output Pane & Weak Onboarding:** Right pane displays raw `<pre>JSON.stringify(...)</pre>` when idle (`{"info": "Select an account or run evaluation."}`), and missing-account empty state has no direct link button to `/paper-trading`. Missing risk metrics breakdown, exposure display (`/risk/exposure/{id}`, `/risk/portfolio/{id}`), evaluation history tracking in session, and explainable triggered-rule rendering.

### Paper Trading (`PaperTradingPage.tsx` / `paper-trading.png`)
- **Missing Lifecycle, Reconstruction & Performance:** Missing `/paper/accounts/{id}/performance` and `/paper/accounts/{id}/reconstruct` verification panel, and simulated order lifecycle / risk check result banner.

### Backtesting (`BacktestingPage.tsx` / `backtesting.png`)
- **Missing Core Inspection Tabs:** Currently plots only Equity vs Drawdown and 2 summary metrics (`Total Return %`, `Max Drawdown %`). Omits `/backtesting/runs/{id}/performance` (Sharpe, Sortino, Volatility, Downside Deviation, Historical VaR 95 with methodology explanation showing *why* `null` when `< 20` observations), `/trades`, `/signals`, `/regimes` regime-based performance, execution assumptions, and side-by-side run comparison!

### Settings (`SettingsPage.tsx` / `settings.png`)
- **Minimalist Utility Card:** Only toggles Reduce Motion and prints 3 latency cards; omits deployment environment, `AUTH_ENABLED` mode / local-dev isolation disclosure, `/system/info` runtime metadata (`python_version`, `api_prefix`), and active session / permission audit summary.

## 2. F1-R2 Implementation Plan (Ordered)
1. **Shared Foundation (`types/api.ts`, `MotionPrimitives.tsx`, `AppShell.tsx`, `ObsidianCharts.tsx`):**
   - Extend `MotionPrimitives.tsx` cleanly (no bloat) + add optional SVG path-draw animation when series updates arrive (disabled under Reduce Motion) + keyboard accessibility for search & focus management.
   - Tighten top bar & navigation spacing cleanly.
2. **Command Centre `OverviewPage.tsx`:**
   - Replace wallet card deck + decorative rings with structured 6-pillar institutional Command Centre grid: (A) Market Intelligence Summary, (B) Institutional Activity Boundary/State, (C) Multi-Timeframe Intelligence, (D) Market Regime Context, (E) Operational Intelligence (Agents, Scheduler, Consumer Warnings), (F) Paper Portfolio Status + Account selector/creator.
3. **Research & Operations Workspaces (`MarketsPage.tsx`, `AgentsPage.tsx`, `MonitoringPage.tsx`):**
   - Separate registry from operational coverage + add asset-class filters & staleness/provider panels in Markets.
   - Interactive verified 6-agent SVG topology + 4-state badges + fixed bar chart labels + drawer in Agents.
   - Actionable `inactive_consumers:1` breakdown + consumer lag + event backbone metrics + scheduler timeline + drawer in Monitoring.
4. **Execution & Control Workspaces (`RiskManagementPage.tsx`, `PaperTradingPage.tsx`, `BacktestingPage.tsx`, `SettingsPage.tsx`):**
   - Interactive Risk onboarding + exposure/limits cards + structured decision visualizer (no raw default JSON blob!).
   - Paper Trading with `PAPER ONLY` lock header, account selector, positions/orders/fills/ledger/reconstruct + risk feedback.
   - Full Backtesting analytics suite (Equity, Drawdown, Performance with VaR/Sharpe null explanations, Regimes, Signals, Execution Assumptions, Run Comparison).
   - Settings with `/system/info`, session inspection, deployment mode, and `AUTH_ENABLED=false` boundary audit card.
5. **Visual QA (`1440×940` screenshots on all 8 routes), Vitest expansion (`f1.test.tsx`), `typecheck`, `vite build`, and all 6 `f1-r2-*.md` reports.**
