# M2.3.7 Acceptance Report — Institutional Flow Leaderboard & Ranking Engine

**Review Date:** 2026-12-13  
**Status:** PASS  

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Company & sector categories | PASS | All 8 company & 7 sector categories implemented with deterministic tie-breakers |
| Eligibility & exclusions | PASS | Excludes stale, invalid, rebuilding, low confidence/coverage, `UNCLASSIFIED` sectors, duplicates, and `UPSTOX` |
| Top N & filter validation | PASS | `10`, `15`, `20`, `50` supported; invalid `top_n` & incompatible `market`/`exchange` return `422` |
| Market & currency separation | PASS | Separate market leaderboards + normalized all-market overview (`is_normalized_comparable_only=true`) |
| Rank movement & stability | PASS | Tracks `previous_rank`, `rank_movement`, entries/exits, hysteresis (`raw_rank` vs `rank`), immediate stale removal |
| Personal/shared isolation | PASS | `UPSTOX` -> `INSUFFICIENT_DATA`; personal snapshots isolated in `personal_flow_leaderboard_*` & `ifi:personal:*` |
| Alembic upgrade & downgrade | PASS | `0015_sec_mkt_agg -> 0016_flow_leaderboards` upgraded, downgraded, and re-upgraded cleanly |
| Docker & live APIs | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy; `/leaderboards/health` & `/leaderboards/markets` verified `200 OK` |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **155 passed, 0 failed** (including 3/3 in `tests/test_flow_leaderboards.py`) |
