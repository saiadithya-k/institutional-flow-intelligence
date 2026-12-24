# Institutional Activity Surveillance — Phase 1 Read-Only Architecture Audit

## 1. Executive Summary

This document records the read-only architecture audit of the existing **STOCK PRO — Institutional Flow Intelligence (IFI)** platform prior to adding the **Institutional Activity Surveillance Agent** module.

Key findings:
1. The platform already has a deterministic 7-detector **Institutional Activity Detection Engine** (M2.3.3), **Flow Strength Scoring Engine** (M2.3.4), **Multi-Timeframe Confirmation Service** (M2.3.5), **Sector/Market Aggregation** (M2.3.6), **Leaderboard Ranking Service** (M2.3.7), **Signal & Alert Engine** (M2.3.8), **WindowSchedulerService** + **SupervisedStreamWorker**, **EventBackboneService** (Redis Streams), and six **Operational Agents** orchestrated by `SupervisorAgent` in `AgentAndWorkerRuntimeBootstrap`.
2. Those existing analytics modules focus on **real-time analytical computation and signal rules** (`MarketFlowSignal` with 8 lifecycle states), mostly maintaining runtime dictionaries alongside shared/personal analytical ORM tables.
3. The platform currently **lacks**:
   - User-owned & team-shared **Priority Watchlists** (CRUD APIs, persistent DB models, priority monitoring state). Currently only static env settings (`TWELVE_DATA_WATCHLIST`, `ALPACA_WATCHLIST`, `SEC_EDGAR_WATCHLIST_CIKS`) and browser `localStorage` lists (`ifi_ticker_watchlist`, `ifi_flow_favorites`) exist.
   - Dedicated **Surveillance Coordinator / Universe Monitor / Priority Watchlist Monitor** tying operational agents and existing M2.3.3–M2.3.8 outputs into continuous stock-level surveillance cycles without starving universe coverage.
   - **User-isolated In-App Alert Center persistence** with the required 6-state lifecycle (`DETECTED`, `VALIDATING`, `CONFIRMED`, `ACTIVE`, `RESOLVED`, `DISMISSED`), `owner_user_id` ownership, read/unread & acknowledge/dismiss tracking, explainable evidence provenance breakdown (`verified_execution`, `inferred_activity`, `delayed`, `synthetic`, `unavailable`), and user-configurable **Alert Preferences**.
   - **Real-time Server-to-Browser WebSocket Alert Push**: `backend/app/api/websocket/__init__.py` is currently empty; all existing WebSocket managers are outbound market-data ingestion clients (`BinanceWebSocketManager`, `TwelveDataWebSocketManager`, `AlpacaWebSocketManager`, `UpstoxWebSocketManager`).
4. All proposed work will be **strictly additive**: zero modifications to the 7 detectors, M2.3.4 scoring formulas, existing M2.3.8 `/market-flow/signals/*` contracts, provider adapters, Flow Canvas, Order Blocks, MarketTicker, or existing Alembic migrations (`0001` through `0026_auth_rbac_audit`).

---

## 2. Existing Agent & Runtime Infrastructure

Inspected files:
- `backend/app/agents/operational.py`
- `backend/app/agents/bootstrap.py`
- `backend/app/market_data/scheduler/service.py`
- `backend/app/events_backbone/service.py`
- `backend/app/agent_framework/events.py`

### 2.1 Operational Agents (`backend/app/agents/operational.py`)
All agents inherit from `BaseOperationalAgent` and report heartbeat/error/execution telemetry:
- `MarketDataAgent`: monitors provider stream connectivity and ingestion freshness.
- `DataQualityAgent`: runs `MarketDataQualityEngine` completeness, staleness, and anomaly checks.
- `ProviderHealthAgent`: tracks provider connectivity and entitlement state via `ProviderRegistry` and `DataAccessPolicyService`.
- `InstitutionalFlowAgent`: inspects latest M2.3.4 `FlowStrengthScoringService` and M2.3.5 `MultiTimeframeConfirmationService` metrics.
- `RecoveryDiagnosticsAgent`: delegates to `PipelineMonitoringService` for recovery diagnostics.
- `SupervisorAgent`: aggregates child operational agent statuses into unified health metrics.

### 2.2 Runtime Bootstrap & Scheduler (`backend/app/agents/bootstrap.py` & `WindowSchedulerService`)
`AgentAndWorkerRuntimeBootstrap` (wired in `backend/app/main.py` lifespan):
- Registers 5 deterministic scheduler job IDs:
  1. `ifi_market_data_quality_check`
  2. `ifi_provider_health_check`
  3. `ifi_institutional_flow_analysis`
  4. `ifi_cross_timeframe_aggregation`
  5. `ifi_agent_health_and_diagnostics`
