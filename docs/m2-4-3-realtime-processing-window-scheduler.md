# M2.4.3 — Real-Time Processing & Window Scheduler

## 1. Overview
Milestone **M2.4.3** wraps the M2.4.1 Intelligence Pipeline Orchestrator and M2.4.2 Persistent Redis Streams Event Backbone with a continuous, event-time-driven processing and window-scheduling layer. It provides supervised background stream consumers, multi-market timeframe windowing (`1m`, `5m`, `15m`, `1h`, `4h`, `1d`), event-time watermarks, late/out-of-order handling, deterministic window finalization and rebuilds, backpressure control, PostgreSQL persistence, and full `PERSONAL` vs `TEAM` scope isolation.

---

## 2. Package Architecture (`backend/app/market_data/scheduler/`)

| Module | Primary Symbols | Responsibility |
| :--- | :--- | :--- |
| `enums.py` | `WindowState`, `WorkerState`, `LateEventClassification`, `SchedulerJobStatus` | Lifecycle state enums for windows, workers, lateness classification, and scheduler jobs. |
| `schemas.py` | `SchedulerConfig`, `ProcessingWindowRecord`, `WindowCheckpoint`, `WindowRebuildRecord`, `WorkerStatusRecord`, `SchedulerJobRecord`, `SchedulerMetrics`, `EventAssignmentResult` | Pydantic v2 contracts and runtime metrics/config (`pending_claim_idle_ms >= 100`, `allowed_lateness_seconds`, `rebuild_grace_seconds`, `max_in_flight`). |
| `calendars.py` | `MarketCalendarResolver` | Multi-market window boundary computation and tradability checks across `INDIA` (`Asia/Kolkata`, `IndianMarketSessionValidator`), `UNITED_STATES`, and `CRYPTO` (24/7 continuous). |
| `watermark.py` | `WatermarkTracker` | Tracks event-time watermarks per `(market, exchange, timeframe)` and classifies incoming events against `allowed_lateness_seconds` and `rebuild_grace_seconds`. |
| `window_manager.py` | `WindowLifecycleManager`, `compute_deterministic_window_id` | Opens, updates, finalizes, and rebuilds deterministic windows; enforces duplicate-finalization prevention; rejects missing or future event timestamps. |
| `backpressure.py` | `BackpressureController` | Tracks `current_lag`, `in_flight`, `is_saturated`, `is_degraded`, and `degraded_events` against `max_in_flight`. |
| `worker.py` | `SupervisedStreamWorker` | Asynchronous Redis Streams consumer loop using M2.4.2 persistent consumer groups, explicit ACK, pending-entry claiming, heartbeat updates, and graceful shutdown. |
| `models.py` | `MarketProcessingWindow`, `MarketWindowCheckpoint`, `MarketWindowRebuildHistory`, `MarketSchedulerJob`, `PersonalProcessingWindow`, `PersonalWindowCheckpoint` | SQLAlchemy 2.x async ORM models separating shared (`market_*`) and personal (`personal_*`) scheduler persistence. |
| `service.py` | `WindowSchedulerService` | Coordinates worker lifecycle (`start_workers`, `stop_workers`), window processing, orchestrator dispatch, database persistence, and health/lag summaries. |

---

## 3. Database Schema & Migration
Alembic migration `0020_window_scheduler` (revises `0019_event_backbone`) creates six tables:
- Shared tables: `market_processing_windows`, `market_window_checkpoints`, `market_window_rebuild_history`, `market_scheduler_jobs`
- Personal-isolated tables: `personal_processing_windows`, `personal_window_checkpoints`

Both upgrade (`0019_event_backbone -> 0020_window_scheduler`) and downgrade (`0020_window_scheduler -> 0019_event_backbone`) were verified in `ifi_backend`.

---

## 4. API Endpoints (`backend/app/market_data/api/scheduler_routes.py`)
Mounted under `/api/v1/market-flow/scheduler`:
- `GET /api/v1/market-flow/scheduler/health` — Scheduler & worker health summary and aggregate metrics.
- `GET /api/v1/market-flow/scheduler/workers?scope=TEAM|PERSONAL` — List supervised stream workers (filters `is_personal` workers unless `scope=PERSONAL`).
- `GET /api/v1/market-flow/scheduler/windows?market=&timeframe=&state=&scope=&page=&page_size=` — Paginated processing window listing with scope isolation.
- `GET /api/v1/market-flow/scheduler/windows/{window_id}?scope=` — Single window details (returns `404 WINDOW_NOT_FOUND` if `PERSONAL_RESTRICTED` is queried without `scope=PERSONAL`).
- `GET /api/v1/market-flow/scheduler/lag` — Current consumer-group lag, `in_flight`, `max_in_flight`, saturation, and degradation status.
- `GET /api/v1/market-flow/scheduler/checkpoints?scope=` — Watermark checkpoints with scope filtering.
- `GET /api/v1/market-flow/scheduler/rebuilds?scope=` — Window rebuild history with scope filtering.

---

## 5. Safety, Entitlement & Isolation Guarantees
- **Scope Isolation:** `PERSONAL_RESTRICTED` windows, checkpoints, rebuilds, and personal workers are stored in isolated `personal_*` tables and excluded from `TEAM` / default API queries.
- **Event-Time Integrity:** Events missing `event_timestamp` or carrying future timestamps beyond tolerance are explicitly rejected; processing time is never substituted for missing event time.
- **Live Trading Disabled:** `ENABLE_LIVE_TRADING=false` remains strictly enforced across configuration and tests.
