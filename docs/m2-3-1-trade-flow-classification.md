# M2.3.1 — Trade Flow Classification Engine

**Status:** Implemented (Backend + Tests + Migration `0010_trade_flow_classification`)

## 1. Overview & Important Disclaimers

The **Trade Flow Classification Engine** (`backend/app/market_data/flow/`) classifies genuine observed trades into:
- `BUY_INITIATED` (inferred buyer-aggressed pressure)
- `SELL_INITIATED` (inferred seller-aggressed pressure)
- `UNKNOWN` (insufficient or conflicting evidence)

**Important Limitation:**
- `BUY_INITIATED` and `SELL_INITIATED` represent **inferred aggressor-side pressure only** — they do **NOT** prove that an institutional investor bought or sold the security.
- Quote updates, LTP updates, and depth snapshots are **never** fabricated into trade records.

---

## 2. Classification Methods & Confidence Mapping

1. **Method A — `EXPLICIT_PROVIDER_SIDE` (`0.95`, `HIGH`):**
   - Uses verified provider aggressor fields (e.g. Binance `is_buyer_maker`: `True` -> `SELL_INITIATED`, `False` -> `BUY_INITIATED`).
2. **Method B — `QUOTE_RULE` (`0.85 HIGH` if quote age ≤ 1.0s; `0.70 MEDIUM` if ≤ 5.0s):**
   - `P >= ask` -> `BUY_INITIATED`; `P <= bid` -> `SELL_INITIATED`; `bid < P < ask` -> `UNKNOWN`.
   - Rejects missing, non-positive, crossed (`bid > ask`), stale (`age > 5.0s`), or future quotes (`quote_timestamp > trade_timestamp`).
3. **Method C — `TICK_RULE` (`0.60 MEDIUM` on uptick/downtick; `0.45 LOW` on zero-tick continuation):**
   - Per-instrument bounded tick history (`max_tick_gap_seconds = 300s`); never uses other instruments or bridges stale gaps.
4. **Method D — `COMBINED_INFERENCE` (`0.90 HIGH` on agreement; `0.0 NONE` on conflict):**
   - If Quote Rule and Tick Rule agree -> uses agreed side (`COMBINED_INFERENCE`).
   - If they conflict -> `UNKNOWN` (`NONE`).

*Confidence measures evidence strength only and is never 1.0 for inferred classifications.*

---

## 3. Provider Trade-Level Capabilities

| Provider | `trade_level_supported` | Explicit Aggressor | Notes |
| :--- | :---: | :---: | :--- |
| `BINANCE` | `True` | `True` | `is_buyer_maker` & `exchange_trade_id` |
| `ALPACA` | `True` | `False` | Individual trades without explicit side (Quote/Tick/Combined) |
| `UPSTOX` | `False` | `False` | Market Feed V3 (`ltpc`/`full`/`full_d30`) provides snapshots/LTP/depth, not guaranteed individual executions |
| `TWELVE_DATA` | `False` | `False` | OHLCV & quote snapshots only |
| `FRANKFURTER` | `False` | `False` | Daily FX reference rates |
| `FRED` | `False` | `False` | Macroeconomic series |
| `SEC_EDGAR` | `False` | `False` | Regulatory filings |

---

## 4. Persistence, Events & APIs

- **Tables (`0010_trade_flow_classification`):** `trade_flow_observations` (shared/licensed) and `personal_trade_flow_observations` (`PERSONAL_RESTRICTED` isolated).
- **Events:** `market_flow.trade_classified.v1` (`ifi:stream:market_flow.classified` for shared; `ifi:personal:market_flow.classified` for personal).
- **Read-Only APIs:** `GET /api/v1/market-flow/trades`, `/classification/summary`, `/instruments/{instrument_key}/summary`, `/providers/capabilities`, `/health`.
