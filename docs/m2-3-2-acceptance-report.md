# M2.3.2 Acceptance Report — Volume & Order-Flow Analytics Engine

**Review Date:** 2026-12-12  
**Status:** ACCEPTED (Migration `0011_volume_order_flow_analytics` applied; live Docker endpoints verified)

## 1. Verification Summary

| Verification Area | Status | Evidence |
| :--- | :--- | :--- |
| Eligible observation filtering | PASS | Rejects ineligible quality statuses & non-trade-level providers (`UPSTOX`) |
| Volume accounting & reconciliation | PASS | `BUY`, `SELL`, `UNKNOWN` tracked separately; count/qty/value reconciled |
| Volume & trade-value delta | PASS | `Buy - Sell` quantity and `Decimal`-safe monetary delta |
| CVD & reset policies | PASS | Per-instrument CVD with `SESSION` (`Asia/Kolkata` aware) & `CONTINUOUS`, duplicate & late-trade rebuild |
| Imbalance & unknown ratio | PASS | `(B - S)/(B + S)` returns `None` (`NULL`) on zero denominator; `unknown_ratio` separate |
| Time-window aggregation | PASS | `1m`, `5m`, `15m`, `1h`, `4h`, `1d` non-overlapping UTC windows |
| Volume surge | PASS | Elapsed-time partial normalization, zero look-ahead bias, `INSUFFICIENT_BASELINE` / `ZERO_BASELINE` |
| Persistence, events & APIs | PASS | `0011_volume_order_flow_analytics`, isolated personal tables/streams, 7 read-only APIs |
| Docker health | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy |
| Complete test suite | PASS | `133 passed` in `10.11s` (`..\.venv\Scripts\python.exe -m pytest -v`) |
