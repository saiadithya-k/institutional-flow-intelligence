# IFI F2 — Institutional Flow Workstation Design & Gap Audit

**Date:** 2026-12-15  
**Target Route:** `/institutional-flow` (plus sub-tab navigation integrated seamlessly inside existing router without duplicating or breaking existing F1-R2 routes).

## 1. Visual Reference Alignment (`media_1797274673082_97856bc9.jpg` + Dark Theme Mandate)
- **User Explicit Instruction:** `"all are woth dark bg"` — ALL surfaces including the KPI profit/loss tiles, Market Flow Canvas tooltip, 20+20 Stock Activity Blocks, and Selected Stock tabs must use deep dark backgrounds (`#080D11` main background, `#10191E` primary panels, `#142127` elevated surfaces, `#0D2B22` dark emerald buy-side blocks, `#2B1216` dark coral sell-side blocks) with crisp `#20D879` / `#A7F3C2` emerald and `#F06B72` / `#F5B0B4` coral contrast and `rgba(160,180,185,0.15)` hairline borders.
- **Full-Viewport Priority:** Occupies `100dvw × 100dvh` (`1920×1080`, `1600×900`, `1440×900`, `1366×768`) with desktop-first 3-column quantitative workstation density and a dedicated fullscreen toggle for the central Live Market-Flow Canvas.

## 2. Backend Capability Inspection Summary (`Stage 1 Read-Only`)
Inspecting live OpenAPI paths and `backend/app/market_data/{flow_scoring,institutional,signals,aggregation,leaderboard}` verified:
- **Implemented & Live (`200 OK`):**
  - Trade classification summary (`/market-flow/classification/summary`)
  - Flow strength & confidence (`/market-flow/strength`, `/strength/{instrument_key}`, `/strength/{instrument_key}/explanation`, `/strength/health`)
  - Multi-timeframe confirmation (`/market-flow/confirmation`, `/confirmation/{instrument_key}/timeframes`, `/confirmation/health`)
  - Institutional activity detectors & candidates (`/institutional-activity/detectors`, `/candidates`, `/instruments/{instrument_key}/summary`)
  - Sector & Market aggregations (`/market-flow/aggregation/{sectors,markets,coverage,health}`)
  - Company, Sector & Market leaderboards (`/market-flow/leaderboards/{companies,sectors,markets,coverage}`)
  - Live flow signals (`/market-flow/signals/{active,rules,summary,health}`)
  - Instrument metrics & candles (`/market-flow/instruments/{key}/{aggregates,cvd,delta,imbalance,volume-surge}`, `/market-data/{candles,trades,order-book}`)
- **Unavailable / Not Exposed by Unmodified Backend:**
  1. Live index spot feed (`NIFTY`, `BANKNIFTY` LTP/% change): No index spot ticker endpoint in backend.
  2. Participant category split (`FII` / `DII` net Cr): No exchange FII/DII participant feed endpoint in backend.
  3. Order Block zone calculator (`OB High`, `OB Low` institutional supply/demand zones): Backend calculates classified trade imbalance, CVD, and strength—not ICT order-block price boxes.
  4. Options Chain Flow (`Calls/Puts`, `Strike`, `OI Change`, `Sweep/Split`, `Premium`): No options chain endpoint in backend.
  5. Separate `Five-Penalty Model` endpoint: Backend implements M2.3.4 `FlowStrengthScoringEngine` readiness & confidence gating (`evidence_confidence.py`, `scoring.py`) with 5 core eligibility gates (`Provider Capability`, `Instrument Mapping`, `Session Validity`, `Quality Score`, `Classification Coverage`).
  6. Currently `0` persisted flow scores, `0` signals, and `0` historical candles in dev PostgreSQL.

## 3. Dual-Mode Architectural Plan
To obey strict zero-fabrication rules while delivering the full interactive visual workstation:
1. **Default Mode (`LIVE_API`):** Displays real verified backend responses everywhere, showing exact counts (`0`) and clear **UNAVAILABLE** / **NOT EXPOSED BY BACKEND** states for Indices, FII/DII split, Order Block bounds, and Options Flow without converting missing values into `0`.
2. **Optional `Design Reference Preview (20+20 Fixture)` Mode:** Explicit user toggle (labeled **`ILLUSTRATIVE 20+20 DESIGN FIXTURE — NOT LIVE MARKET DATA`**) enabling visual inspection of the full 20+20 animated stock block matrix, diverging particle flow streams, depth histogram, and HDFCBANK/NSE inspector layout against the reference spec.
