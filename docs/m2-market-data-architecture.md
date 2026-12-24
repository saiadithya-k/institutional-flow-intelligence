# M2.1: Provider-Independent Market Data Architecture & Instrument Master

> **Important:** No actual external market data providers (NSE, Alpaca, Polygon, Binance, etc.) are connected in M2.1. This document describes the provider-independent architecture, instrument master database design, discovery lifecycle, and API contracts.

---

## 1. Overall Market-Data Architecture

IFI separates **market/exchange identity**, **canonical internal instruments**, and **external data providers** into independent layers:

```text
backend/app/market_data/
├── domain/          # Market, AssetClass, InstrumentStatus, exchange-aware identifiers
├── exchanges/       # ExchangeMetadata & ExchangeRegistry (NSE, NYSE, NASDAQ, BINANCE, COINBASE, KRAKEN)
├── providers/       # Abstract MarketDataProvider contract, typed schemas, ProviderRegistry
├── instruments/     # SQLAlchemy models, repository, idempotent discovery service, query service
├── api/             # Versioned /api/v1/instruments FastAPI routes
└── interfaces.py    # BaseAgent-compatible hooks for MarketData, DataQuality, ProviderHealth agents
```

---

## 2. Core Domain Distinctions

1. **An exchange is not a data provider:** `NSE`, `NYSE`, `NASDAQ`, and `BINANCE` are trading venues (`ExchangeRegistry`), whereas a provider (`ProviderRegistry`) is a feed/adapter supplying data for one or more exchanges.
2. **An instrument is not a provider subscription:** An `Instrument` exists independently of whichever provider supplies quotes or candles for it.
3. **A company is not a single tradable instrument:** Dual-listed or multi-class equities have distinct exchange-scoped `Instrument` rows.
4. **Symbols are not globally unique:** `RELIANCE` on `NSE` and a hypothetical `RELIANCE` on `NASDAQ` are distinct instruments scoped by `(exchange_id, symbol, asset_class)`.
5. **Crypto pairs vary by venue:** `BTC/USDT` on `BINANCE` vs `KRAKEN` are separate `Instrument` rows with exchange-specific identifiers, linked by `base_asset="BTC"` and `quote_asset="USDT"`.

---

## 3. Instrument Master Schema & Uniqueness Decisions

Defined in `backend/app/market_data/instruments/models.py` and `backend/alembic/versions/0001_instrument_master.py` as standard relational reference tables (not TimescaleDB hypertables):

- **`exchanges`:** `id`, `exchange_code` (unique), `exchange_name`, `market`, `country`, `timezone`, `currency`, `is_active`, `created_at`, `updated_at`.
- **`instruments`:** `id`, `exchange_id` (FK → `exchanges.id`), `market`, `asset_class`, `symbol`, `trading_symbol`, `name`, `isin` (nullable), `exchange_instrument_id` (nullable), `base_asset`, `quote_asset`, `currency`, `lot_size`, `tick_size`, `contract_multiplier`, `expiry_date`, `status`, `metadata` (JSON), `first_seen_at`, `last_seen_at`, `created_at`, `updated_at`.
  - `uq_instruments_exchange_symbol_asset_class`: Unique `(exchange_id, symbol, asset_class)`.
  - `uq_instruments_exchange_ext_id`: Partial unique index on `(exchange_id, exchange_instrument_id) WHERE exchange_instrument_id IS NOT NULL` — safely allows multiple `NULL` rows while preventing duplicate non-null exchange IDs.
  - `uq_instruments_exchange_isin_asset`: Partial unique index on `(exchange_id, isin, asset_class) WHERE isin IS NOT NULL`.
- **`provider_instrument_mappings`:** `id`, `instrument_id` (FK → `instruments.id`), `provider_code`, `provider_instrument_id`, `provider_symbol`, `provider_metadata` (JSON), `is_active`, `created_at`, `updated_at`.
  - `uq_provider_mapping_active_ext`: Partial unique index on `(provider_code, provider_instrument_id) WHERE is_active IS TRUE`.
  - `uq_provider_mapping_active_inst`: Partial unique index on `(instrument_id, provider_code) WHERE is_active IS TRUE`.
- **`instrument_discovery_runs`:** Tracks `provider_code`, `exchange_code`, `market`, `started_at`, `completed_at`, `status`, `instruments_discovered`, `instruments_created`, `instruments_updated`, `instruments_rejected`, `error_summary`, `metadata`.

---

## 4. Provider Contract & Registry

- **`MarketDataProvider` (`providers/base.py`):** Abstract base class defining `provider_code`, `capabilities()`, `health_check()`, `discover_instruments(request)`, and `get_instrument_metadata(request)`.
- **`ProviderRegistry` (`providers/registry.py`):** Registers adapters by unique lowercase `provider_code`, rejects duplicates, validates exchange compatibility, and raises `ProviderNotFoundError` (404) or `ProviderUnavailableError` (400) when unregistered/disabled.

---

## 5. Discovery & Synchronization Lifecycle

Implemented in `InstrumentDiscoveryService` (`instruments/discovery.py`):

1. Validates provider registration, enabled status (`DISABLED_PROVIDERS`), exchange support, and `ExchangeRegistry` metadata.
2. Creates an `InstrumentDiscoveryRun` audit row.
3. Paginates `provider.discover_instruments()` up to `DISCOVERY_MAX_BATCH_SIZE`.
4. Deduplicates `(provider_instrument_id, exchange_code)` within the same batch.
5. Validates each record with `ExchangeAwareIdentifier` inside a per-record savepoint (`session.begin_nested()`) so malformed records are rejected without corrupting valid records.
6. Matches existing instruments safely (active provider mapping → `exchange_instrument_id` → `isin` → `(exchange_id, symbol, asset_class)`).
7. **Preservation guarantees:** Never overwrites reliable non-null identifiers with `None`; never marks absent instruments `DELISTED`; preserves original `provider_symbol` and `provider_timestamp`.
8. Records `AuditRecord` via `StructuredAuditLogger`.

---

## 6. API Endpoints (`/api/v1/instruments`)

- `GET /api/v1/instruments` — Paginated list with filters (`market`, `exchange`, `asset_class`, `status`, `currency`, `search`).
- `GET /api/v1/instruments/{instrument_id}` — Instrument detail with exchange metadata.
- `GET /api/v1/instruments/exchanges` — Supported exchange metadata.
- `GET /api/v1/instruments/markets` — Supported markets and asset classes.
- `GET /api/v1/instruments/providers` — Registered providers and capabilities (no secrets).
- `GET /api/v1/instruments/discovery-runs` — Paginated discovery run history.
- `GET /api/v1/instruments/discovery-runs/{run_id}` — Discovery run statistics.
- `POST /api/v1/instruments/discovery-runs` — Trigger discovery via a registered provider.

---

## 7. Future Integration Plan & Current Limitations

- **M2.2+:** Implement concrete market data adapters (NSE, US equities, Crypto exchanges), Redis Streams event publishing for `instrument.discovered` / `instrument.updated` / `instrument.discovery.completed` / `instrument.discovery.failed`, and TimescaleDB OHLCV/tick hypertables.
- **Current Limitations:** No live external providers are registered at startup; `POST /api/v1/instruments/discovery-runs` returns `404 provider_not_found` until a provider adapter is registered in M2.2+.

