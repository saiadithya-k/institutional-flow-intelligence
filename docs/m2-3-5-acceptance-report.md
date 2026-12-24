# M2.3.5 Acceptance Report — Multi-Timeframe Confirmation Engine

**Review Date:** 2026-12-13  
**Status:** ACCEPTED  

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Alignment & session boundaries | PASS | UTC persistence, `Asia/Kolkata` holiday/session checks, no look-ahead, per-timeframe staleness & late arrival |
| Direction & agreement | PASS | `BUY`/`SELL`/`NEUTRAL`/`CONFLICTED`/`UNKNOWN`; missing & unsupported excluded from denominator |
| Horizon biases & correlation control | PASS | `SHORT_TERM`, `MEDIUM_TERM`, `LONG_TERM` biases; single-timeframe/1m-only cannot trigger `STRONG_*_CONFIRMATION` |
| Conflict detection & confidence caps | PASS | All 7 conflict types detected; severe conflicts cap confidence at `49.0`; `STALE` ≤ `25.0`; `INVALID` = `0.0` |
| Lifecycle & deterministic recomputation | PASS | `DETECTED -> DEVELOPING -> CONFIRMED -> STRENGTHENING / WEAKENING / CONFLICTED -> INVALIDATED / EXPIRED` |
| Entitlement & Upstox isolation | PASS | `UPSTOX` -> `UNSUPPORTED_PROVIDER`; personal records isolated in `personal_market_flow_confirmations` & `ifi:personal:*` |
| Alembic & Docker health | PASS | Migration `0013_flow_strength_scoring -> 0014_mtf_confirmation` applied; containers healthy |
| Live API endpoints | PASS | `GET /api/v1/market-flow/confirmation/health` and `GET /api/v1/market-flow/confirmation` verified `200 OK` |
| Full automated test suite | PASS | `..\.venv\Scripts\python.exe -m pytest -v`: **149 passed, 0 failed** (including 5/5 in `tests/test_multi_timeframe_confirmation.py`) |
