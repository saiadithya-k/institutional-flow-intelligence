# IFI Frontend F1-R2 — API Integrity & Honest State Report

**Date:** 2026-12-14  
**Live Backend Verified:** `http://localhost:8000/api/v1/*`

## 1. Verified Live API Bindings (Zero Hardcoded Production Metrics)
Every scalar, table row, warning, and chart series displayed in F1-R2 maps directly to live backend responses:

| Endpoint | Verified Live Status | Consumed By | Honest State Handling |
|---|---|---|---|
| `GET /health` & `GET /monitoring/health` | `200 OK` | `AppShell`, `Overview`, `Monitoring`, `Settings` | Surfaces both `healthy` DB/Redis AND `processing_status: degraded` (`inactive_consumers:1`) |
| `GET /auth/me` | `200 OK` (`ifi_owner`) | `AuthContext`, `Settings`, `Admin` | Populates permissions cleanly in `AUTH_ENABLED=false` dev mode; falls back on 401 |
| `GET /system/info` | `200 OK` | `Settings` | Displays real environment, Python version (`3.12.16`), and `live_trading_enabled: false` |
| `GET /instruments/{markets,exchanges,providers}` & `GET /instruments` | `200 OK` (`0` instruments) | `Overview`, `Markets`, Global Search | Separates `7` static exchanges from `0` synced instruments & `0` DB candles (`Registry Only`) |
| `GET /market-data/ingestion/status` | `200 OK` | `Overview`, `Markets` | Displays `binance_spot` disabled state and `websocket.connected: false` |
| `GET /monitoring/agents` | `200 OK` (`6` agents) | `Overview`, `Agents` | Distinguishes Running (`6/6`), Healthy (`6/6`), Scheduled (`5/6`), Verified Market Data (`NO / 0 BARS`) |
| `GET /monitoring/consumers` & `/system/events/{consumers,streams,health,dead-letters}` | `200 OK` | `Monitoring` | Exposes exact consumer inactivity (`>32,500s`), `messages_published`, `messages_processed: 0`, `dlq_count: 0` |
| `GET /monitoring/{scheduler,pipelines,replay}` | `200 OK` | `Overview`, `Monitoring` | Shows `5/5` jobs, `0` pipelines, `0` replay jobs honestly |
| `GET /backtesting/{configurations,runs,instruments/coverage}` & `/runs/{id}/{equity-curve,drawdown,performance,trades,signals,regimes}` | `200 OK` | `Overview`, `Backtesting`, `MarketRegimes` | Displays `SYNTHETIC FIXTURE NOTICE` when `is_synthetic=true` and backend methodology when Sharpe/VaR are `null` |
| `GET/POST /paper/accounts`, `/accounts/{id}/{positions,trades,ledger,performance,reconstruct}`, `POST /paper/orders` | `200 OK` | `Overview`, `PaperTrading`, `Risk` | Shows `0 Accounts` / `NO RECORDS` with onboarding CTA until user initializes a paper account |
| `GET /risk/{health,limits,exposure}` & `POST /risk/evaluate` | `200 OK` | `Risk`, `Overview`, `Settings` | Never invents risk limits when no account exists |
| `GET /entitlements`, `/upstox/status`, `/fx/coverage`, `/macro/health` | `200 OK` | `Overview`, `Providers` | Excludes broken `/monitoring/providers` (`500`) safely without failing the UI |
| `GET /market-flow/{confirmation,strength,signals/rules,signals/active,signals/summary,providers/capabilities}` | `200 OK` | `Overview`, `MultiTimeframe` | Displays `0` observations / `Awaiting Verified Trades` |
| `GET /fundamentals/*` & `GET /sec/*` & `GET /admin/audit-logs` | `200 OK` | `Fundamentals`, `Evidence`, `Admin` | Honest `0` counts for uningested companies/docs; real persisted audit logs |

## 2. Backend Endpoints Requiring Parameters or Restricted Scope (Observed During Inspection)
- `GET /market-data/quality/{overview,providers,staleness}` returned `403 Forbidden` (scoped authorization boundary); not called on unauthenticated/shared summary cards.
- `GET /system/events/pending` returned `422` without `?stream_name=...&group_name=...`; UI uses `/system/events/streams` and `/system/events/consumers` cleanly.
- `GET /monitoring/providers` returned `500 Internal Server Error`; omitted cleanly without masking provider health via working `/entitlements`, `/instruments/providers`, `/upstox/status`, `/fx/coverage`, and `/macro/health`.
