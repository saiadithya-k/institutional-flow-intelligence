# M2.2.3 — FRED Macroeconomic Data Integration

**Provider Code:** `fred`  
**Contract:** `ReferenceDataProvider` (`backend/app/market_data/providers/reference.py`)  
**Default State:** Disabled (`FRED_ENABLED=false`)  
**Authentication:** `FRED_API_KEY` via backend `.env` only (`SecretStr`; never logged, serialized, or exposed in API/Swagger/Redis/exceptions).

---

## 1. Architecture Overview

```text
backend/app/
├── market_data/providers/fred/
│   ├── constants.py           # FRED_PROVIDER_CODE & CURATED_FRED_SERIES (11 indicators)
│   ├── schemas.py             # Series, Observation, Release, Source, Tag schemas
│   ├── client.py              # Async FredClient (file_type=json, backoff, circuit breaker, secret redaction)
│   └── provider.py            # FredProvider(ReferenceDataProvider)
└── macro/
    ├── models.py              # MacroSeries, MacroObservation, MacroObservationRevision, MacroSyncRun
    ├── validators.py          # Series ID, date, Decimal validation & '.' missing semantics
    ├── repository.py          # Idempotent upserts & revision audit trail
    ├── ingestion.py           # MacroIngestionService & MacroEventPublisher (Redis Streams)
    ├── derived.py             # MacroDerivedMetricsService (spreads, YoY, QoQ, period changes)
    ├── interfaces.py          # MacroContextConsumer interface for M3+ agents
    ├── schemas.py             # API request/response schemas
    └── api/routes.py          # /api/v1/macro/* endpoints
```

---

## 2. API Key Setup & Security

1. Obtain a free API key from `https://fred.stlouisfed.org/docs/api/api_key.html`.
2. Add to your local `.env` (never commit `.env`):
   ```env
   FRED_ENABLED=true
   FRED_API_KEY=<your-fred-api-key>
   ```
3. If `FRED_API_KEY` is absent, the application starts normally, `GET /api/v1/macro/health` reports `configured: false`, and live FRED endpoints return `400 fred_not_configured`.

---

## 3. Curated Initial Series Catalogue

- **Monetary Policy:** `DFF`, `FEDFUNDS`
- **Inflation:** `CPIAUCSL`, `PCEPI`
- **Employment:** `UNRATE`, `PAYEMS`
- **Treasury:** `DGS2`, `DGS10`, `T10Y2Y`
- **GDP:** `GDPC1`
- **Money Supply:** `M2SL`

Configurable via `FRED_INITIAL_SERIES` without code changes.

---

## 4. Database Design & Semantics

Migration `0004_macro_fred` creates 4 relational tables:

- **`macro_series`:** Preserves native `frequency`, `frequency_short`, `units`, `units_short`, `seasonal_adjustment`, `observation_start`, `observation_end`, `provider_last_updated`, and `source_metadata`.
- **`macro_observations`:** Preserves `observation_date`, `realtime_start`, `realtime_end`, `transformation`, `units`, `frequency`, and `ingestion_timestamp`. Missing values (`"."`) are stored as `value=NULL, is_missing=TRUE` — never converted to `0`.
- **`macro_observation_revisions`:** Records `previous_value`, `new_value`, `realtime_start`, `realtime_end`, `vintage_date`, and `detected_at` whenever an observation changes.
- **`macro_sync_runs`:** Tracks batch/single-series sync counts and errors.

---

## 5. Derived Metrics & Agent Integration

- `MacroDerivedMetricsService` computes `yield_curve_spread_10y_2y` (`DGS10 - DGS2`), `fed_funds_rate_change`, `cpi_yoy_pct`, `pce_yoy_pct`, `unemployment_rate_change`, and `gdp_qoq_growth_pct` strictly from validated raw observations with matching dates and `is_calculated=True` provenance (no look-ahead bias, no silent frequency upsampling).
- `MacroContextConsumer` (`backend/app/macro/interfaces.py`) provides the interface for future Market Regime, Price Prediction, Risk Management, and Supervisor agents.

---

## 6. Redis Events & API Endpoints

- **Redis Streams Events:** `macro.series.discovered`, `macro.observation.received`, `macro.observation.updated`, `macro.observation.revised`, `macro.observation.rejected`, `macro.sync.started`, `macro.sync.completed`, `macro.sync.failed`.
- **Endpoints (`/api/v1/macro`):** `/providers`, `/health`, `/series`, `/series/search`, `/series/{series_id}`, `/series/{series_id}/observations`, `/series/{series_id}/latest`, `/series/{series_id}/vintages`, `/releases`, `/derived-metrics`, `/sync-runs`, `POST /sync`, `POST /series/{series_id}/sync`.

