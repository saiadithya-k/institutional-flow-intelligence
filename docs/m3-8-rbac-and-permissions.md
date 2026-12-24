# IFI M3.8 — RBAC & Permissions

## 1. Roles (`backend/app/security/enums.py`, `permissions.py`)
- `VIEWER`: `market.read`, `market.history.read`, `flow.read`, `fundamentals.read`, `evidence.read`
- `ANALYST`: `VIEWER` + `backtesting.read`, `backtesting.create`, `monitoring.read`
- `TRADER`: `VIEWER` + `backtesting.read`, `paper.read`, `paper.create`, `risk.read`
- `ADMIN`: `ANALYST` + `agents.read`, `admin.users.manage`, `admin.providers.manage` (cannot manage roles or system audit logs by default)
- `SUPER_ADMIN`: all 16 permissions; controlled deployment bootstrap via `SUPER_ADMIN_BOOTSTRAP_EMAIL` / `SUPER_ADMIN_BOOTSTRAP_PASSWORD` only.

## 2. Enforcement (`backend/app/security/dependencies.py`)
- `require_permission(PermissionCode)` enforces deny-by-default authorization on all protected routes and records `UNAUTHORIZED_ACCESS` in `security_audit_logs` on `403`.
- Self-role elevation and assigning `SUPER_ADMIN` without `is_super_admin` are explicitly rejected (`403`).
