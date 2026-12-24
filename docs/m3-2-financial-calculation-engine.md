# M3.2 — Deterministic Financial Intelligence Engine

## 1. Overview
Milestone **M3.2** implements a pure-Python (`Decimal`), reproducible, provenance-preserving financial calculation engine under `backend/app/fundamental/calculators/`. It transforms verified annual and quarterly `FundamentalFinancialFact`s into profitability, growth, liquidity, leverage, efficiency, cash flow, earnings quality, valuation foundations, data-quality diagnostics, and deterministic rule-based anomaly investigation flags.

No LLM calls, paid APIs, stock recommendations, or Jury classifications are included in M3.2.

---

## 2. Calculator Modules (`backend/app/fundamental/calculators/`)
- `base.py`: `MetricStatus` (`CALCULATED`, `UNAVAILABLE_MISSING_INPUTS`, `INVALID_INCONSISTENT_INPUTS`, `NOT_APPLICABLE`, `REQUIRES_VERIFICATION`), `FactInput`, `PeriodFactBundle`, `CalculatedMetric` (with `input_fact_ids`, `source_filing_ids`, `formula`, `calculation_version="3.2.0"`), `DataQualityReport`, `safe_divide`, `validate_and_build_period_bundles`, and `build_ttm_bundle` (requires 4 contiguous compatible quarters; sums flow items and uses latest quarter balance-sheet snapshots).
- `profitability.py`: `GROSS_PROFIT_MARGIN`, `OPERATING_PROFIT_MARGIN`, `EBITDA_MARGIN`, `NET_PROFIT_MARGIN`, `ROE`, `ROA`, `ROCE`, `ROIC`.
- `growth.py`: `REVENUE_GROWTH`, `OPERATING_PROFIT_GROWTH`, `EBITDA_GROWTH`, `NET_PROFIT_GROWTH`, `EPS_GROWTH`, `YOY_QUARTERLY_REVENUE_GROWTH`, `SEQUENTIAL_QUARTERLY_REVENUE_GROWTH`, `REVENUE_CAGR`.
- `liquidity.py`: `CURRENT_RATIO`, `QUICK_RATIO`, `CASH_RATIO`.
- `leverage.py`: `TOTAL_DEBT`, `NET_DEBT`, `DEBT_TO_EQUITY`, `INTEREST_COVERAGE`, `DEBT_TO_EBITDA`.
- `efficiency.py`: `ASSET_TURNOVER`, `INVENTORY_DAYS`, `DEBTOR_DAYS`, `CREDITOR_DAYS`, `WORKING_CAPITAL_CYCLE`, `CASH_CONVERSION_CYCLE`.
- `cash_flow.py`: `OPERATING_CASH_FLOW`, `INVESTING_CASH_FLOW`, `FINANCING_CASH_FLOW`, `FREE_CASH_FLOW`, `CFO_TO_PAT`, `CFO_MINUS_PAT`.
- `earnings_quality.py`: `PROFIT_VS_CFO_GROWTH_GAP`, `RECEIVABLES_VS_REVENUE_GROWTH_GAP`, `INVENTORY_VS_REVENUE_GROWTH_GAP`, `CONSECUTIVE_NEGATIVE_FCF_COUNT`, `WORKING_CAPITAL_CHANGE_PCT`.
- `valuation.py`: `EPS`, `BOOK_VALUE_PER_SHARE`, `PE_RATIO`, `PB_RATIO`, `PS_RATIO`, `EV_TO_EBITDA`, `FCF_YIELD` (refuses missing-timestamp or stale market prices > 7 days old).
- `anomaly_detection.py`: Deterministic investigation flags (`ANOM_REV_UP_CFO_DOWN`, `ANOM_PAT_UP_RECEIVABLES_SURGE`, `ANOM_DEBT_UP_ICR_DOWN`, `ANOM_INVENTORY_OUTPACING_REV`, `ANOM_PERSISTENT_NEG_FCF`, `ANOM_OPERATING_MARGIN_COMPRESSION`, `ANOM_QTR_VS_ANNUAL_DIVERGENCE`).
- `registry.py`: `FundamentalCalculationEngine` executing separate annual, quarterly, and TTM tracks without mixing `CONSOLIDATED` and `STANDALONE` statements.

---

## 3. APIs & Events
- **Endpoints (`backend/app/fundamental/api/routes.py`, prefix `/api/v1/fundamentals`):**
  - `GET /companies/{instrument_id}/metrics`
  - `GET /companies/{instrument_id}/metrics/quarterly`
  - `GET /companies/{instrument_id}/metrics/annual`
  - `GET /companies/{instrument_id}/metrics/ttm`
  - `GET /companies/{instrument_id}/trends`
  - `GET /companies/{instrument_id}/anomalies`
  - `GET /companies/{instrument_id}/data-quality`
- **Events (`backend/app/agent_framework/events.py`, stream `ifi:stream:fundamental.events`):**
  - `fundamental.metrics.calculated`
  - `fundamental.anomaly.detected`
