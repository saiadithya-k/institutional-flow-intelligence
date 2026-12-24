# IFI Frontend F1-R — API Integration Matrix

All API calls route through `frontend/src/services/apiClient.ts` (`AbortSignal` cancellation, typed `ApiError`, network failure detection) targeting `http://localhost:8000/api/v1`.

| Module / Route | Backend Endpoints Consumed | Status |
|---|---|---|
| Global Shell & Settings (`/settings`) | `GET /health`, `GET /monitoring/health`, `GET /auth/me`, `GET /instruments?search=...` | Live (`200`) |
| Overview (`/`) | `GET /health`, `GET /monitoring/health`, `GET /monitoring/agents`, `GET /monitoring/scheduler`, `GET /monitoring/risk-paper`, `GET /backtesting/instruments/coverage`, `GET /backtesting/runs`, `GET /backtesting/runs/{id}/equity-curve`, `GET /entitlements`, `GET /paper/accounts`, `POST /paper/accounts` | Live (`200`) |
| Markets (`/markets`) | `GET /instruments/markets`, `GET /instruments/exchanges`, `GET /instruments`, `GET /backtesting/instruments/coverage` | Live (`200`) |
| Institutional Flow (`/institutional-flow`) | Reserved per Section 10 (`docs/frontend/institutional-flow-api-mapping.md`) | Reserved Boundary |
| Multi-Timeframe (`/multi-timeframe`) | `GET /market-flow/confirmation`, `GET /market-flow/strength`, `GET /market-flow/signals/active`, `GET /market-flow/signals/rules`, `GET /market-flow/providers/capabilities` | Live (`200`) |
| Agents (`/agents`) | `GET /monitoring/agents` | Live (`200`) |
| Pipeline Monitoring (`/monitoring`) | `GET /monitoring/health`, `GET /monitoring/scheduler`, `GET /monitoring/pipelines`, `GET /monitoring/diagnostics`, `GET /monitoring/replay`, `GET /system/events/streams`, `GET /system/events/dead-letters` | Live (`200`) |
| Risk Management (`/risk`) | `GET /risk/health`, `GET /monitoring/risk-paper`, `GET /paper/accounts`, `GET /risk/limits/{id}`, `POST /risk/evaluate` | Live (`200`) |
| Paper Trading (`/paper-trading`) | `GET /paper/accounts`, `POST /paper/accounts`, `GET /paper/accounts/{id}/{positions,trades,ledger}`, `POST /paper/orders` | Live (`200`) |
| Backtesting (`/backtesting`) | `GET /backtesting/configurations`, `GET /backtesting/runs`, `GET /backtesting/instruments/coverage`, `GET /backtesting/runs/{id}/{equity-curve,drawdown}` | Live (`200`) |
| Market Regimes (`/regimes`) | `GET /backtesting/runs`, `GET /backtesting/runs/{id}/regimes` | Live (`200`) |
| Fundamentals (`/fundamentals`) & Evidence (`/evidence`) | `GET /fundamentals/{health,llm/health,companies,evidence/summary}`, `GET /sec/{companies,ownership/13f/managers}` | Live (`200`) |
| Providers (`/providers`) | `GET /entitlements`, `GET /upstox/status`, `GET /fx/coverage`, `GET /macro/health` *(Note: `/monitoring/providers` returns HTTP `500` on backend and is excluded)* | Live (`200`) |
| Administration (`/admin`) | `GET /admin/audit-logs`, `GET /auth/me`, `GET /risk/health` | Live (`200`) |
