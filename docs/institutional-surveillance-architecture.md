# Institutional Activity Surveillance — Architecture Specification

> **Changed in M3.9:** surveillance now covers only watchlist stocks, not the whole market, and each result carries an evidence report. Where this page says otherwise, [M3.9](m3-9-institutional-terminal.md) applies.

## 1. Design Principles & Non-Invasive Guarantees

1. **Strictly Additive**: Zero edits to the 7 deterministic detectors (`InstitutionalActivityEngine`), `FlowStrengthScoringService`, `MultiTimeframeConfirmationService`, `SectorMarketAggregationService`, `LeaderboardRankingService`, `InstitutionalFlowSignalService`, provider adapters, Flow Canvas, Order Blocks, MarketTicker, or Alembic revisions `0001`–`0026`.
2. **Score Immutability**: Watchlist priority boosts **monitoring order/cadence only** — it NEVER increases or alters `buying_strength`, `selling_strength`, `activity_intensity`, `evidence_confidence`, or detector confidence scores.
3. **Fail-Closed Provenance & Scope**:
   - Every candidate/score/alert passes `DataAccessPolicyService` (`enforce_shared_pipeline_access`) before evaluation or exposure.
   - `PERSONAL_RESTRICTED` data (e.g., Upstox personal streams) is strictly isolated by `owner_user_id` and `access_scope='PERSONAL'` and never leaks into `TEAM`/`SHARED` views.
   - Quotes, LTP, and order-book depth are explicitly tagged as non-execution inputs; inferred institutional-like signals never claim confirmed institutional identity.
   - `ENABLE_LIVE_TRADING` remains `false`. Delivery is strictly in-app (no email, SMS, WhatsApp, Telegram, or paid LLM calls).

---

## 2. Backend Module Topology (`backend/app/surveillance/`)

```
backend/app/surveillance/
├── __init__.py
├── enums.py              # AlertLifecycleState (6), SurveillanceDirection, ProvenanceKind, PolicyCategory, FeedEventKind
├── models.py             # SQLAlchemy 2.x ORM models (7 additive tables)
├── schemas.py            # Pydantic v2 API/domain contracts & full Explainability payloads
├── universe_monitor.py   # UniverseMonitor: tracks eligible instruments, prevents duplicates, starves neither universe nor watchlist
├── watchlist_monitor.py  # PriorityWatchlistMonitor: CRUD + user/shared isolation + priority queue weighting
├── validator.py          # SignalValidationEngine: consumes M2.3.3/M2.3.4/M2.3.5 + MarketDataQualityEngine + provenance classification
├── policy_engine.py      # AlertPolicyEngine: deterministic thresholds, min evidence gates, cooldown & dedup fingerprinting
├── lifecycle.py          # AlertLifecycleManager: 6-state machine (DETECTED->VALIDATING->CONFIRMED->ACTIVE->RESOLVED|DISMISSED) + audit trail
├── coordinator.py        # SurveillanceCoordinator: idempotent cycles, bounded concurrency, retry/backoff, non-starving priority scheduling
├── agent.py              # InstitutionalSurveillanceAgent(BaseOperationalAgent) wired into AgentAndWorkerRuntimeBootstrap & SupervisorAgent
├── service.py            # InstitutionalSurveillanceService: facade coordinating DB persistence, Redis Streams, WS broadcast, and RBAC queries
├── routes.py             # FastAPI routers for /api/v1/surveillance/* and /api/v1/alerts/*
└── ws.py                 # WebSocket connection hub (/api/v1/surveillance/ws) with user-scoped subscription & sequence numbers
```

---

## 3. Core Component Specifications

### 3.1 `UniverseMonitor`
- Reads registered instruments from `MarketData` caches, `InstitutionalActivityService`, `FlowStrengthScoringService`, `MultiTimeframeConfirmationService`, and eligible DB `Instrument` mappings.
- Respects provider health & `DataAccessPolicyService` entitlements: instruments whose providers are unentitled/offline are marked with explicit coverage status (`UNAVAILABLE` / `DEGRADED`) rather than fabricated values.
- Maintains stock-level `SurveillanceStockState` (`direction`, `buying_score`, `selling_score`, `activity_intensity`, `evidence_confidence`, `timeframe_confirmations`, `data_provenance`, `watchlist_priority_count`, `last_evaluated_at`).
- Deduplicates evaluation events using `(scope_owner_key, instrument_key, window_cutoff, payload_digest)`.

