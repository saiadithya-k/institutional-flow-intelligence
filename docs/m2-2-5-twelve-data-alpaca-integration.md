# M2.2.5 — Twelve Data & Alpaca Market Data Provider Integration

**Providers:** `twelve_data` (`TwelveDataProvider`) and `alpaca` (`AlpacaProvider`)  
**Default State:** Both disabled (`TWELVE_DATA_ENABLED=false`, `ALPACA_ENABLED=false`)  
**Scope:** Market-data ingestion and paper-trading research only. **No brokerage order placement, no live trading, no paid subscriptions.**

---

## 1. Provider Architecture & Independence

`TwelveDataProvider` and `AlpacaProvider` both implement `MarketDataProvider` and register independently in `ProviderRegistry`:

- `backend/app/market_data/providers/twelve_data/` — `constants.py`, `schemas.py`, `validators.py`, `client.py`, `provider.py`, `websocket.py`, `ingestion.py`
- `backend/app/market_data/providers/alpaca/` — `constants.py`, `schemas.py`, `validators.py`, `client.py`, `provider.py`, `websocket.py`, `ingestion.py`
- `backend/app/market_data/api/provider_routes.py` — `/api/v1/market-data/providers/twelve-data/*` and `/alpaca/*`

Failure or disabling of one provider never impacts the other or overall IFI system health.

---

## 2. Entitlements & Free-Tier Restrictions

### Twelve Data (`twelve_data`)
- **Daily Credit Cap:** `TWELVE_DATA_MAX_DAILY_API_CREDITS=800` (Basic plan).
- **Per-Minute Credit Cap:** `TWELVE_DATA_MAX_API_CREDITS_PER_MINUTE=8`.
- **Plan-Restricted Endpoints:** `TwelveDataClient` tracks endpoint credit costs, queries `/api_usage`, and raises `TwelveDataEntitlementError` on plan-restricted responses without bypassing limits.
- **WebSocket:** Enforces `TWELVE_DATA_MAX_SYMBOLS_PER_BATCH`; if the account plan does not permit WebSocket streaming, REST remains functional and WebSocket reports `entitlement_available: false`.

### Alpaca (`alpaca`) — IEX vs. SIP
- **Permitted Feed:** `ALPACA_FEED=iex` **only** (`Basic` plan). **IEX is exchange-specific (Investors Exchange), NOT consolidated US SIP market data.**
- **SIP Blocked:** `Settings`, `assert_iex_feed()`, and `AlpacaWebSocketManager` explicitly reject `sip` so paid feeds cannot be silently substituted.
- **Historical Limits:** `200` requests/minute (`ALPACA_MAX_HISTORICAL_REQUESTS_PER_MINUTE=200`); Basic plan restricts the latest `15` minutes of historical data (`ALPACA_BASIC_DELAY_MINUTES=15`).
- **WebSocket Limits:** `wss://stream.data.alpaca.markets/v2/iex` capped at `30` trade/quote symbols (`ALPACA_MAX_WS_SYMBOLS=30`).

---

## 3. Source-Aware Normalization & TimescaleDB Schema

Migration `0006_multi_provider_quotes` extends canonical time-series storage:

- **`market_candles`:** Composite PK updated to `(instrument_id, timeframe, open_time, provider_code, feed)` plus `entitlement_tier` so candles from `binance_spot`, `twelve_data`, and `alpaca` (`feed="iex"`) coexist without overwriting each other.
- **`market_quotes` (TimescaleDB hypertable on `source_timestamp`):** Composite PK `(instrument_id, provider_code, feed, source_timestamp)` storing `bid_price`, `ask_price`, `bid_size`, `ask_size`, `entitlement_tier`, and provenance.

---

## 4. API Endpoints & Redis Events

- **Twelve Data (`/api/v1/market-data/providers/twelve-data/`):** `GET /health`, `GET /usage`, `GET /symbols`, `GET /ingestion`, `POST /sync`.
- **Alpaca (`/api/v1/market-data/providers/alpaca/`):** `GET /health`, `GET /usage`, `GET /subscriptions`, `GET /ingestion`, `POST /sync`.
- **Redis Streams Events:** `market_data.twelve_data.received`, `market_data.twelve_data.failed`, `market_data.alpaca.received`, `market_data.alpaca.failed`, `market_data.provider.entitlement_changed`, `market_data.provider.rate_limited`.

---

## 5. Security & Credentials

- `TWELVE_DATA_API_KEY`, `ALPACA_API_KEY`, and `ALPACA_API_SECRET` use `SecretStr | None = None` in `Settings` and are empty in `.env.example`.
- Keys are redacted from error messages, logs, API responses, Swagger, and Redis events.
