# IFI F2 — Institutional Flow API Mapping

**Date:** 2026-12-15  
**Base URL:** `http://localhost:8000/api/v1` (via `frontend/src/services/apiClient.ts`)

| Workstation Section | Exact Endpoint(s) Used | Preserved Metadata / Fallback Behavior |
|---|---|---|
| Top Terminal Nav & Status | `GET /health`, `GET /monitoring/health`, `GET /instruments/markets`, `GET /instruments/exchanges` | Real API latency (ms), warning status, market/exchange selectors |
| KPI Strip (`Buy/Sell/Net/Counts`) | `GET /market-flow/classification/summary`, `GET /market-flow/leaderboards/companies`, `GET /market-flow/strength` | `0` verified counts shown accurately when empty; `null` never coerced to `0` |
| Left: Market Context & FII/DII | `GET /instruments?market=...`, `GET /institutional-activity/detectors` | Displays **UNAVAILABLE** state for live index spot quotes & FII/DII breakdown (not exposed by backend) |
| Left: Top Buy / Top Sell Flow | `GET /market-flow/leaderboards/companies` | Ranked by buying/selling strength; empty state when `0` ranked companies |
| Left: Sector Flow | `GET /market-flow/aggregation/sectors` | Sector-level breadth/strength bars; never inferred from ordinary price changes |
| Center: Live Market-Flow Canvas | `GET /market-flow/aggregates`, `/market-flow/strength`, `/market-flow/classification/summary` | Depth histogram & diverging green/red particle streams across `1m`, `5m`, `15m`, `1h`, `1d` |
| Center: Stock Activity Blocks | `GET /market-flow/leaderboards/companies`, `GET /market-flow/strength` | 20+20 layout density ready; sorts, filters (`All`/`Buy`/`Sell`), sector, search, fullscreen |
| Right: Selected Stock Inspector | `GET /market-flow/instruments/{key}/summary`, `/market-flow/strength/{key}`, `/confirmation/{key}/timeframes`, `/market-data/candles` | Tabs (`Order Block`, `Flow`, `Trades`, `Profile`); shows unavailable for unsupported OB high/low or trade feeds |
| Lower: Options Flow Table | No backend options flow endpoint | Displays explicit **Unavailable — Provider Does Not Expose Options Activity** state in Live mode |
| Lower: Five-Penalty / Flow Readiness | `GET /market-flow/strength/{key}/explanation`, `/market-flow/strength/health` | Surfaces M2.3.4 5 eligibility gates (`Capability`, `Mapped`, `Session`, `Quality`, `Coverage`) without modifying formula |
| Lower: Live Flow Signals | `GET /market-flow/signals/active`, `GET /market-flow/signals/summary`, `GET /institutional-activity/candidates` | Green/Red/Amber/Grey severity & verification styling; row click opens Stock Inspector |
