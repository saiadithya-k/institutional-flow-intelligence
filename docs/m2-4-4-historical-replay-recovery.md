# M2.4.4 — Historical Replay & Recovery Engine

## 1. Overview
Milestone **M2.4.4** provides controlled historical event replay, window rebuilds, dependency-aware downstream recalculation, crash-safe checkpointing and resume, calculation-version reproducibility (`AS_WAS` vs `LATEST_VERSION`), output comparison, and strict live/replay + personal/shared isolation.

Unlike M2.4.2's DLQ message replay (`DeadLetterAndReplayService`), which retries failed delivery envelopes, M2.4.4 reconstructs historical intelligence across time ranges, instruments, markets, sectors, and pipeline dependencies without interfering with live Redis consumer-group offsets or silently overwriting live outputs.

---

## 2. Replay Modes (`ReplayMode`)
- **`EVENT_REPLAY`**: Replays persisted historical source events in deterministic event-time order through M2.4.1 `IntelligencePipelineService`.
- **`WINDOW_REBUILD`**: Reconstructs selected timeframe windows while preserving prior calculation versions.
- **`INSTRUMENT_REPLAY`**: Reconstructs intelligence for a required `instrument_id` over a bounded historical range.
- **`MARKET_REPLAY`**: Reconstructs eligible intelligence for a required `market` while preserving exchange/provider boundaries.
- **`SECTOR_REPLAY`**: Reconstructs sector-level aggregations for a required `sector`.
- **`PIPELINE_RECOVERY`**: Resumes an interrupted pipeline or replay from its last committed checkpoint.
- **`DEPENDENCY_REBUILD`**: Uses M2.4.1's topological DAG (`compute_affected_downstream_stages` / `resolve_execution_order`) to recalculate only `trigger_stage` and its transitive downstream stages.

---

## 3. Deterministic Event Ordering (`backend/app/market_data/replay/ordering.py`)
`sort_historical_events` partitions events by market (prohibiting cross-market ordering assumptions) and orders by:
1. `source_timestamp` (UTC)
2. `exchange_timestamp` (UTC, falling back to `source_timestamp`)
3. `provider_sequence` (numeric sequences ordered before missing sequences)
4. `event_id` (stable tie-breaker)

Events missing `source_timestamp` are rejected (never fabricated), duplicate `event_id`s are skipped and counted, out-of-order arrivals are tracked, and missing `provider_sequence` values are recorded as sequence ambiguities.

---

## 4. Checkpointing, Resume & Lifecycle (`ReplayState`)
Durable `ReplayCheckpointRecord` snapshots capture `replay_id`, `mode`, `source_stream_or_table`, `last_event_id`, `last_event_timestamp`, `last_ordering_key`, `current_stage`, `window_position`, `completed_stage_ids`, `calculation_versions`, `configuration_version`, `source_watermark`, `processed_count`, `failed_count`, and `checkpoint_timestamp`.

Lifecycle states: `PENDING`, `VALIDATING`, `RUNNING`, `PAUSED`, `CHECKPOINTING`, `COMPLETED`, `COMPLETED_WITH_ERRORS`, `FAILED`, `CANCELLED`, `NON_REPRODUCIBLE`.
- **Pause / Resume / Cancel / Restart**: Resuming rechecks current entitlements; cancellation stops safely at batch boundaries; restarting resets processed keys/results and replays from the beginning.

---

## 5. Calculation-Version Reproducibility (`CalculationVersionRegistry`)
- **`AS_WAS`**: Resolves the exact historical `CalculationVersionManifest` (`pipeline_definition_version`, `stage_implementation_version`, `scoring_version`, `confirmation_version`, `aggregation_version`, `leaderboard_version`, `signal_rule_set_version`, `scheduler_window_version`, `replay_configuration_version`). If unavailable or unsupported, the job is marked `NON_REPRODUCIBLE` rather than silently falling back.
- **`LATEST_VERSION`**: Uses the current supported version manifest.

---

## 6. Output Comparison (`compare_replay_outputs`)
Compares original vs replayed outputs across flow metrics (`EXACT_MATCH`, `NUMERICALLY_EQUIVALENT`, `DIFFERENT`, `MISSING_OUTPUT`, `ADDITIONAL_OUTPUT`, `NON_REPRODUCIBLE`) within configurable `tolerance`, without mutating original records.

---

## 7. Resource Controls, Live Isolation & Personal Isolation
- **Resource Controls (`ReplayResourceController`)**: Enforces `batch_size`, `max_concurrency`, `max_per_market_jobs`, `max_duration_seconds`, `max_query_limit`, `throttle_delay_ms`, and `yield_on_live_backpressure` (yielding when `BackpressureController.is_saturated` or `is_degraded`).
- **Live/Replay Isolation**: Replay runs carry `replay_id` and `trigger_source="historical_replay:{replay_id}"`, emit to `ifi:replay.<provider>` / `ifi:personal:replay.<provider>`, never touch live consumer-group offsets, and require explicit `promote_results()` authorization.
- **Personal/Shared Isolation**: `UPSTOX` / `PERSONAL_RESTRICTED` jobs persist to `personal_replay_jobs` and `personal_replay_checkpoints`, emit only to `ifi:personal:replay.*`, are hidden from `TEAM` queries, and are blocked from promotion to `TEAM`/`PUBLIC` scope.

---

## 8. APIs & Events
- **APIs (`backend/app/market_data/api/replay_routes.py`, prefix `/api/v1/market-flow/replay`)**:
  - `GET /health`, `POST /jobs`, `GET /jobs`, `GET /jobs/{replay_id}`, `GET /jobs/{replay_id}/checkpoints`, `POST /jobs/{replay_id}/pause`, `POST /jobs/{replay_id}/resume`, `POST /jobs/{replay_id}/cancel`, `POST /jobs/{replay_id}/restart`, `GET /jobs/{replay_id}/comparison`, `POST /jobs/{replay_id}/promote`, `GET /coverage`.
- **Events (`backend/app/agent_framework/events.py`)**:
  - `market_flow.replay_{started,checkpointed,paused,resumed,completed,failed,cancelled}.v1`, `market_flow.rebuild_{requested,completed}.v1`, and their `personal.*` equivalents.

---

## 9. Known Limitations
- Historical source events are queried from the registered replay event store (`register_historical_events`) rather than scanning arbitrary TimescaleDB raw tables directly without an explicit adapter query.
- `ENABLE_LIVE_TRADING=false` remains strictly enforced.
