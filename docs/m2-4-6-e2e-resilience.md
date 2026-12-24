# M2.4.6 — End-to-End Integration & Resilience Validation

## 1. Integration Test Architecture (`backend/tests/test_e2e_resilience.py`)
M2.4.6 validates end-to-end interoperability across:
- **Event & Processing Backbone:** `EventBackboneService` (Redis Streams) → `SupervisedStreamWorker` → `WindowSchedulerService` → `IntelligencePipelineService` → `PipelineMonitoringService`.
- **Historical Replay & Recovery:** `HistoricalReplayService` crash injection & checkpoint resume.
- **Fundamental & Evidence Subsystem:** `FundamentalDataService`, `FundamentalCalculationEngine`, `EvidenceIntelligenceService`, and `LocalAIGatewayService` (`OllamaLocalProvider`).
- **Institutional-Flow Regression:** All M2.3.1–M2.3.8 suites preserved unchanged.

---

## 2. Failure Injection Matrix

| Scenario | Expected & Observed Behaviour | Recovery & Data Safety |
| :--- | :--- | :--- |
| 1. Redis temporarily unavailable | `get_redis_health` returns `status="unhealthy"`, `connected=False` without crashing. | Auto-recovers when Redis returns. |
| 2. PostgreSQL temporarily unavailable | `get_database_health` returns `status="unhealthy"`, `connected=False` without crashing. | Auto-recovers when PostgreSQL returns. |
| 3. Pipeline stage exception (`DATA_QUALITY`) | Run transitions to `PARTIALLY_FAILED`; downstream dependent stages marked `BLOCKED_DEPENDENCY` and never executed. | Preserves execution record & stage telemetry. |
| 4. Duplicate event delivery | `EventBackboneService` + `PipelineIdempotencyStore` skip duplicate execution (`pipelines_total == 1`). | Zero duplicate business effects. |
| 5. Replay crash (`crash_after_events=2`) | Job transitions to `FAILED` at `processed_count=2` with committed batch-1 checkpoint. | `execute_job()` resumes cleanly to `COMPLETED` (`processed_count=4`). |
| 6. Provider timeout (`ReadTimeout`) | `NseBsePublicProvider` records `available=False` with timeout limitation. | No hang or unhandled exception. |
| 7. Local LLM runtime unavailable | `OllamaLocalProvider.health_check()` returns `available=False`, `is_local_only=True`. | No external/paid API fallback. |
| 8. Monitoring DB write failure | `PipelineMonitoringService.record_diagnostic()` rolls back session and retains in-memory record without crashing backend. | Trading/intelligence paths unaffected. |

---

## 3. Performance & Operational Observations (Local Test Environment)
- **Live PostgreSQL (TimescaleDB 2.32.2) Health Latency:** `1.9 ms`
- **Live Redis 7 Health Latency:** `0.4 ms`
- **End-to-End Worker Event → Pipeline → Monitoring Latency:** `< 5000 ms` (verified under 50ms poll interval in `test_e2e_event_backbone_scheduler_worker_orchestrator_monitoring`)
- **Full 182-Test Regression Suite Duration:** `23.69 s`
- **Known Limitations:** Local test measurements reflect single-node Docker Desktop resources and should not be extrapolated as production-scale throughput; default FastAPI startup has `workers_registered: 0` until ingestion workers are explicitly started.
