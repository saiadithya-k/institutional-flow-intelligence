# F2 — Testing & Multi-Resolution Visual QA Report

## 1. Automated Verification Summary
All checks ran cleanly in `frontend/` after the final code edit (`MarketFlowCanvas.tsx` and `MarketContextPanel.tsx`):

| Check | Command | Scope | Result |
| :--- | :--- | :--- | :--- |
| TypeScript Check | `cd frontend; npm run typecheck` | Full frontend (`tsc --noEmit`) | **PASS (exit 0)** |
| Automated Test Suite | `cd frontend; npm run test` | `src/test/f1.test.tsx` (13 Vitest + RTL tests) | **PASS (13 passed, 0 failed)** |
| Production Bundle | `cd frontend; npm run build` | `tsc -b && vite build` | **PASS (exit 0, built in 3.84s, `index-CY2mpADY.js`)** |

### Key F2 Test Cases Verified (`frontend/src/test/f1.test.tsx`)
1. `renders F2 Institutional Flow Workstation in honest Live API mode by default`: Confirms default `mode="live"` displays `Live Backend Telemetry Connected`, `0 Stock Activity Blocks Available`, and honest `Options Chain Flow Unavailable` without fabricating figures.
2. `supports F2 Design Preview (20+20) toggle, stock block filtering, inspector selection, and fullscreen canvas`: Switches to `Design Preview (20+20)`, asserts `ILLUSTRATIVE 20+20 DESIGN FIXTURE` banner, `Buy Build-Up (20)` + `Sell Build-Up (20)` blocks, verifies clicking `TCS` updates `StockInspector`, validates Sell filter + ticker search (`TITAN`), tests inspector tab switching (`Profile`), and verifies fullscreen toggle + `Escape` close.
3. `stops particle RAF animation loop cleanly when Reduce Motion is active on /institutional-flow`: Verifies clicking `Toggle reduced motion` sets `ifi_reduced_motion="1"` and halts `requestAnimationFrame` scheduling.

## 2. Live Browser Visual Inspection (Headless Edge)
Real rendered screenshots were captured against live Vite dev server (`http://localhost:3000`) connected to Docker backend (`http://localhost:8000`) and visually inspected via `read_file`:

- `docs/frontend/screenshots/f2-live-1920x1080.png` (`1920×1080`, Live Mode): Verified honest `0` telemetry counts, `UNAVAILABLE` badges on non-live feeds (`NIFTY 50`, `BANKNIFTY`, `FII`, `DII`), live API latency readout (`4.7ms`), zero overlapping empty-state badges, and zero white/pastel cards.
- `docs/frontend/screenshots/f2-preview-1920x1080.png` (`1920×1080`, Preview Mode): Verified 8 dark KPI tiles, left butterfly depth histogram (`+4k..-4k`), diverging emerald buy & coral sell Bezier curves with particles, 20+20 dark blocks grid with mini histograms, dark `HDFCBANK` Stock Inspector, and Intraday Candlestick + Volume SVG.
- `docs/frontend/screenshots/f2-preview-1440x900.png` (`1440×900`, Preview Mode): Verified responsive compaction without clipping or horizontal overflow.
- `docs/frontend/screenshots/f2-preview-1366x768.png` (`1366×768`, Preview Mode): Initially spotted `BANKNIFTY` touching `52,890.15` in the narrow left context panel; fixed by right-aligning price/% stacked inside `MarketContextPanel.tsx` and re-verified cleanly in the updated screenshot.
