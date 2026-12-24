# M2.2.8 — Indian Market Data Validation & Quality Engine

**Status:** Implemented (Backend + Tests + Migration `0009_market_data_quality`)

## 1. Architecture Overview

`backend/app/market_data/quality/` provides a provider-independent validation, scoring, and feed-health layer integrated into the Upstox Personal Research Data Plane (`backend/app/market_data/providers/upstox/ingestion.py`):

1. Receive provider message & decode Protobuf (`protobuf_decoder.py`)
2. Normalize into `NormalizedQuoteObservation` / `NormalizedCandleObservation`
3. Enforce `DataAccessPolicyService` (`PERSONAL` scope, `PERSONAL_RESTRICTED` classification)
4. Run `MarketDataQualityEngine.validate_quote()` / `validate_candle()`
5. Classify outcome (`ACCEPTED`, `ACCEPTED_WITH_WARNINGS`, `REJECTED`, `STALE`, `DUPLICATE`, `OUT_OF_ORDER`, `INSUFFICIENT_DATA`)
6. Persist accepted/warned observations to `personal_market_*` + `personal_market_data_quality`; record compact diagnostics to `personal_market_data_rejections`
7. Publish permitted personal Redis events (`ifi:personal:upstox.*`)
8. Update bounded observability metrics (`QualityOverviewMetrics`)

---

## 2. Quality Scoring Formula

Each observation receives a reproducible 0–100 weighted score across 10 dimensions (`backend/app/market_data/quality/scoring.py`):

| Dimension | Weight |
| :--- | :---: |
| `price_validity` | 0.16 |
| `timestamp_validity` | 0.14 |
| `quantity_validity` | 0.12 |
| `freshness` | 0.12 |
| `sequence_integrity` | 0.10 |
| `duplicate_rate` | 0.08 |
| `depth_consistency` | 0.08 |
| `candle_integrity` | 0.08 |
| `instrument_mapping` | 0.06 |
| `session_consistency` | 0.06 |

- **Bands:** `95–100 EXCELLENT`, `85–94 GOOD`, `70–84 ACCEPTABLE`, `50–69 DEGRADED`, `0–49 INVALID`.
- **Hard-Failure Override:** Any hard validation failure (`REJECTED`, `DUPLICATE`, `STALE`, `OUT_OF_ORDER`) caps the score at `<= 49.0` (`INVALID`) so a high score on other dimensions never masks a critical failure.

---

## 3. Session Awareness, Duplicates & Staleness

- **Indian Market Sessions (`session_validator.py`):** Evaluates `NSE_EQ`, `NSE_INDEX`, `NSE_FO`, `BSE_EQ`, `BSE_INDEX` in `Asia/Kolkata` (`IST`), supporting pre-open (`09:00–09:08`), normal (`09:15–15:30`), closing (`15:30–16:00`), holidays, special sessions (e.g. Muhurat), and returning `UNKNOWN` when calendar coverage is unverified.
- **Duplicate & Sequence Tracking (`duplicate_detector.py`, `sequence_tracker.py`):** Bounded `OrderedDict` caches keyed by `(provider, instrument, timestamp, event_type, sequence_id, payload_fingerprint)` — distinguishing legitimate same-timestamp updates from exact duplicates.
- **Staleness Monitor (`staleness_monitor.py`):** Distinguishes `MARKET_CLOSED`, `FEED_DISCONNECTED`, `LOW_ACTIVITY_INSTRUMENT`, `MISSING_HEARTBEAT`, and `STALE_FEED` without fabricating ticks.

---

## 4. Owner-Only Quality APIs

- `GET /api/v1/market-data/quality/overview`
- `GET /api/v1/market-data/quality/providers`
- `GET /api/v1/market-data/quality/instruments`
- `GET /api/v1/market-data/quality/instruments/{instrument_key}`
- `GET /api/v1/market-data/quality/rejections`
- `GET /api/v1/market-data/quality/staleness`
- `GET /api/v1/market-data/quality/sessions`

---

## 5. Pending External Verification (M2.2.7 Active-Market Capture)

M2.2.7 live `initial_feed` / `live_feed` tick & depth capture remains **pending active NSE market hours (`09:15–15:30 IST`, Mon–Fri)** because prior live captures occurred while NSE/BSE were closed (`CLOSING_END` / `NORMAL_CLOSE`). Do not claim live tick delivery or live quote/depth persistence has passed until captured during an active trading session.
