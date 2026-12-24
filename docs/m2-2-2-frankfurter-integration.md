# M2.2.2 — Frankfurter v2 Foreign Exchange Reference Data Integration

**Provider Code:** `frankfurter`  
**Contract:** `ReferenceDataProvider` (`backend/app/market_data/providers/reference.py`)  
**Default State:** Disabled (`FRANKFURTER_ENABLED=false`)  
**Authentication:** Public v2 endpoints (`https://api.frankfurter.dev`); no API keys required.

> **Important Data Semantics:** Frankfurter provides **daily middle/reference exchange rates** sourced from central banks and official providers. These are **NOT** executable FX trading quotes, do **NOT** include bid/ask spreads, and are **NOT** intraday FX tick data.

---

## 1. Architecture Overview

Frankfurter is modeled as a `ReferenceDataProvider` rather than an exchange-traded `MarketDataProvider`, keeping FX reference rates cleanly separated from `Exchange` / `Instrument` / `market_trades`:

```text
backend/app/market_data/
├── providers/reference.py             # ReferenceDataProvider ABC
├── providers/frankfurter/
│   ├── constants.py                   # FxSourceMode (BLENDED, ECB, SOURCE_PROVIDER)
│   ├── schemas.py                     # v2 currencies, providers, rates, attribution, coverage
│   ├── validators.py                  # ISO validation, positive Decimal rates, base != quote
│   ├── client.py                      # Async FrankfurterClient (backoff, circuit breaker, 429)
│   └── provider.py                    # FrankfurterProvider(ReferenceDataProvider)
└── fx/
    ├── models.py                      # FxCurrency, FxReferenceRate (hypertable), FxSyncRun
    ├── repository.py                  # Idempotent upserts, revision audit trail, as-of lookups
    ├── ingestion.py                   # Chunked historical sync + Redis FxEventPublisher
    ├── conversion.py                  # FxConversionService (as-of & derived inverse provenance)
    ├── schemas.py                     # API request/response models
    └── api/routes.py                  # /api/v1/fx/* endpoints
```

---

## 2. Database & TimescaleDB Design

Migration `0003_fx_reference_rates` creates:

- **`fx_currencies`:** Currency catalogue (`currency_code` PK, `currency_name`, `symbol`, `iso_numeric`, `currency_type`, `provider_metadata`, `first_seen_at`, `last_seen_at`).
- **`fx_reference_rates` (TimescaleDB hypertable partitioned on `rate_date`):**
  - Composite PK: `(base_currency, quote_currency, rate_date, provider_code, source_mode)`
  - `rate` stored as `NUMERIC(24, 10)` (never float).
  - `rate_date` is the observation calendar `DATE`; `ingestion_timestamp`, `created_at`, `updated_at` are UTC `TIMESTAMPTZ`.
  - **Blended vs. Source-Specific Separation:** `FRANKFURTER_BLENDED`, `FRANKFURTER_ECB`, and `FRANKFURTER_SOURCE_PROVIDER` are stored under distinct `source_mode` keys so blended rates never overwrite source-specific rates.
  - **Revision Audit Trail:** If an existing observation's `rate` is revised by the provider, `provider_metadata["revisions"]` records the previous rate, new rate, and UTC timestamp.
- **`fx_sync_runs`:** Tracks `source_mode`, `source_provider`, date range, `rates_fetched`, `rates_inserted`, `rates_updated`, `rates_rejected`, `status`, and `error_summary`.

---

## 3. Historical Synchronization, Freshness & Conversion

- **No Weekend/Holiday Fabrication:** Missing calendar dates are never auto-filled in the database.
- **Chunked Sync:** `FxIngestionService.sync_historical_rates` chunks `[from_date, to_date]` by `FRANKFURTER_SYNC_BATCH_SIZE` (default `90` days) and commits per chunk so partial failures preserve prior chunks.
- **Provider Attribution:** When `expand_providers=True`, contributing provider keys, dates, rates, and `excluded` flags are persisted in `provider_metadata["contributing_providers"]`.
- **Conversion (`FxConversionService`):**
  - Performs exact-date or as-of (`<= target_date`) lookup, returning `rate_date` and `observation_age_days`.
  - Uses direct pair first; if unavailable and `allow_derived_inverse=True`, computes `1 / reverse_rate` with `is_derived_inverse=True`, `original_pair`, and `original_rate` explicitly labeled.
  - Every result sets `is_executable_quote=False` and `data_type="DAILY_REFERENCE_RATE"`.

---

## 4. API Endpoints (`/api/v1/fx`) & Redis Events

- `GET /api/v1/fx/currencies`, `GET /api/v1/fx/providers`, `GET /api/v1/fx/coverage`
- `GET /api/v1/fx/rates/latest`, `GET /api/v1/fx/rates/history`, `GET /api/v1/fx/rates/{base_currency}/{quote_currency}`
- `GET /api/v1/fx/sync-runs`, `GET /api/v1/fx/sync-runs/{run_id}`
- `POST /api/v1/fx/sync`, `POST /api/v1/fx/convert`
- **Redis Streams Events:** `fx.rate.received`, `fx.rate.validated`, `fx.rate.rejected`, `fx.sync.started`, `fx.sync.completed`, `fx.sync.failed` published via `AgentEvent` with bounded retry.

---

## 5. Enabling & Disabling

- **Disable (default):** `FRANKFURTER_ENABLED=false` in `.env`. Live upstream endpoints return `400 provider_unavailable`.
- **Enable:** Set `FRANKFURTER_ENABLED=true` and restart the backend.

