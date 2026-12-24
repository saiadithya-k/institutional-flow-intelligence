# IFI M3.8 — Security Audit Report

**Date:** 2026-12-14  
**Baseline Audited:** 191 passed, 0 failed; Alembic head `0025_backtesting_and_regimes`; `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy; `ENABLE_LIVE_TRADING=false`; 0 genuine historical candles/instruments in `ifi_db`.

## 1. Existing Authentication & Authorization Status
- **Authentication:** None. No user table, password hashing, JWT/session issuance, or token revocation existed prior to M3.8.
- **Authorization / RBAC:** None. No role or permission enforcement existed on API routes.
- **Account Ownership:** M3.6 (`backend/app/paper_trading/api.py`, `backend/app/risk/api.py`) relied on a client-supplied `X-IFI-Owner` HTTP header. A client-supplied header is **not** proof of identity and can be forged by any caller.
- **Frontend:** No `frontend/` application exists in this repository (deferred pending UI design reference).

## 2. Endpoint Inventory & Risks Identified
| Endpoint Group | Pre-M3.8 State | Risk | Target M3.8 Policy |
|---|---|---|---|
| `GET /api/v1/health`, `/health/*` | Public | Safe for Docker healthcheck | Public (`health` probe) |
| `GET /api/v1/system/info` | Public | Exposes runtime metadata | Authenticated (`monitoring.read` or `VIEWER+`) |
| `POST /api/v1/auth/*` | Missing | N/A | Public (`register`, `login`, `refresh` rate-limited) / Authenticated (`logout`, `me`, `change-password`) |
| `GET/POST /api/v1/paper/*`, `/risk/*` | `X-IFI-Owner` header only | Header spoofing / cross-account access | Authenticated + `paper.read`/`paper.create`/`risk.read` + server-side user ownership |
| `POST /api/v1/trading/orders`, `/paper/live-orders` | Public 403 guard | Must remain permanently blocked | Permanently blocked (`403 LIVE_TRADING_DISABLED`) |
| `GET/POST /api/v1/backtesting/*` | Unauthenticated | Unrestricted compute & run listing | Authenticated + `backtesting.read`/`backtesting.create` + run ownership |
| `GET/POST /api/v1/monitoring/*`, `/scheduler/*`, `/replay/*`, `/orchestration/*` | Unauthenticated | Operational telemetry & job control exposed | Role/permission-restricted (`monitoring.read`, `agents.read`, `admin.system.manage`) |
| `GET/POST /api/v1/entitlements/*` | Unauthenticated | Provider entitlement visibility | Authenticated (`market.read` / `admin.providers.manage`) |
| Market Data / Flow / Signals / Fundamentals / Macro / SEC | Unauthenticated | Unrestricted data access | Authenticated (`market.read`, `flow.read`, `fundamentals.read`, `evidence.read`) |
| Admin (`/api/v1/admin/*`) | Missing | Needed for user/role/provider management | `admin.users.manage`, `admin.roles.manage`, `admin.system.manage` |

## 3. Secrets & Deployment Security Audit
- **Signing Secret:** No `JWT_SECRET_KEY` existed in `Settings` or `.env.example`. Production must fail closed if `JWT_SECRET_KEY` is missing or weak (`< 32` chars).
- **CORS:** `CORS_ORIGINS` uses an explicit list in `docker-compose.yml` (`http://localhost:3000,http://localhost:5173`), avoiding wildcard `*` with `allow_credentials=True`.
- **`.gitignore`:** `.env` and `.env.local` are excluded from Git.
- **Database & Redis:** Internal Docker bridge network (`ifi_network`); ports `5433` (mapped to `5432`) and `6379` are bound locally for dev/test.

## 4. Proposed Architecture & Migration (`0026_auth_rbac_audit`)
- Package: `backend/app/security/` (`enums.py`, `models.py`, `schemas.py`, `passwords.py`, `tokens.py`, `rate_limit.py`, `dependencies.py`, `service.py`, `routes.py`, `admin_routes.py`).
- Migration `0026_auth_rbac_audit`: `security_users`, `security_roles`, `security_permissions`, `security_user_roles`, `security_role_permissions`, `security_refresh_tokens`, `security_revoked_tokens`, `security_audit_logs`, plus `owner_user_id` column on `paper_accounts` and `backtest_runs`.
