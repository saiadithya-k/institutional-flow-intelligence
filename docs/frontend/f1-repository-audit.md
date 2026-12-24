# IFI Frontend F1 — Repository Audit

**Date:** 2026-12-14  
**Toolchain Verified:** Node `v24.14.0`, npm `11.9.0`

## 1. Existing Frontend Discovery
- **Frontend Status:** No `frontend/` directory or Node workspace existed in the repository prior to F1.
- **Action:** Initialize `frontend/` using **React + TypeScript + Vite + Tailwind CSS + React Router + TanStack Query + Lucide Icons + Vitest**.
- **Backend Preservation:** FastAPI backend (M1–M3.8, Alembic head `0026_auth_rbac_audit`, 194 passing tests) is preserved with zero modifications.

## 2. Backend API Inventory (Authoritative from Source)

| Group | Method & Endpoint | Auth / Permission | Notes & Pagination |
|---|---|---|---|
| Health | `GET /api/v1/health` | Public | DB + Redis readiness probe |
| Auth | `POST /api/v1/auth/register`, `login`, `refresh` | Public (rate-limited) | Returns `UserProfileResponse` / `TokenPairResponse` |
| Auth | `GET /api/v1/auth/me`, `POST /logout`, `change-password` | Authenticated JWT | Profile, roles, permissions |
| Admin | `POST/DELETE /api/v1/admin/users/{id}/roles`, `PATCH .../status`, `GET /admin/audit-logs` | `admin.roles.manage` / `admin.users.manage` / `admin.system.manage` | `limit`, `offset` pagination on audit logs |
| System & Monitoring | `GET /api/v1/system/info`, `/monitoring/health`, `/monitoring/agents`, `/monitoring/scheduler`, `/monitoring/pipelines`, `/monitoring/events`, `/monitoring/providers`, `/monitoring/risk-paper`, `/monitoring/metrics` | `monitoring.read` | Real operational telemetry; `agents` & `scheduler` live in Docker |
| Markets & Entitlements | `GET /api/v1/instruments`, `/exchanges`, `/entitlements` | `market.read` | `limit`/`offset` or `page`/`page_size`; currently `0` instruments in `ifi_db` |
| Institutional Flow | `GET /api/v1/market-flow/trades`, `/classification/summary`, `/strength`, `/confirmation`, `/aggregation`, `/leaderboards`, `/signals/active`, `/institutional` | `flow.read` | `page`/`page_size` pagination, `scope` (`TEAM`/`PERSONAL`) |
| Risk & Paper Trading | `GET /api/v1/risk/health`, `/risk/portfolio/{id}`, `/risk/exposure/{id}`, `/risk/limits/{id}`, `POST /risk/evaluate`, `GET/POST /paper/accounts`, `POST /paper/orders`, `GET .../positions`, `trades`, `ledger`, `performance`, `reconstruct` | `risk.read`, `paper.read`, `paper.create` + server-side ownership | `ENABLE_LIVE_TRADING=false`; `/trading/orders` returns `403` |
| Backtesting & Regimes | `GET /api/v1/backtesting/health`, `/configurations`, `/runs`, `/runs/{id}/*`, `/instruments/coverage`, `POST /regime-analysis` | `backtesting.read`, `backtesting.create` + run ownership | `limit`/`offset` pagination; `coverage` reports `0` genuine candles |
| Fundamentals & Evidence | `GET /api/v1/fundamentals/*` | `fundamentals.read` | M3.1–M3.3 foundation endpoints |

## 3. Implementation Plan
1. Scaffold `frontend/` with Vite + React + TypeScript + Tailwind CSS + React Router + TanStack Query + Lucide icons + Vitest.
2. Build Dark Institutional Trading Terminal design system (`#0a0e17` canvas, `#111827` surface, `#1e293b` borders, `#06b6d4` cyan accent, tabular numerals, `prefers-reduced-motion` + manual toggle).
3. Build compact collapsible sidebar (15 permission-aware entries) + top bar (real health/connection indicator, notification drawer, user menu, logout).
4. Integrate M3.8 auth (`login`, `register`, `refresh`, `logout`, `me`) + reusable API client (`VITE_API_BASE_URL`, automatic 401 token refresh, error normalization).
5. Implement Overview dashboard using only verified APIs + modular `features/institutional-flow/` reserved boundary.
