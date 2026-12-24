# IFI M3.6 — Simulated Paper Execution & Portfolio Accounting

## 1. Execution Safety Boundaries
- `ENABLE_LIVE_TRADING=false` and `ENABLE_PAPER_TRADING=true` are enforced by `PaperTradingService.assert_paper_only_boundary()`.
- `POST /api/v1/trading/orders` and `POST /api/v1/paper/live-orders` fail closed with HTTP `403` (`LIVE_TRADING_DISABLED`).
- No brokerage order APIs or live capital movement exist.
- All paper accounts enforce `X-IFI-Owner` ownership isolation (`401` if missing, `403` if caller does not own the account).

## 2. Simulated Execution Rules (`backend/app/paper_trading/execution.py`)
Supported order types:
- **`MARKET`**: Fills immediately against validated, fresh, entitled `reference_price`.
- **`LIMIT`**: Fills if `BUY` and `reference_price <= limit_price`, or `SELL` and `reference_price >= limit_price`; otherwise transitions to `PENDING_TRIGGER`. Fill price is clamped to `limit_price`.
- **`STOP_LOSS`**: Triggers when `SELL` and `reference_price <= stop_price`, or `BUY` and `reference_price >= stop_price`; otherwise transitions to `PENDING_TRIGGER`.
- **Partial Fills**: Supported via `available_fill_quantity < quantity` (`PARTIALLY_FILLED`).

## 3. Transaction-Cost & Slippage Assumptions (Estimates)
`TransactionCostConfig` (`model_version="3.6.0-sim"`):
- Default `slippage_bps`: `5.0` bps (applied adversely to `reference_price`).
- Default `fee_bps`: `3.0` bps (minimum `min_fee = 0.00`).
- **Known Limitations**: Simulated fills do not model exchange order-book queue priority, market impact, statutory Indian STT/GST/stamp-duty schedules, or exchange-grade partial liquidity beyond explicit `available_fill_quantity`. Quotes/LTP/depth are never treated as proof of executed institutional trades.

## 4. Transactional Accounting & Ledger Reconstruction
Every account initialization and simulated fill appends an immutable `PaperLedgerEntryModel` row recording `cash_before`, `cash_after`, `position_before`, `position_after`, `fees`, `slippage`, `realized_pnl`, and `execution_model_version`, guarded by unique `idempotency_key`s. `GET /api/v1/paper/accounts/{account_id}/reconstruct` replays the ledger chronologically and verifies `integrity_ok`.
