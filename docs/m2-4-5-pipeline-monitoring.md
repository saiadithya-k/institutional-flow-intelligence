# M2.4.5 — Pipeline Monitoring & Diagnostics

## 1. Overview
Milestone **M2.4.5** provides centralized observability, structured diagnostics, and deduplicated internal alerting across M2.4.1–M2.4.4 (`IntelligencePipelineOrchestrator`, `EventBackboneService`, `WindowSchedulerService`, `HistoricalReplayService`) and `ProviderRegistry`, without introducing paid monitoring services or altering institutional-flow scores.

---

## 2. Monitoring Architecture (`backend/app/monitoring/`)
- `enums.py`: `PipelineMonitorStatus`, `DiagnosticFailureCategory`, `AlertSeverity`, `AlertConditionType`.
- `schemas.py`: `PipelineExecutionTelemetry`, `StageExecutionTelemetry`, `ConsumerHealthSnapshot`, `EventBackboneMonitorSnapshot`, `SchedulerMonitorSnapshot`, `ReplayMonitorSnapshot`, `ProviderHealthSnapshot`, `DiagnosticRecord`, `DiagnosticAlertRecord`, `MonitoringHealthSummary`, `MonitoringMetricsSnapshot`.
- `models.py` & Migration `0023_pipeline_monitoring.py`:
  - `pipeline_diagnostic_records` (`PipelineDiagnosticRecord`)
  - `pipeline_diagnostic_alerts` (`PipelineDiagnosticAlert` with unique `dedup_key`)
- `service.py`: `PipelineMonitoringService` + `sanitize_error_text` (redacts `api_key`, `secret`, `token`, `password`, `authorization`, `bearer`).

---

## 3. Service Health vs Processing Health
`GET /api/v1/monitoring/health` explicitly distinguishes:
- **`service_status`**: `"healthy"` when PostgreSQL and Redis are reachable.
- **`processing_status`**: `"degraded"` if scheduled jobs exist without running workers (`scheduler_jobs_registered_without_running_workers`), consumers are inactive, DLQ is non-empty, replays failed, or active alerts exist.

---

## 4. API Endpoints (`backend/app/api/routes/monitoring.py`, prefix `/api/v1/monitoring`)
- `GET /api/v1/monitoring/health`
- `GET /api/v1/monitoring/pipelines`
- `GET /api/v1/monitoring/pipelines/{execution_id}`
- `GET /api/v1/monitoring/events`
- `GET /api/v1/monitoring/consumers`
- `GET /api/v1/monitoring/scheduler`
- `GET /api/v1/monitoring/replay`
- `GET /api/v1/monitoring/providers`
- `GET /api/v1/monitoring/diagnostics` (filters: `component`, `status`, `error_category`, `instrument_id`, `execution_id`, `start_time`, `end_time`)
- `GET /api/v1/monitoring/metrics`

`PERSONAL_RESTRICTED` pipeline runs, `ifi:personal:*` consumers, and `UPSTOX` provider telemetry are strictly excluded from unauthenticated monitoring routes.

---

## 5. Known Limitations
- Consumer heartbeats and scheduler job status snapshots reflect registered runtime activity in `PipelineMonitoringService`; when no background worker loop is started, `workers_running` is `0`.
