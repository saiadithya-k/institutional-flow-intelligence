# M2.2.1 — Binance Spot Market Data Integration

**Provider Code:** `binance_spot`  
**Exchange Code:** `BINANCE`  
**Market / Asset Class:** `CRYPTO` / `CRYPTO_SPOT`  
**Default State:** Disabled (`BINANCE_ENABLED=false`)  
**Authentication:** Public market-data endpoints only (no API keys, no signed/account endpoints, no live trading).

---

## 1. Architecture Overview

`BinanceSpotProvider` (`backend/app/market_data/providers/binance/provider.py`) implements the M2.1 `MarketDataProvider` interface and registers in `ProviderRegistry`:

```text
backend/app/market_data/
├── timeseries/models.py              # TimescaleDB MarketCandle & MarketTrade hypertable models
├── providers/binance/
│   ├── constants.py                  # Official Binance Spot endpoints, intervals & limits
│   ├── schemas.py                    # Typed REST/WS payload & rate-limit schemas
│   ├── validators.py                 # Strict OHLCV, trade, bookTicker & depth validation
│   ├── client.py                     # Async httpx client with backoff, circuit breaker & 429 handling
│   ├── provider.py                   # BinanceSpotProvider(MarketDataProvider)
│   ├── websocket.py                  # BinanceWebSocketManager (24h reconnect, 1024 stream cap, 5 msg/s)
│   ├── events.py                     # BinanceEventPublisher (Redis Streams AgentEvent publisher)
│   └── ingestion.py                  # BinanceIngestionService (idempotent TimescaleDB sync)
└── api/binance_routes.py             # /api/v1/market-data/* endpoints
```

---

## 2. Official Endpoints & Supported Instruments

- **REST Base URL:** `https://data-api.binance.vision`
  - `GET /api/v3/ping`, `GET /api/v3/time`, `GET /api/v3/exchangeInfo`
  - `GET /api/v3/klines` (intervals: `1m`, `5m`, `15m`, `1h`, `4h`, `1d`; max `1000` per request)
  - `GET /api/v3/trades` (raw trades, max `1000`), `GET /api/v3/aggTrades` (aggregate trades, max `1000`)
  - `GET /api/v3/depth` (REST snapshot, max `5000`), `GET /api/v3/ticker/24hr`, `GET /api/v3/ticker/bookTicker`
- **WebSocket Base URL:** `wss://data-stream.binance.vision`
  - Streams: `<symbol>@trade`, `<symbol>@kline_<interval>`, `<symbol>@bookTicker`, optional `<symbol>@depth@100ms`
  - Operational limits enforced: `1024` streams/connection, `5` outgoing messages/sec, proactive reconnect at `23h` (before Binance `24h` cutoff).
- **Discovery Filtering:** Configurable `allowlist` (default `BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT`), `quote_assets`, or `all_eligible` Spot symbols (`isSpotTradingAllowed=True` or `SPOT` permission; Futures/perpetuals excluded).

---

## 3. Data Schemas & Provenance

- **`market_candles` (TimescaleDB hypertable on `open_time`):**
  - Composite PK: `(instrument_id, timeframe, open_time)`
  - Stores OHLCV, `quote_volume`, `trade_count`, `taker_buy_base_volume`, `taker_buy_quote_volume`, `provider_code`, `exchange_code`, `original_symbol`, `source_type`, `validation_status`, `ingestion_timestamp`, `raw_metadata`.
- **`market_trades` (TimescaleDB hypertable on `exchange_timestamp`):**
  - Composite PK: `(instrument_id, trade_kind, exchange_trade_id, exchange_timestamp)`
  - Keeps `RAW` and `AGGREGATE` trades distinct.
  - **`is_buyer_maker` note:** Indicates exchange trade-side matching (buyer was passive maker), **not** confirmed institutional buyer/seller intent.

---

## 4. Rate-Limit Handling, Error Recovery & Redis Events

- `BinanceRestClient` tracks `X-MBX-USED-WEIGHT-1M` and handles HTTP `429`/`418` + `Retry-After` via bounded `ExponentialBackoffPolicy` and `CircuitBreaker`.
- `BinanceEventPublisher` publishes versioned `AgentEvent` envelopes (`market.trade.received`, `market.data.validated`, `market.data.rejected`, `instrument.discovered`, `market.provider.disconnected`, `market.provider.reconnected`) to Redis Streams (`XADD`) with bounded retry and audit logging on drop—never buffering unboundedly in memory.

---

## 5. Geographic Availability, Connectivity Status & Restriction Policy

1. **Binance REST is verified live:** `https://data-api.binance.vision` is accessible (`HTTP 200` on `/api/v3/ping`, `/api/v3/time`, `/api/v3/exchangeInfo`, and `/api/v3/klines`).
2. **Binance WebSocket returned HTTP 403 in the development environment:** `wss://data-stream.binance.vision` returned `HTTP 403` (`InvalidStatus` / `InvalidProxyStatus`) on `/ws/btcusdt@bookTicker`, `:9443/ws/btcusdt@bookTicker`, and `/stream?streams=btcusdt@bookTicker`.
3. **Simulated WebSocket tests passed:** `BinanceWebSocketManager` is verified via deterministic simulated WebSocket unit tests (`backend/tests/test_binance_websocket.py`) covering lifecycle, stream limits, deduplication, backoff, and graceful shutdown.
4. **Live stream connectivity remains pending:** End-to-end live WebSocket streaming has not been verified from this environment.
5. **No workaround or regional restriction bypass should be attempted:** Do not use unofficial API mirrors, third-party proxies, or VPNs to bypass access restrictions.

### Additional Known Limitations

- **Order-Book Depth:** REST depth snapshot + best bid/ask (`bookTicker`) are implemented; full WebSocket diff-stream sequence synchronization (`u`/`U` gap detection & snapshot rebuild) is deferred as a separate task.

---

## 6. Operations & Disabling Binance

- **Enable in `.env`:** Set `BINANCE_ENABLED=true` and restart `backend`.
- **Disable:** Set `BINANCE_ENABLED=false` (default); all live Binance endpoints return `400 provider_unavailable` and `health` reports `enabled: false`.
- **Run Historical Sync (when enabled):**
  ```powershell
  Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/market-data/providers/binance/discovery -ContentType "application/json" -Body '{"filter_mode":"allowlist"}'
  Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/market-data/providers/binance/historical-sync -ContentType "application/json" -Body '{"symbols":["BTCUSDT"],"timeframes":["1h"],"days":30}'
  ```

