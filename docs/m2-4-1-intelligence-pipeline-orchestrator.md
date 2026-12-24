# M2.4.1 — End-to-End Intelligence Pipeline Orchestrator

**Pipeline Definition Version:** `2.4.1`  
**Status:** Implemented & Accepted  

---

## 1. Pipeline Architecture & Dependency Graph

Package: `backend/app/market_data/orchestration/`

Ordered 10-stage DAG (`pipeline_definition.py` + `dependency_resolver.py`):
1. `INGESTION_EVENT`
2. `DATA_QUALITY` (depends on `INGESTION_EVENT`)
3. `TRADE_CLASSIFICATION` (depends on `DATA_QUALITY`, requires trade-level capability)
4. `ORDER_FLOW_ANALYTICS` (depends on `TRADE_CLASSIFICATION`, requires trade-level capability)
5. `INSTITUTIONAL_DETECTION` (depends on `ORDER_FLOW_ANALYTICS`, requires trade-level capability)
6. `FLOW_STRENGTH_SCORING` (depends on `ORDER_FLOW_ANALYTICS`, `INSTITUTIONAL_DETECTION`, requires trade-level capability)
7. `MULTI_TIMEFRAME_CONFIRMATION` (depends on `FLOW_STRENGTH_SCORING`, requires trade-level capability)
8. `SECTOR_MARKET_AGGREGATION` (depends on `FLOW_STRENGTH_SCORING`, `MULTI_TIMEFRAME_CONFIRMATION`, requires trade-level capability)
9. `LEADERBOARD_RANKING` (depends on `FLOW_STRENGTH_SCORING`, `MULTI_TIMEFRAME_CONFIRMATION`, `SECTOR_MARKET_AGGREGATION`, requires trade-level capability)
10. `SIGNAL_GENERATION` (depends on `FLOW_STRENGTH_SCORING`, `MULTI_TIMEFRAME_CONFIRMATION`, `SECTOR_MARKET_AGGREGATION`, `LEADERBOARD_RANKING`, requires trade-level capability)

---

## 2. Execution States, Idempotency, & Failure Isolation

- **Pipeline States:** `PENDING`, `RUNNING`, `COMPLETED`, `COMPLETED_WITH_SKIPS`, `PARTIALLY_FAILED`, `FAILED`, `CANCELLED`.
- **Stage States:** `PENDING`, `READY`, `RUNNING`, `COMPLETED`, `SKIPPED_UNSUPPORTED`, `SKIPPED_NOT_APPLICABLE`, `BLOCKED_DEPENDENCY`, `RETRYABLE_FAILURE`, `PERMANENT_FAILURE`.
- **Idempotency:** Deterministic `compute_pipeline_idempotency_key` and `compute_stage_idempotency_key`; duplicate deliveries return persisted results and completed stages are reused on safe resume.
- **Failure Isolation:** `RetryableStageError` marks `RETRYABLE_FAILURE` (`retry_eligible=True`), blocking downstream dependents (`BLOCKED_DEPENDENCY`) and allowing `resume_run(run_id)`. `PermanentStageError` / `DataAccessDeniedError` / `ValueError` mark `PERMANENT_FAILURE` (`retry_eligible=False`). Future observations (`event_timestamp > evaluation_cutoff`) are rejected immediately.

---

## 3. Persistence, Events, & APIs

- **Alembic Migration:** `0018_pipeline_orchestration` (`market_pipeline_runs`, `market_pipeline_stage_runs`, `personal_pipeline_runs`, `personal_pipeline_stage_runs`).
- **Redis Events:** `market_flow.pipeline_started.v1`, `market_flow.pipeline_stage_started.v1`, `market_flow.pipeline_stage_completed.v1`, `market_flow.pipeline_stage_failed.v1`, `market_flow.pipeline_completed.v1`, `market_flow.pipeline_failed.v1` (and `personal.*` equivalents on `ifi:personal:*`).
- **APIs:**
  - `GET /api/v1/market-flow/orchestration/health`
  - `GET /api/v1/market-flow/orchestration/pipelines`
  - `GET /api/v1/market-flow/orchestration/runs`
  - `GET /api/v1/market-flow/orchestration/runs/{run_id}`
  - `GET /api/v1/market-flow/orchestration/runs/{run_id}/stages`
  - `POST /api/v1/market-flow/orchestration/runs/{run_id}/resume`

---

## 4. Known Limitations

- Persistent Redis Streams consumer groups, DLQ replay workers, and automated retry scheduling belong to M2.4.2.
- `UPSTOX` skips trade-level execution-flow stages (`SKIPPED_UNSUPPORTED`) and remains strictly isolated to `personal_pipeline_*` tables and `ifi:personal:*` streams.