### 3.2 `PriorityWatchlistMonitor`
- Manages user `SurveillanceWatchlist` (`PERSONAL` scoped by `owner_user_id` or `SHARED` with RBAC checks) and `SurveillanceWatchlistItem` (`symbol`, `exchange`, `market`, `instrument_key`, `priority_level`, `notes`).
- Adding an instrument marks it `watchlist_priority = true` without spawning duplicate detector pipelines.
- Removing an instrument recomputes priority flags cleanly without deleting shared market universe state.
- Scheduling fairness: each cycle allocates at least **30%** processing budget to non-watchlist universe symbols so priority watchlists cannot starve background universe coverage.

### 3.3 `SignalValidationEngine`
Consumes read-only outputs from existing engines:
- **M2.3.3 Detectors**: extracts all active `DetectorEvidenceRecord` entries across the 7 detectors (`volume_anomaly`, `value_anomaly`, `sustained_flow`, `large_trade`, `repeated_activity`, `price_flow_divergence`, `accumulation_distribution`).
- **M2.3.4 Flow Strength**: reads unmodified `buying_strength`, `selling_strength`, `activity_intensity`, `evidence_confidence`.
- **M2.3.5 Confirmation**: reads aligned timeframe confirmations (`1m`, `5m`, `15m`, `1h`, `4h`, `1d`) and net directional agreement.
- **Provenance Classification**: attaches explicit structured `data_provenance` distinguishing:
  - `VERIFIED_EXECUTION` (trade-level verified execution data)
  - `INFERRED_ACTIVITY` (aggregated candle/quote-inferred activity, never proof of identifiable institution)
  - `DELAYED` (delayed market feed beyond freshness threshold)
  - `SYNTHETIC` (synthetic test/replay fixture)
  - `UNAVAILABLE` (missing required evidence)

### 3.4 `AlertPolicyEngine`
Configurable deterministic rule categories stored per user/default policy:
- `UNUSUAL_BUYING_ACTIVITY`
- `UNUSUAL_SELLING_ACTIVITY`
- `INCREASING_FLOW_STRENGTH`
- `PERSISTENT_BUYING_ACTIVITY`
- `PERSISTENT_SELLING_ACTIVITY`
- `MULTI_TIMEFRAME_CONFIRMATION`
- `SUDDEN_ACTIVITY_DETERIORATION`
- `WATCHLIST_STOCK_ACTIVITY`

Defaults align directly with M2.3.8 scale (`FlowStrengthConfig` / `rules.py`):
- Standard flow trigger threshold: `65.0` (strong `75.0`), min `evidence_confidence`: `55.0`, min detectors: `2` (or `1` high-confidence `>=75` for watchlist trigger), min timeframe confirmations: `2` (for MTF category `3`), cooldown `300s`, persistence windows `2`.
- Rejects generating `ACTIVE` alerts on `UNAVAILABLE` evidence or blocked/synthetic-mixed sources (synthetic fixtures stay isolated and clearly tagged).

### 3.5 `AlertLifecycleManager`
Strict 6-state machine:
- `DETECTED`: Initial threshold crossed in a single evaluation pass.
- `VALIDATING`: Evidence collected; awaiting persistence window / secondary confirmation or provenance verification.
- `CONFIRMED`: Persistence & evidence gates passed; ready for activation.
- `ACTIVE`: Live alert surfaced in Alert Center and Live Feed; triggers in-app notification & WS push.
- `RESOLVED`: Flow decayed below resolution threshold, deteriorated, or observation window closed.
- `DISMISSED`: Manually dismissed by the owning user/operator.

Allowed transitions enforce deterministic audit integrity:
- `DETECTED` -> `VALIDATING`, `CONFIRMED`, `ACTIVE`, `RESOLVED`, `DISMISSED`
- `VALIDATING` -> `CONFIRMED`, `ACTIVE`, `RESOLVED`, `DISMISSED`
- `CONFIRMED` -> `ACTIVE`, `RESOLVED`, `DISMISSED`
- `ACTIVE` -> `RESOLVED`, `DISMISSED`
- `RESOLVED`, `DISMISSED` -> terminal states (a new later occurrence creates a fresh alert only after cooldown expires).

