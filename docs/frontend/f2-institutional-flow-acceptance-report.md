# F2 — STOCK PRO IFI Institutional Flow Workstation Acceptance Report

**Milestone:** F2 — Institutional Flow Workstation (`/institutional-flow`)
**Status:** **ACCEPTED (Ready for Review)**
**Live Trading Flag:** `ENABLE_LIVE_TRADING=false` (PAPER ONLY preserved)

---

## 1. Non-Negotiable Compliance Checklist

| Requirement | Verification Result | Evidence |
| :--- | :--- | :--- |
| Zero backend files modified | **VERIFIED** | Only files under `frontend/` and `docs/frontend/` were added or edited; `backend/` M2.3/M3 APIs & DB schemas untouched. |
| Honest Live Mode by default | **VERIFIED** | `InstitutionalFlowWorkspace` defaults to `mode="live"`, reading live `/market-flow/*`, `/market-data/candles`, and `/health` endpoints, displaying exact `0` counts and `UNAVAILABLE` where live DB candles/trades or optional feeds (FII/DII, Options sweeps, Index quotes) do not exist. |
| Explicit 20+20 Dark Design Preview | **VERIFIED** | `Design Preview (20+20)` switch renders an explicitly labeled `ILLUSTRATIVE 20+20 DESIGN FIXTURE` showing 20 Buy (`#0B221A`) + 20 Sell (`#231014`) blocks, Bezier particle canvas, and candlestick OHLCV telemetry. |
| Dark Theme Fidelity Across All Blocks | **VERIFIED** | Inspected refreshed `1920×1080`, `1440×900`, and `1366×768` PNG screenshots: unified warm obsidian (`#0b0a09` / `#0d0c0b`), `terminal-panel` (`#141210`), warm copper (`#e07b42`), soft emerald (`#3ee08f`), and refined coral rose (`#f26b6b`), matching `index.css`, `OverviewPage.tsx`, and `ObsidianCharts.tsx` with zero overlapping boxes or horizontal overflow. |
| Five-Penalty & M2.3.4 Integrity | **VERIFIED** | Displays M2.3.4 readiness gates (`Provider Capability`, `Instrument Mapping`, `Session Validity`, `Quality Failure`, `Classification Coverage`) with honest methodology provenance note. |
| All F1-R2 Routes & Features Preserved | **VERIFIED** | All 13 frontend Vitest suites (F1-R2 routes, RBAC checks, `/evidence` hardening, `/institutional-flow` F2 workstation) pass `13/13`. |

## 2. Verification Commands Executed After Final Edit
1. `cd frontend; npm run typecheck` -> Exit `0`
2. `cd frontend; npm run test` -> Exit `0` (`1 passed (1)`, `13 passed (13)`)
3. `cd frontend; npm run build` -> Exit `0` (`dist/assets/index-CY2mpADY.js`, built in `3.84s`)
4. Headless Microsoft Edge screenshot capture + visual inspection of `f2-live-1920x1080.png`, `f2-preview-1920x1080.png`, `f2-preview-1440x900.png`, and `f2-preview-1366x768.png`.

## 3. Deliverables Produced
- **Workstation Code:** `frontend/src/features/institutional-flow/{types.ts,referenceFixture.ts,useInstitutionalFlowData.ts,FlowTerminalHeader.tsx,FlowKpiStrip.tsx,MarketContextPanel.tsx,MarketFlowCanvas.tsx,StockActivityGrid.tsx,StockInspector.tsx,LowerAnalyticsRow.tsx,InstitutionalFlowWorkspace.tsx,InstitutionalFlowPage.tsx}`
- **Shell & Tests:** `frontend/src/components/layout/AppShell.tsx`, `frontend/src/test/f1.test.tsx`
- **Documentation & Screenshots:**
  - `docs/frontend/f2-institutional-flow-design-audit.md`
  - `docs/frontend/f2-institutional-flow-api-mapping.md`
  - `docs/frontend/f2-institutional-flow-architecture.md`
  - `docs/frontend/f2-institutional-flow-motion-system.md`
  - `docs/frontend/f2-institutional-flow-testing-report.md`
  - `docs/frontend/f2-institutional-flow-acceptance-report.md`
  - `docs/frontend/screenshots/f2-{live-1920x1080,preview-1920x1080,preview-1440x900,preview-1366x768}.png`