- Registers `SupervisedStreamWorker` (`ifi-market-raw-worker` on `ifi:stream:market.raw`).
- Executes `run_scheduled_cycle()` guarded by Redis distributed lock `ifi:lock:scheduler_cycle`.
- `WindowSchedulerService` provides `process_incoming_event()`, backpressure control (`BackpressureController`), window assignment (`WindowLifecycleManager`), idempotent job registration (`register_job_idempotent`), and worker lifecycle management.

### 2.3 Event Backbone & Redis Streams (`backend/app/agent_framework/events.py`)
- Defines `EventType` enums and `STREAM_NAMES` routing (`ifi:stream:market.raw`, `ifi:stream:market.validated`, `ifi:stream:signals.institutional`, `ifi:stream:rankings`, `ifi:stream:agent.health`, etc.).
- Enforces personal data isolation naming conventions (`personal.*` prefixed event types and dedicated personal stream isolation).

---

## 3. Institutional Activity Infrastructure (M2.3.1 – M2.3.8)

Inspected files:
- `backend/app/market_data/institutional/{enums,schemas,engine,models,service}.py`
- `backend/app/market_data/api/{institutional_routes,flow_routes,confirmation_routes,aggregation_routes,leaderboard_routes,signal_routes}.py`
- `backend/app/market_data/flow_scoring/{schemas,service}.py`
- `backend/app/market_data/signals/{enums,schemas,rules,service}.py`

### 3.1 Seven Deterministic Institutional Activity Detectors (`InstitutionalActivityEngine`)
Implemented in `backend/app/market_data/institutional/engine.py`:
1. `volume_anomaly`
2. `value_anomaly`
3. `sustained_flow`
4. `large_trade`
5. `repeated_activity`
6. `price_flow_divergence`
7. `accumulation_distribution`

Outputs `InstitutionalActivityCandidateSchema` (with `CandidateLifecycleStatus`: `DETECTED`, `ACTIVE`, `STRENGTHENING`, `WEAKENING`, `RESOLVED`, `EXPIRED`) and `DetectorEvidenceRecord` items containing `detector_name`, `evidence_category`, `status`, `direction`, `observed_metric`, `baseline_metric`, `measured_deviation`, `confidence_score`, `reason_codes`, and `extra_metadata`.
Persisted in `institutional_activity_candidates`, `personal_institutional_activity_candidates`, `institutional_activity_evidence`, and `institutional_activity_history`.

### 3.2 Scoring, Confirmation, Aggregation & Leaderboards
- **Flow Strength (M2.3.4)**: `FlowStrengthScoringService` computes `buying_strength`, `selling_strength`, `activity_intensity`, `evidence_confidence` (0–100 scales), `net_directional_bias`, `data_coverage`, component contributions, and caps.
- **Multi-Timeframe Confirmation (M2.3.5)**: `MultiTimeframeConfirmationService` exposes `/api/v1/market-flow/confirmation/health` and `/api/v1/market-flow/confirmation/{instrument_key}` evaluating alignment across supported timeframes (`1m`, `5m`, `15m`, `1h`, `4h`, `1d`).
- **Sector/Market Aggregation (M2.3.6)**: `/api/v1/market-flow/aggregation/{health,markets,sectors}`.
- **Leaderboards (M2.3.7)**: `/api/v1/market-flow/leaderboards/{health,"",companies,...}` (recently consumed by Order Blocks + Sector Heatmap).
- **Signal Engine (M2.3.8)**: `InstitutionalFlowSignalService` with `build_default_rules()` (e.g., `RULE_CO_STRONG_BUY` min strength `70.0`, `min_evidence_confidence=55.0`; `RULE_CO_MTF_BUY` min `65.0` across `min_eligible_timeframes=3`, `cooldown_seconds=300`, `expiry_seconds=3600`).

