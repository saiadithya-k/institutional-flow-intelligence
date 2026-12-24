# M2.3.8 Acceptance Report — Institutional Flow Signal & Alert Engine

**Review Date:** 2026-12-13  
**Status:** PASS  

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| 25 signal categories & rule registry | PASS | 13 company, 6 sector, 6 market rules with quality floor protection |
| Severity & explanations | PASS | Separate from confidence; `CRITICAL` gated on confidence + coverage + confirmation/persistence |
| Deduplication, cooldown & lifecycle | PASS | Fingerprinting, cooldown suppression, `DETECTED -> ACTIVE/STRENGTHENING/WEAKENING -> ACKNOWLEDGED/RESOLVED/INVALIDATED/EXPIRED`, reactivation |
| Personal/shared isolation | PASS | `UPSTOX` -> `UNSUPPORTED_PROVIDER` invalidation/exclusion; personal signals isolated in `personal_flow_signals` & `ifi:personal:*` |
| Alembic upgrade & downgrade | PASS | `0016_flow_leaderboards -> 0017_flow_signals` upgraded, downgraded, and re-upgraded cleanly |
| Docker & live APIs | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy; `/signals/health` (`rule_count: 25`) & `/signals/summary` verified `200 OK` |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **158 passed, 0 failed** (including 3/3 in `tests/test_flow_signals.py`) |
