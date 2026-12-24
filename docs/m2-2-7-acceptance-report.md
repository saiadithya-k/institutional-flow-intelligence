# M2.2.7 Acceptance Report — Upstox Personal Research Market Data Integration

**Review Date:** 2026-12-12  
**Status:** ACCEPTED (Pending local owner Analytics Token configuration for live connectivity)

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Upstox configuration & secret redaction | PASS | `UPSTOX_ENABLED=false`, `UPSTOX_ACCESS_MODE="personal"`, `SecretStr` token, `redact_upstox_secrets()` |
| Entitlement & scope isolation | PASS | `UPSTOX` seeded `PENDING` / `PERSONAL` / `PERSONAL_RESTRICTED`; `TEAM`/`ORGANIZATION`/`PUBLIC` denied |
| Read-only Analytics Token validation | PASS | `UpstoxClient.validate_analytics_token()` handles missing, 401/expired, and 429 rate-limited responses |
| Market Feed V3 & Protobuf decoding | PASS | `decode_feed_response()` verified for LTPC, Full, and Full-D30; deduplication & subscription limits enforced |
| Historical & Intraday V3 normalization | PASS | UTC normalization + `Asia/Kolkata` (`+05:30`) provenance; OHLCV quality validation |
| Personal DB & Redis isolation | PASS | Migration `0008_upstox_personal_research` (`personal_market_*` tables); Redis isolated to `ifi:personal:upstox.*` |
| Owner-only API & Paper-trading safety | PASS | `/api/v1/upstox/*` local owner-only; `ENABLE_LIVE_TRADING=false`; virtual capital only |
| Alembic & Docker health | PASS | `alembic upgrade head` -> `0008_upstox_personal_research (head)`; `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy |
| Complete test suite | PASS | `114 passed` in `8.55s` (`..\.venv\Scripts\python.exe -m pytest -v`) |

## 2. Remaining Credential / Live-Connectivity Blockers

- `UPSTOX_ENABLED=false` and `UPSTOX_ANALYTICS_TOKEN` is intentionally left blank in `.env` / `.env.example` — live Upstox REST/WebSocket connectivity will remain inactive until the single-user owner populates their read-only Analytics Token locally in `.env` and verifies their personal entitlement.
