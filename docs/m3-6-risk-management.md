# IFI M3.6 — Deterministic Risk Management Engine

## 1. Overview
`backend/app/risk/` implements deterministic position, portfolio, order, data-freshness, entitlement, and loss-protection risk evaluation for Institutional Flow Intelligence (IFI).

## 2. Risk Formulas
- **Total Equity**: $\text{Total Equity} = \text{Cash Balance} + \sum (\text{Quantity}_i \times \text{ReferencePrice}_i)$
- **Position / Instrument Concentration**: $\frac{|\text{Quantity}_i \times \text{ReferencePrice}_i|}{\max(\text{Total Equity}, 1)}$
- **Sector Concentration**: Sum of position concentrations grouped by sector (`UNCLASSIFIED` if absent).
- **Gross Exposure %**: $\frac{\sum |\text{Market Value}_i|}{\max(\text{Total Equity}, 1)}$
- **Drawdown %**: $\frac{\max(0, \text{Peak Equity} - \text{Total Equity})}{\max(\text{Peak Equity}, 1)}$
- **Daily Loss %**: $\frac{\max(0, -(\text{Daily Realized PnL} + \min(0, \text{Unrealized PnL})))}{\max(\text{Initial Capital}, 1)}$
- **Diversification HHI**: $\sum (\text{Concentration}_i)^2$

## 3. Configurable Limits (`RiskLimitsConfig`)
Conservative defaults (configurable per account via `PUT /api/v1/risk/limits/{account_id}`, not claimed optimal):
- `max_position_size_pct`: `0.2000` (20%)
- `max_portfolio_exposure_pct`: `1.0000` (100%)
- `max_instrument_concentration_pct`: `0.2500` (25%)
- `max_sector_concentration_pct`: `0.4000` (40%)
- `max_daily_loss_pct`: `0.0500` (5%)
- `max_drawdown_pct`: `0.1500` (15%)
- `max_position_loss_pct`: `0.1000` (10%)
- `max_open_positions`: `20`
- `max_price_staleness_seconds`: `300.00`
- `require_market_session`: `true`

## 4. Decision Auditability
Every evaluation returns `RiskDecision` (`APPROVED`, `REJECTED`, or `REQUIRES_REVIEW`) and persists `RiskEvaluationRecordModel` with `evaluation_id`, `rule_id`, `inputs_evaluated`, `triggered_constraints`, `explanation`, `timestamp`, and `config_version`.
