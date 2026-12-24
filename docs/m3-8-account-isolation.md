# IFI M3.8 — Account Ownership & Data Isolation

## 1. Server-Side Ownership Resolution
- All `/api/v1/paper/*` and `/api/v1/risk/*` endpoints derive the canonical owner from `principal.user_id` (verified JWT subject) via `PaperTradingService.validate_owner_consistency`.
- Client-supplied `X-IFI-Owner` headers can never override `principal.user_id`; any mismatch fails closed with `403 FORGED_OWNER_HEADER`.
- `PaperAccountModel.owner_user_id` and `BacktestRunModel.owner_user_id` (added in migration `0026_auth_rbac_audit`) scope DB queries and reject cross-user access with `403`.

## 2. Live-Trading & Internal Service Isolation
- `ENABLE_LIVE_TRADING=false` remains enforced; `POST /api/v1/trading/orders` and `POST /api/v1/paper/live-orders` fail closed with `403 LIVE_TRADING_DISABLED` for every role including `SUPER_ADMIN`.
- Background agents and `SupervisedStreamWorker` execute within internal lifespan service contexts without forged user headers.
