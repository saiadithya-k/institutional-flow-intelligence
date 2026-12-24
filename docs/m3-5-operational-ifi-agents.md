# IFI M3.5 — Operational Institutional Intelligence Agents & Worker Activation

## 1. Overview
Milestone 3.5 implements six concrete operational agents on top of the M1 `BaseAgent` / `AgentRegistry` / `AgentLifecycleManager` framework and activates the M2.4.2–M2.4.5 background worker and scheduler runtime inside the FastAPI application lifespan.

All operational agents preserve IFI's strict boundaries:
- `ENABLE_LIVE_TRADING=false` remains enforced.
- Entitlement and personal/shared data isolation (`DataAccessPolicyService` + `ifi:personal:*` vs shared `ifi:stream:*`) remain enforced.
- No Screener.in scraping, fundamental stock-recommendation agents, Fundamental Jury, Master Jury, beginner recommendations, or capital-based allocation are included.
- Accepted M2.3 institutional-flow scoring formulas are unchanged.

## 2. Implemented Operational Agents (`backend/app/agents/operational.py`)
1. **`MarketDataAgent`** (`ifi-market-data-agent`, role `market_data`): Tracks registered market-data providers via `ProviderRegistry.list_capabilities()` and market ingestion readiness.
2. **`DataQualityAgent`** (`ifi-data-quality-agent`, role `data_quality`): Validates incoming market-data staleness (`staleness_seconds > 300.0` emits `market.data.quality_warning`) and quality state.
3. **`ProviderHealthAgent`** (`ifi-provider-health-agent`, role `provider_health`): Checks registered provider capabilities without bypassing entitlement boundaries.
4. **`InstitutionalFlowAgent`** (`ifi-institutional-flow-agent`, role `institutional_flow`): Coordinates M2.3 institutional flow scoring, multi-timeframe confirmation, sector/market aggregation, and leaderboard views.
5. **`RecoveryDiagnosticsAgent`** (`ifi-recovery-diagnostics-agent`, role `recovery_diagnostics`): Inspects pipeline monitoring and dead-letter/error diagnostics for safe recovery recommendations.
6. **`SupervisorAgent`** (`ifi-supervisor-agent`, role `supervisor`): Coordinates active operational agents and monitors overall runtime health.

The remaining 7 `AgentRole` entries (`market_regime`, `price_prediction`, `reinforcement_learning`, `risk_management`, `paper_execution`, `backtesting`, `model_monitoring`) remain reserved in `RESERVED_AGENT_ROLES` (`backend/app/agents/__init__.py`).

## 3. Runtime Bootstrap & Worker/Scheduler Activation (`backend/app/agents/bootstrap.py`)
`AgentAndWorkerRuntimeBootstrap` is initialized and started/stopped in `backend/app/main.py` lifespan:
- Registers the 6 operational agents into `AgentRegistry` and initializes/starts them via `AgentLifecycleManager`.
- Registers and starts the `SupervisedStreamWorker` on `ifi:stream:market.raw` (when `ENABLE_BACKGROUND_WORKERS=true`).
- Registers 5 scheduler jobs in `PipelineMonitoringService` / `WindowSchedulerService` (when `ENABLE_SCHEDULER_JOBS=true`):
  - `ifi_market_data_quality_check`
  - `ifi_provider_health_check`
  - `ifi_institutional_flow_analysis`
  - `ifi_cross_timeframe_aggregation`
  - `ifi_agent_health_and_diagnostics`
- Uses Redis distributed locking (`ifi:scheduler:lock:m35_cycle`) so multi-worker or repeated cycles do not duplicate scheduled execution.

## 4. Configuration & Monitoring
- `backend/app/core/config.py`: `ENABLE_BACKGROUND_WORKERS`, `ENABLE_SCHEDULER_JOBS`, `WORKER_CONSUMER_GROUP`, `WORKER_CONCURRENCY`, `WORKER_SHUTDOWN_TIMEOUT_SECONDS`, `SCHEDULER_TICK_INTERVAL_SECONDS`.
- `docker-compose.yml`: `ENABLE_BACKGROUND_WORKERS: ${ENABLE_BACKGROUND_WORKERS:-true}` on `backend`.
- `backend/app/api/routes/monitoring.py`: `GET /api/v1/monitoring/agents` exposes per-agent state, health, execution count, failure count, retry count, last execution ID, duration, and last error.