Every transition appends an immutable `SurveillanceAlertHistory` record (`previous_state`, `new_state`, `triggering_detector`, `policy_version`, `reason`, `actor`, `evidence_snapshot`, `recorded_at`).

### 3.6 `SurveillanceCoordinator` & Runtime Integration
- Registered as `InstitutionalSurveillanceAgent` inside `AgentAndWorkerRuntimeBootstrap` (`SupervisorAgent` monitors it alongside the existing 6 agents).
- Adds scheduled job ID `ifi_institutional_surveillance_cycle` to `AgentAndWorkerRuntimeBootstrap` scheduler loop (distributed Redis lock already guards cycles).
- Bounded concurrency via `asyncio.Semaphore` and retry with exponential backoff on transient DB/Redis failures.
- Idempotent processing key prevents duplicate alerts across event replay or worker restarts.

---

## 4. Database Schema (Additive Migration `0027_institutional_surveillance.py`)

7 new SQLAlchemy tables (zero changes to existing tables):
1. `surveillance_watchlists`: `id` (UUID PK), `owner_user_id` (UUID indexed), `name`, `description`, `access_scope` (`PERSONAL` / `SHARED`), `is_default`, `created_at`, `updated_at`.
2. `surveillance_watchlist_items`: `id` (UUID PK), `watchlist_id` (FK cascade), `owner_user_id`, `instrument_key`, `symbol`, `exchange`, `market`, `priority_level` (`1`–`3`), `notes`, `created_at` (`UniqueConstraint(watchlist_id, instrument_key)`).
3. `surveillance_stock_states`: `id` (UUID PK), `owner_scope_key` (UUID/shared namespace string), `owner_user_id` (nullable for TEAM shared states), `access_scope`, `data_classification`, `instrument_key`, `symbol`, `exchange`, `market`, `provider_code`, `direction`, `buying_score`, `selling_score`, `activity_intensity`, `evidence_confidence`, `watchlist_priority`, `detector_contributions` (JSON), `timeframe_confirmations` (JSON), `data_provenance` (JSON), `last_evaluated_at`, `updated_at`.
4. `surveillance_alert_policies`: `id` (UUID PK), `owner_user_id` (nullable for system defaults), `name`, `category`, `policy_version`, `enabled`, `min_activity_score`, `min_evidence_confidence`, `min_detectors`, `min_timeframes`, `persistence_windows`, `cooldown_seconds`, `watchlist_only`, `severity`, `created_at`, `updated_at`.
5. `surveillance_alerts`: `id` (UUID PK), `owner_user_id` (UUID indexed), `access_scope`, `data_classification`, `fingerprint` (unique with `owner_user_id` for open/active dedup or explicit dedup window), `symbol`, `exchange`, `market`, `instrument_key`, `direction`, `category`, `severity`, `lifecycle_state` (`DETECTED`..`DISMISSED`), `activity_score`, `buying_score`, `selling_score`, `evidence_confidence`, `activity_intensity`, `watchlist_priority`, `triggering_detector`, `policy_id`, `policy_version`, `activation_reason`, `resolution_reason`, `detector_contributions` (JSON), `timeframe_confirmations` (JSON), `data_provenance` (JSON), `provenance_kind`, `is_read`, `acknowledged_at`, `acknowledged_by`, `resolved_at`, `dismissed_at`, `first_detected_at`, `last_updated_at`, `cooldown_until`.
6. `surveillance_alert_history`: `id` (UUID PK), `alert_id` (FK cascade), `owner_user_id`, `previous_state`, `new_state`, `triggering_detector`, `policy_version`, `reason`, `actor`, `evidence_snapshot` (JSON), `recorded_at`.
7. `surveillance_preferences`: `id` (UUID PK), `owner_user_id` (unique UUID), `alerts_enabled`, `buy_alerts_enabled`, `sell_alerts_enabled`, `min_activity_score`, `min_evidence_confidence`, `min_persistence_windows`, `min_timeframes`, `cooldown_seconds`, `watchlist_priority_boost`, `watchlist_only_alerts`, `muted_symbols` (JSON), `updated_at`.
