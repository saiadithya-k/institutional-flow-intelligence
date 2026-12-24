# M2.2.7 — Upstox Personal Research Market Data Integration

**Policy Review Date:** 2026-12-12  
**Access Scope:** `PERSONAL` (`PERSONAL_RESTRICTED`) — Single-User Private Research Only

## 1. Official Policy & References

- **API Usage Policy:** https://upstox.com/developer/api-documentation/api-usage-policy/
- **Analytics Token:** https://upstox.com/developer/api-documentation/analytics-token/
- **Market Data Feed V3:** https://upstox.com/developer/api-documentation/v3/get-market-data-feed/
- **Historical Candle Data V3:** https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/

Permitted under private single-account use:
- Fetching historical, intraday, and live market data via read-only Analytics Token (1-year validity, free, no order placement).
- Local raw/normalized storage and long-term private retention.
- Personal backtesting, ML research, market microstructure analysis, and virtual-capital paper trading.

Strictly prohibited:
- Displaying Upstox market data or Upstox-derived outputs to other users (`allowed_team_display=False`, `allowed_derived_team_display=False`).
- Redistribution (`allowed_redistribution=False`), commercial use (`allowed_commercial_use=False`), or sharing Analytics Tokens.

---

## 2. Personal Research Data Plane Isolation

Upstox data is logically isolated from shared IFI pipelines:
1. **Entitlement:** Seeded as `PENDING`, `PERSONAL` scope, `PERSONAL_RESTRICTED` classification in `backend/app/entitlements/registry.py`. Every operation enforces `DataAccessPolicyService` at `DataAccessScope.PERSONAL`. `TEAM`, `ORGANIZATION`, and `PUBLIC` scopes are denied.
2. **PostgreSQL Isolation (Migration `0008_upstox_personal_research`):** Stored exclusively in `personal_market_candles`, `personal_market_quotes`, `personal_depth_snapshots`, and `personal_ingestion_runs` (`backend/app/market_data/personal/models.py`), never merged into shared `market_candles`/`market_quotes`/`market_trades`.
3. **Redis Isolation:** Published exclusively to `ifi:personal:upstox.feed`, `ifi:personal:upstox.candles`, and `ifi:personal:upstox.errors`. Publishing to shared `ifi:stream:*` is rejected.
4. **Owner-Only API:** `/api/v1/upstox/*` endpoints require `UPSTOX_ACCESS_MODE=personal` and local owner access (`127.0.0.1` / `::1` / `localhost`). Remote deployments require single-user authentication and network restrictions before enabling.

---

## 3. Capabilities, Feed Modes & Limits

- **Authentication:** Read-only `GET /v2/user/profile` validation (`UpstoxClient.validate_analytics_token()`), never exposing `UPSTOX_ANALYTICS_TOKEN`.
- **Market Feed V3 (`UpstoxWebSocketManager` + `protobuf_decoder.py`):**
  - Supports `ltpc`, `option_greeks`, `full` (5-level depth), and `full_d30` (30-level depth).
  - Enforces normal-tier limits: max 2 connections, 5,000 LTPC, 2,000 Full, 1,500 combined Full/Greeks, 50 Full-D30.
  - Note: Feed depth snapshots are NOT complete exchange order-book feeds and do NOT reveal institutional identities.
- **Historical & Intraday V3:** Minutes (`1–300`), Hours (`1–5`), Days/Weeks/Months (`1`), normalized to UTC with `Asia/Kolkata` (`+05:30`) provenance preserved.
- **Paper Trading Safety:** Virtual capital only (`ENABLE_PAPER_TRADING=true`, `ENABLE_LIVE_TRADING=false`); zero order-placement APIs.