### 3.3 Verified Existing Endpoints
- `GET /api/v1/institutional-activity/candidates`
- `GET /api/v1/institutional-activity/candidates/{candidate_id}`
- `GET /api/v1/institutional-activity/instruments/{instrument_key:path}/summary`
- `GET /api/v1/institutional-activity/detectors`
- `GET /api/v1/institutional-activity/evidence`
- `GET /api/v1/institutional-activity/health`
- `GET /api/v1/market-flow/trades`, `/classification/summary`, `/instruments/{key}/summary`, `/providers/capabilities`, `/health`, `/instruments/{key}/delta`, `/cvd`, `/imbalance`, `/volume-surge`, `/aggregation/health`
- `GET /api/v1/market-flow/confirmation/health`, `/confirmation/{instrument_key}`
- `GET /api/v1/market-flow/aggregation/markets`, `/aggregation/sectors`
- `GET /api/v1/market-flow/leaderboards`, `/leaderboards/companies`
- `GET /api/v1/market-flow/signals/{health,active,summary,rules,"",{signal_id},{signal_id}/history}`, `POST /api/v1/market-flow/signals/{signal_id}/acknowledge`, `POST /api/v1/market-flow/signals/{signal_id}/resolve`

---

## 4. Watchlist & Database Audit

### 4.1 Watchlists
- **Backend DB/API**: **None exist.** Searching `backend/app/` confirms only env config fields (`TWELVE_DATA_WATCHLIST`, `ALPACA_WATCHLIST`, `SEC_EDGAR_WATCHLIST_CIKS` in `backend/app/core/config.py`)—no SQLAlchemy watchlist tables, no user ownership isolation, and no watchlist REST endpoints.
- **Frontend**: Only temporary browser `localStorage` arrays (`ifi_ticker_watchlist` in `MarketTicker.tsx` and `ifi_flow_favorites`).
- **Requirement**: Build server-side persistent, DB-backed Watchlists (`surveillance_watchlists`, `surveillance_watchlist_items`) supporting `PERSONAL` (user-isolated via `owner_user_id`) and `SHARED`/`TEAM` watchlists while enforcing RBAC & entitlements.

### 4.2 Database & Security Foundations
- Latest Alembic revision: `0026_auth_rbac_audit` (`down_revision = "0025_backtesting_and_regimes"`).
- Central ORM registry: `backend/app/models/__init__.py`, imported by `backend/alembic/env.py`.
- Security & RBAC: `backend/app/security/{dependencies,enums,models,service}.py` provide `require_permission(...)` (`PermissionCode.FLOW_READ`, etc.), `AuthenticatedPrincipal` (`user_id`, `roles`, `permissions`, `is_super_admin`), and per-user ownership isolation pattern (verified in `backend/app/backtesting/routes.py` passing `owner_user_id=principal.user_id, allow_all=principal.is_super_admin`).
- Entitlements: `DataAccessPolicyService` + `enforce_shared_pipeline_access(...)` enforce fail-closed scope and personal vs shared data isolation (`DataClassification.PERSONAL_RESTRICTED` vs `PUBLIC` / `LICENSED_RESTRICTED`).

---

## 5. Missing Capabilities & Proposed Additive Implementation

| Capability | Current Status | Additive Component Needed |
|---|---|---|
| Surveillance Cycle Coordination | Partial (`InstitutionalFlowAgent` reads global metrics) | `SurveillanceCoordinator` + `InstitutionalSurveillanceAgent` integrated in `AgentAndWorkerRuntimeBootstrap` |
| Stock-Level Universe Monitoring | Missing (no unified per-stock surveillance ledger) | `UniverseMonitor` + `surveillance_stock_states` table |
| User Priority Watchlists | Missing | `PriorityWatchlistMonitor` + `surveillance_watchlists` & `surveillance_watchlist_items` + CRUD API |
| Surveillance Signal Validation | Reuses M2.3.3–M2.3.5 | `SignalValidationEngine` consuming detector evidence, flow scores, MTF confirmation, and quality/provenance without altering scores |
| Alert Policy & Deduplication | Partial (M2.3.8 rules in-memory) | `AlertPolicyEngine` + persistent `surveillance_alert_policies` + cooldown & evidence gates |
| 6-State Alert Lifecycle | Different lifecycle in M2.3.8 (`DETECTED..EXPIRED`) | `AlertLifecycleManager` (`DETECTED`, `VALIDATING`, `CONFIRMED`, `ACTIVE`, `RESOLVED`, `DISMISSED`) + `surveillance_alerts` & `surveillance_alert_history` |
| User Alert Preferences | Missing | `surveillance_preferences` table + `/api/v1/surveillance/preferences` |
| In-App Real-Time Alert Push | Missing (`api/websocket/__init__.py` empty) | `/api/v1/surveillance/ws` WebSocket hub + Redis stream publishing + client reconnect fallback |
| Surveillance Terminal UI | Missing | `/surveillance` page with Overview, Priority Watchlist, Live Surveillance Feed, Alert Center + Drawer, Stock Investigation, Alert Preferences |
