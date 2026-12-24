# IFI Completion Roadmap (M3.4 Onward)

**Status:** Proposed for Review & Approval (Not Started)  
**Scope:** Institutional Flow Intelligence (IFI) completion only — excludes the separate Fundamental Analysis & Stock Discovery Platform.

---

## 1. Proposed Milestone Sequence

### M3.5 — IFI Operational Multi-Agent Runtime & Worker Activation
- **Objective:** Implement concrete `BaseAgent` classes in `backend/app/agents/` for IFI's core operational pipeline (`SupervisorAgent`, `MarketDataAgent`, `DataQualityAgent`, `ProviderHealthAgent`, `InstitutionalFlowAgent`, `RecoveryDiagnosticsAgent`), register them in `AgentRegistry`, and add a configurable `ENABLE_BACKGROUND_WORKERS` runtime profile so `WindowSchedulerService` workers & scheduled jobs run automatically when enabled.
- **Files:** `backend/app/agents/{supervisor,market_data,data_quality,provider_health,institutional_flow,recovery}.py`, `backend/app/core/config.py`, `backend/app/main.py`, `backend/tests/test_ifi_agents_runtime.py`.
- **Acceptance Criteria:** All 6 operational agents pass lifecycle transitions, emit audit logs, process Redis Streams events via `SupervisedStreamWorker`, and report live status in `/api/v1/monitoring/scheduler`.

### M3.6 — Independent Risk Management & Paper Execution Engine
- **Objective:** Implement virtual-capital-only `PaperExecutionService` and independent `RiskValidationService` enforcing `ENABLE_LIVE_TRADING=false`, position/exposure caps, stale-data rejection, and `PERSONAL`/`TEAM` isolation. Wire `RiskManagementAgent` and `PaperExecutionAgent`.
- **Files:** `backend/app/paper_trading/{enums,schemas,models,risk,service}.py`, `backend/alembic/versions/0024_paper_execution.py`, `backend/app/api/routes/paper_trading.py`, `backend/tests/test_paper_execution.py`.
- **Acceptance Criteria:** Zero live-order paths; all paper orders require passing risk checks; stale/rejected market data cannot trigger paper fills; personal Upstox paper trades remain isolated in personal tables.

### M3.7 — Institutional-Flow Backtesting & Market Regime Context
- **Objective:** Implement deterministic `BacktestingService` (reusing M2.4.4 `HistoricalReplayService` + M3.6 `PaperExecutionService`) and deterministic `MarketRegimeService` (reusing M2.2.3 FRED, M2.2.2 FX, and M2.3.6 breadth), plus `BacktestingAgent` and `MarketRegimeAgent`.
- **Files:** `backend/app/backtesting/{schemas,models,service}.py`, `backend/app/market_data/regime/{schemas,service}.py`, `backend/alembic/versions/0025_backtesting.py`, `backend/tests/test_backtesting_and_regime.py`.
- **Acceptance Criteria:** Reproducible walk-forward backtests with `AS_WAS` version manifests and no look-ahead bias.

### M3.8 — Authentication/RBAC Gate, Live NSE Market-Hours Verification & IFI Final Acceptance
- **Objective:** Add owner/team API authentication & RBAC enforcement so `PERSONAL` vs `TEAM` scopes are cryptographically enforced on `/api/v1/*`, complete live NSE market-hours Upstox tick capture, and run the final IFI end-to-end acceptance audit.
- **Files:** `backend/app/core/auth.py`, `backend/app/api/routes/auth.py`, `backend/tests/test_auth_and_final_ifi.py`, `docs/ifi-final-acceptance-report.md`.
- **Acceptance Criteria:** Unauthenticated requests cannot access `PERSONAL` or mutation endpoints; 100% pytest pass rate; Docker + TimescaleDB + Redis healthy; `ENABLE_LIVE_TRADING=false` enforced; zero paid services required.

---

## 2. Final IFI Completion Criteria
IFI is complete when:
1. Multi-market ingestion, M2.3 institutional-flow intelligence, and M2.4.1–M2.4.6 orchestration/replay/monitoring operate end-to-end with active supervised workers.
2. Risk-validated paper execution and deterministic historical backtesting work without touching live trading (`ENABLE_LIVE_TRADING=false`).
3. Authentication/RBAC protects `PERSONAL_RESTRICTED` vs `TEAM` data across all APIs.
4. Full regression suite passes with zero skipped/weakened tests and zero paid external dependencies.
