# M2.3.7 — Institutional Flow Leaderboard & Ranking Engine

**Calculation Version:** `2.3.7`  
**Status:** Implemented & Accepted  

> **Important Semantic Boundary:** Leaderboards rank observed market activity, inferred buying/selling pressure, and multi-timeframe confirmation. They **do not** prove institutional ownership, identity, or intent.

---

## 1. Architecture

Package: `backend/app/market_data/leaderboards/`

- `enums.py`: `CompanyLeaderboardCategory` (8 categories), `SectorLeaderboardCategory` (7 categories), `SnapshotStatus`, `MovementStatus`.
- `schemas.py`: `RankingPolicy`, `CompanyRankingCandidate`, `SectorRankingCandidate`, `LeaderboardEntry`, `LeaderboardSnapshot`, `AllMarketOverviewResult`, `LeaderboardMetrics`.
- `policies.py`: Fail-closed eligibility gates, composite `ranking_score` formulas (preserving raw M2.3.4/M2.3.5/M2.3.6 component scores), and deterministic tie-breakers `(-ranking_score, -evidence_confidence, -data_coverage, entity_id)`.
- `stability.py`: `RankStabilityTracker` — computes `previous_rank`, `rank_movement`, `first_appeared_at`, `time_at_current_rank_seconds`, `consecutive_appearances`, `score_change`, `confirmation_strength_change`, `entered_entities`, `exited_entities`, and anti-noise rank stabilization (`raw_rank` vs `stabilized` rank).
- `explanations.py`: Deterministic, neutral explanation builder.
- `engine.py`, `models.py`, `service.py`: `LeaderboardRankingEngine`, `validate_filter_combination`, ORM persistence (`market_flow_leaderboard_snapshots`, `market_flow_leaderboard_entries`, `market_flow_leaderboard_history`, `personal_flow_leaderboard_snapshots`, `personal_flow_leaderboard_entries`), and fail-closed `DataAccessPolicyService` + Redis Streams publishing.

---

## 2. Categories & Ranking Formulas

- **Company Categories:** `TOP_BUYING`, `TOP_SELLING`, `TOP_ACTIVITY`, `STRONGEST_CONFIRMATION`, `STRENGTHENING`, `WEAKENING`, `CONFLICTED`, `HIGH_ACTIVITY_LOW_CONFIDENCE`.
- **Sector Categories:** `TOP_BUYING_SECTORS`, `TOP_SELLING_SECTORS`, `TOP_ACTIVITY_SECTORS`, `BROADEST_BUYING_PARTICIPATION`, `BROADEST_SELLING_PARTICIPATION`, `STRONGEST_SECTOR_CONFIRMATION`, `SECTOR_VS_MARKET_CONFLICT`.
- **Top N:** `10`, `15`, `20`, `50` (invalid `top_n` or incompatible `market`+`exchange` filters raise validation error `422`).
- **Eligibility Gates:** Excludes `UNSUPPORTED_PROVIDER` (`UPSTOX`), `FUTURE_LOOKAHEAD` (`window_end > evaluation_cutoff`), `INVALID`, `STALE`, `REBUILDING`, `INSUFFICIENT_DATA`, low coverage (`< 40%`), low confidence (`< 40`, except `HIGH_ACTIVITY_LOW_CONFIDENCE`), and `UNCLASSIFIED` sectors.

---

## 3. Market Separation, Stability, APIs, & Events

- **Market & Currency Separation:** Standard leaderboards require matching `market` and `currency`. `AllMarketOverviewResult` presents separate per-market sections and normalized `0–100` comparable rankings without combining INR, USD, or crypto notional values.
- **Alembic Migration:** `0016_flow_leaderboards`.
- **Redis Events:** `market_flow.leaderboard_updated.v1`, `market_flow.leaderboard_entry_entered.v1`, `market_flow.leaderboard_entry_exited.v1`, `market_flow.leaderboard_rank_changed.v1`, `market_flow.leaderboard_degraded.v1` (and `personal.*` equivalents on `ifi:personal:*`).
- **Read-only API Endpoints:**
  - `GET /api/v1/market-flow/leaderboards/health`
  - `GET /api/v1/market-flow/leaderboards`
  - `GET /api/v1/market-flow/leaderboards/companies`
  - `GET /api/v1/market-flow/leaderboards/sectors`
  - `GET /api/v1/market-flow/leaderboards/markets`
  - `GET /api/v1/market-flow/leaderboards/coverage`
  - `GET /api/v1/market-flow/leaderboards/{leaderboard_id}`
  - `GET /api/v1/market-flow/leaderboards/{leaderboard_id}/history`
