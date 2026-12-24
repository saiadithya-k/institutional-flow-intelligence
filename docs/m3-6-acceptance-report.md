# IFI M3.6 — Acceptance Report

**Milestone:** M3.6 — Risk Management & Paper Execution Engine  
**Status:** ACCEPTED  
**Regression Baseline:** 187 passed, 0 failed (`pytest -v`, 22.84s)  
**Alembic Head:** `0024_risk_and_paper_trading`

## 1. Acceptance Criteria Checklist

| # | Criterion | Status | Verification Evidence |
|---|---|---|---|
| 1 | Deterministic risk evaluation | PASS | `evaluate_order_risk` & `compute_portfolio_risk` (`test_risk_engine_limits_freshness_entitlement_and_auditability` passed) |
| 2 | Portfolio and position limits work | PASS | Position size, gross exposure, instrument/sector concentration, daily loss, and drawdown limits enforced |
| 3 | Paper orders simulated correctly | PASS | `MARKET`, `LIMIT`, `STOP_LOSS`, partial fills, and cancellations verified (`test_paper_execution_accounting_reconstruction_and_rollback` passed) |
| 4 | Accounting and ledger consistent | PASS | Immutable `paper_ledger_entries` + `reconstruct_portfolio_from_ledger` (`integrity_ok: true` in both pytest and live Docker) |
| 5 | Duplicate executions prevented | PASS | Unique `idempotency_key` returns existing order (`same_order_id=True`, `duplicate_order_preventions: 1`) |
| 6 | Stale or unverified prices rejected | PASS | `STALE_MARKET_DATA` and `PROVIDER_ENTITLEMENT_DENIED` verified |
| 7 | Risk decisions auditable | PASS | `RiskEvaluationRecordModel` persisted with `rule_id`, `inputs_evaluated`, `triggered_constraints`, `explanation`, `config_version` |
| 8 | Monitoring integration works | PASS | `GET /api/v1/monitoring/risk-paper` returned `risk_evaluations: 3`, `risk_rejections: 1`, `paper_orders: 2`, `simulated_fills: 1`, `duplicate_order_preventions: 1`, `ledger_integrity_ok: true` |
| 9 | Account access protected | PASS | Missing `X-IFI-Owner` -> HTTP 401; non-owner -> HTTP 403 (`ACCOUNT_ACCESS_DENIED`) |
| 10 | Real order execution impossible | PASS | `POST /api/v1/trading/orders` & `POST /api/v1/paper/live-orders` -> HTTP 403 (`LIVE_TRADING_DISABLED`) |
| 11 | `ENABLE_LIVE_TRADING=false` enforced | PASS | Verified in `RiskManagementService` (`GET /api/v1/risk/health`), `PaperTradingService.assert_paper_only_boundary()`, and `test_live_trading_cannot_be_enabled` |
| 12 | Full regression suite passes | PASS | `..\.venv\Scripts\python.exe -m pytest -v` -> `187 passed` (0 failed) |
| 13 | Docker services remain healthy | PASS | `ifi_backend`, `ifi_postgres`, `ifi_redis` healthy; `0024_risk_and_paper_trading (head)` applied cleanly; state survives `docker compose restart backend` |
| 14 | No paid services introduced | PASS | Zero paid APIs or brokerage integrations added |

## 2. Live Docker Verification Summary (12/12 Passed)
1. `GET /api/v1/risk/health` -> `status: healthy`, `paper_trading_only: true`, `live_trading_enabled: false`.
2. `POST /api/v1/paper/accounts` -> Created account `b4f99f0c-ba2a-4d86-bb57-e1467f083865` (`INR 1,000,000.0000`).
3. `POST /api/v1/risk/evaluate` -> `APPROVED` (`RISK_APPROVED_ALL_GATES`).
4. `POST /api/v1/paper/orders` -> `FILLED` 10 `RELIANCE` @ `2501.250000`.
5. `GET /api/v1/paper/accounts/{id}/positions` & `/ledger` -> Position `10.000000`, 2 ledger entries (`ACCOUNT_INIT`, `BUY_FILL`).
6. Duplicate `idempotency_key` -> `same_order_id=True`, `duplicate_order_preventions=1`.
7. Unsafe `quantity=200` order -> `REJECTED` (`MAX_POSITION_SIZE_EXCEEDED`, `MAX_INSTRUMENT_CONCENTRATION_EXCEEDED`, `MAX_SECTOR_CONCENTRATION_EXCEEDED`).
8. `GET /api/v1/monitoring/risk-paper` -> Updated non-private counters (`ledger_integrity_ok: true`).
9. `docker compose restart backend` + `GET /api/v1/paper/accounts/{id}/reconstruct` -> `reconstructed_cash == stored_cash == 974979.9962`, `integrity_ok: true`.
10. `POST /api/v1/trading/orders` -> `HTTP_403` (`LIVE_TRADING_DISABLED`).
