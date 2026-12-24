# IFI M3.8 — Secrets & Deployment Security

## 1. Secret Validation
- `Settings.validate_security_secrets()` (`backend/app/core/config.py`) requires `JWT_SECRET_KEY` (>= 32 characters) whenever `APP_ENV=production` and fails closed on startup if missing or short.
- `.env` and `.env.local` are excluded in `.gitignore`; `.env.example` provides non-secret templates.

## 2. CORS, Rate Limiting & Network Hardening
- `CORS_ORIGINS` uses explicit origin allowlists (no wildcard `*` with `allow_credentials=True`).
- `AuthRateLimiter` bounds `/auth/register`, `/auth/login`, and `/auth/refresh` attempts (`HTTP 429` on excess).
- PostgreSQL (`ifi_postgres`) and Redis (`ifi_redis`) communicate over the private Docker bridge network `ifi_network`.
- In production, `APP_ENV=production` disables `/docs`, `/redoc`, and `/openapi.json`, and `--reload` must be omitted from the Uvicorn command.
