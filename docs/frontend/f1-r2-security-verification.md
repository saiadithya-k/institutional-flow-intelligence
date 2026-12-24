# IFI Frontend F1-R2 — Security & Auth Boundary Verification

**Date:** 2026-12-14  
**Scope:** Read-only verification of `backend/app/security/dependencies.py`, `backend/app/core/config.py`, `docker-compose.yml`, and frontend session handling (`AuthContext.tsx`, `RouteGuards.tsx`). Backend files were **not** modified.

## 1. Execution Safety Guardrails
- `ENABLE_LIVE_TRADING=false`: Enforced at `Settings.enforce_live_trading_disabled` (`backend/app/core/config.py` lines 320–328; raises `ValueError` if `True`) and verified live via `GET /api/v1/system/info` (`live_trading_enabled: false`) and `GET /api/v1/risk/health`.
- Live order placement endpoint (`POST /api/v1/trading/orders`) remains blocked; frontend provides zero brokerage order UI.

## 2. Audit of `AUTH_ENABLED=false` Local-Development Configuration
Inspecting `backend/app/security/dependencies.py` (lines 25–41) and `docker-compose.yml` (lines 62–64):

### Observed Isolation Controls
1. **Production Rejection Guard:** `dependencies.py` line 31 grants the local owner `AuthenticatedPrincipal` (`user_id=00000000-0000-0000-0000-000000000002`, `username="ifi_owner"`, `is_super_admin=True`, `roles=["SUPER_ADMIN"]`) **only** when:
   - `settings.AUTH_ENABLED` is `False`, **AND**
   - `settings.APP_ENV != "production"`.
2. **Code Default:** `backend/app/core/config.py` line 29 defaults `AUTH_ENABLED: bool = True`, so unit/regression tests and unconfigured production runs enforce JWT authentication + DB RBAC deny-by-default.

### Audited Exposure / Limitation Finding (Non-Production Network Binding)
- **Observation:** In `docker-compose.yml` (lines 62–64), `backend` sets `AUTH_ENABLED: ${AUTH_ENABLED:-false}` and binds port `${APP_PORT:-8000}:8000` on `APP_HOST=0.0.0.0`.
- **Risk:** `get_current_user` checks `APP_ENV != "production"`, which isolates `production`, **but does not inspect client source IP / loopback (`127.0.0.1` / `::1`)**. Therefore, if the host firewall allows inbound LAN/external traffic to port `8000` while running `docker-compose.yml` in `development` (or `staging`) with `AUTH_ENABLED=false`, remote callers on that network reach the `SUPER_ADMIN` local-owner principal without a Bearer token.
- **Required Mitigation (Recorded Without Altering Backend):**
  - Bind Docker port strictly to loopback (`127.0.0.1:8000:8000`) when running with `AUTH_ENABLED=false`, **or** require loopback verification (`request.client.host in {"127.0.0.1", "::1"}`) in addition to `APP_ENV == "development"`, **and** keep `AUTH_ENABLED=true` for any shared or network-exposed staging host.

## 3. Frontend RBAC & Permission Handling
- `AuthContext.tsx` preserves real `/auth/login`, `/auth/register`, `/auth/refresh`, `/auth/logout`, and `/auth/me` token flows plus `hasPermission(permission)`.
- `RouteGuards.tsx` (`RequireAuth`, `RequirePermission`) remains intact; the Settings & Admin panels explicitly disclose active deployment mode, `AUTH_ENABLED` local-dev isolation, and principal permissions without fabricating fake auth state.
