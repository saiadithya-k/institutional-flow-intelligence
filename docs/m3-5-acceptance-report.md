# IFI M3.5 — Acceptance Report

**Milestone:** M3.5 — Operational Institutional Intelligence Agents & Worker Activation  
**Status:** ACCEPTED  
**Regression Baseline:** 184 passed, 0 failed (`pytest -v`, 22.61s)  
**Alembic Head:** `0023_pipeline_monitoring` (unchanged)

## 1. Verification Summary

| Category | Status | Evidence |
|---|---|---|
| Operational Agents (6 roles) | PASS | `ifi-market-data-agent`, `ifi-data-quality-agent`, `ifi-provider-health-agent`, `ifi-institutional-flow-agent`, `ifi-recovery-diagnostics-agent`, `ifi-supervisor-agent` registered, `running`, `healthy`, `failure_count: 0` |
| Reserved Roles Preserved | PASS | All 13 `AgentRole` values preserved in `RESERVED_AGENT_ROLES` (`test_reserved_agent_roles_count_and_completeness` passed) |
| Background Worker Activation | PASS | `GET /api/v1/monitoring/scheduler` in live Docker returned `workers_registered: 1`, `workers_running: 1`, `worker_unavailable_warning: false` |
| Scheduler Jobs & Distributed Lock | PASS | `registered_jobs: 5`, `enabled_jobs: 5`, `failed_schedules: 0`; 5 scheduled agent executions reached `execution_count: 2` with `failure_count: 0` |
| Live Synthetic Event Processing | PASS | Synthetic `FRANKFURTER` event published to `ifi:stream:market.raw` was consumed by `SupervisedStreamWorker`, executed through `ifi_intelligence_pipeline` (`status: COMPLETED`, `INGESTION_EVENT` & `DATA_QUALITY` `COMPLETED`, downstream trade stages `SKIPPED_UNSUPPORTED`), and surfaced via `GET /api/v1/monitoring/pipelines` (`total: 1`) |
| Entitlement Isolation | PASS | Unverified `BINANCE` synthetic publish on shared stream failed closed (`DataAccessDeniedError: Provider 'BINANCE' entitlement is UNVERIFIED.`) |
| Clean Restart (No Duplicates) | PASS | After `docker compose restart backend`, `/api/v1/monitoring/agents` showed `total: 6` and `/api/v1/monitoring/scheduler` showed `registered_jobs: 5`, `workers_registered: 1`, `workers_running: 1`, `failed_schedules: 0` |
| Full Regression Suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v` -> `184 passed` (0 failed) |

## 2. Defects Found & Fixed During Live Verification
1. **`app.state.flow_scoring_service` AttributeError in `backend/app/main.py`:** Fixed lifespan wiring to pass `app.state.flow_strength_service`.
2. **`SupervisedStreamWorker.start()` initial state race (`backend/app/market_data/scheduler/worker.py`):** Added `await asyncio.sleep(0)` after `asyncio.create_task(self._run_loop(), ...)` so `WorkerState.RUNNING` is entered before `start()` returns.
3. **`ProviderRegistry.list_all()` AttributeError in `backend/app/agents/operational.py`:** Updated `MarketDataAgent` and `ProviderHealthAgent` to call `ProviderRegistry.list_capabilities()`.
4. **`StageExecutionTelemetry.duration_ms` ValidationError in `backend/app/monitoring/service.py`:** Coalesced `None` durations on skipped pipeline stages (`float(getattr(s, "duration_ms", 0.0) or 0.0)`).
5. **`RESERVED_AGENT_ROLES` import regression in `backend/app/agents/__init__.py`:** Restored `RESERVED_AGENT_ROLES` mapping all 13 `AgentRole`s.

## 3. Commands Executed
- `cd backend; ..\.venv\Scripts\python.exe -m pytest tests/test_ifi_agents_runtime.py -v` -> `2 passed`
- `docker compose restart backend` + `Invoke-RestMethod http://localhost:8000/api/v1/monitoring/{agents,scheduler,health,pipelines}` -> HTTP 200 across all endpoints
- `cd backend; ..\.venv\Scripts\python.exe -m pytest -v` -> `184 passed, 731 warnings in 22.61s`
