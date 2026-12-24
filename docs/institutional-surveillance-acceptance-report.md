# Institutional Activity Surveillance — Acceptance Report

## 1. Delivered Scope

All nine phases of the **Institutional Activity Surveillance Agent** specification have been implemented additively across backend, database, real-time transport, operational agents, and frontend UI without altering existing M2.3 detectors, Flow Strength formulas, Order Blocks, Flow Canvas, or MarketTicker behavior:

- **Audit & Architecture Documentation**:
  - `docs/institutional-surveillance-audit.md`
  - `docs/institutional-surveillance-architecture.md`
  - `docs/institutional-surveillance-api-mapping.md`
  - `docs/institutional-surveillance-data-integrity.md`
  - `docs/institutional-surveillance-testing.md`
- **Database Migration & Persistence (`0027_institutional_surveillance`)**:
  - Seven additive tables (`surveillance_watchlists`, `surveillance_watchlist_items`, `surveillance_stock_states`, `surveillance_alert_policies`, `surveillance_alerts`, `surveillance_alert_history`, `surveillance_preferences`) applied cleanly over `0026_auth_rbac_audit`.
- **Surveillance Engine & Operational Agent (`backend/app/surveillance/`)**:
  - `SurveillanceCoordinator`, `UniverseMonitor`, `PriorityWatchlistMonitor`, `SignalValidationEngine`, `AlertPolicyEngine`, `AlertLifecycleManager` (6-state lifecycle `DETECTED` -> `VALIDATING` -> `CONFIRMED` -> `ACTIVE` -> `RESOLVED` | `DISMISSED`), `InstitutionalSurveillanceAgent`, `SurveillanceWebSocketHub`, and `InstitutionalSurveillanceService`.
  - Additive integration into `AgentAndWorkerRuntimeBootstrap.run_scheduled_cycle()` without altering existing `boot.registry.count == 6` or `registered_jobs == 5`.
- **REST & Real-Time In-App Push APIs**:
  - `/api/v1/surveillance/{status,cycle,universe,feed,stocks/{key},watchlists,preferences,ws}`
  - `/api/v1/alerts/{,"",active,stats,policies,policies/{id},{id},{id}/history,{id}/read,{id}/acknowledge,{id}/dismiss,{id}/resolve}`
  - Additive `EventType` and `STREAM_NAMES` in `backend/app/agent_framework/events.py`.
- **Frontend Command Experience (`frontend/src/features/surveillance/`)**:
  - `/surveillance` route & `"Surveillance & Alerts"` sidebar entry in `navigation.ts`.
  - `SurveillanceOverview`, `LiveSurveillanceFeed` (Signal Intelligence aesthetic), `PriorityWatchlistPanel`, `AlertCenterPanel` with Explainability Inspection Drawer, `StockInvestigationPanel`, and `AlertPreferencesPanel`, backed by `useSurveillanceData` (React Query + authenticating WebSocket + reconnect backoff).

## 2. Live Verification & Visual Inspection

- Verified live container endpoint `GET http://127.0.0.1:8000/api/v1/surveillance/status` returned HTTP 200 with honest `IDLE` state (`live_trading_enabled: false`, zero fabricated alerts/scores).
- Captured desktop screenshot at `1440×940` (`surveillance_1440x940.png`) of `http://localhost:3000/surveillance` and inspected visually:
  - Confirmed 42px `MarketTicker`, top app header, sidebar navigation, 8-card KPI overview strip, Telemetry Notice, Signal Intelligence Live Surveillance feed, and Priority Watchlist panel align cleanly within `1440×940` with zero layout overlap or clipping.

## 3. Ready for Project-Owner Review

Per project boundaries, work pauses here after completing Institutional Activity Surveillance and full verification, awaiting project-owner review before starting any subsequent module.
