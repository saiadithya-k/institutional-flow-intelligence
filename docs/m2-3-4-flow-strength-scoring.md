# M2.3.4 — Flow Strength Scoring Engine

**Calculation Version:** `2.3.4`  
**Status:** Implemented & Accepted  

> **Important Semantic Boundary:** Flow strength scores measure observed market activity and inferred buyer-initiated / seller-initiated directional pressure. They **do not** prove institutional identity, intent, or ownership.

---

## 1. Architecture

Package: `backend/app/market_data/flow_scoring/`

- `enums.py`: `ScoreStatus` (`READY`, `PROVISIONAL`, `INSUFFICIENT_DATA`, `STALE`, `INVALID`, `UNSUPPORTED_PROVIDER`, `REBUILDING`), `StrengthBand`, `ActivityIntensityBand`, `EvidenceConfidenceBand`.
- `schemas.py`: `FlowScoringInput`, `NormalizedFeatureSet`, `ComponentContribution`, `FlowStrengthScoreResult`, `FlowStrengthConfig`, `FlowStrengthMetrics`.
- `normalization.py`: Reproducible, no-look-ahead (`window_end <= current.window_start`) same-instrument, same-timeframe, same-currency feature normalization.
- `directional_pressure.py`: Independent `BUYING_STRENGTH` (0–100), `SELLING_STRENGTH` (0–100), and `NET_DIRECTIONAL_BIAS` (-100 to +100).
- `activity_intensity.py`: Direction-agnostic `ACTIVITY_INTENSITY` (0–100) with explicit unknown-side volume disclosure.
- `evidence_confidence.py`: Independent `EVIDENCE_CONFIDENCE` (0–100) and `DATA_COVERAGE` (0–100) with hard caps.
- `stability.py`: Display-only EMA smoothing (`alpha=0.35`) separated from raw deterministic scores and suppressed on quality failures.
- `explanations.py`: Deterministic, evidence-backed explanation builder (never LLM-generated, never claims institutional identity).
- `scoring.py`: `FlowStrengthScoringEngine` supporting `1m`, `5m`, `15m`, `1h`, `4h`, `1d` independently.
- `models.py` & `service.py`: Fail-closed `DataAccessPolicyService` enforcement, isolated shared vs. personal DB persistence (`market_flow_strength_scores`, `personal_market_flow_strength_scores`, `market_flow_strength_score_history`), and idempotent Redis Streams event publishing.

---

## 2. Feature Normalization & Cross-Currency Isolation

- **No look-ahead bias:** Only prior windows of the same `provider_code`, `provider_instrument_key`, `timeframe`, and `currency` with `window_end <= current.window_start` are eligible.
- **Cross-currency isolation:** Historical windows with a different currency are excluded and counted in `cross_currency_blocked_count`.
- **Robust Z-Score:** Median/MAD z-score `(x - median) / (1.4826 * MAD)`, clipped to `[-3.0, +3.0]`, mapped linearly to `[0.0, 1.0]`.
- **Historical Percentile:** Fraction of prior eligible windows with volume `<= current_volume`.
- **Missing / Zero / Insufficient Baselines:** Explicitly flagged in `missing_features` and `normalization_notes`; missing values are never fabricated as zero.

---

## 3. Feature Dependency Map & Correlation Controls

`FEATURE_DEPENDENCY_MAP` groups correlated indicators so they are **never double-counted**:

| Feature / Detector | Dependency Group | Aggregation Rule |
| :--- | :--- | :--- |
| `volume_imbalance_norm`, `value_imbalance_norm` | `DIRECTIONAL_IMBALANCE` | Mean of available directional imbalances |
| `cvd_momentum_norm` | `CVD_MOMENTUM` | Clipped step delta normalized by baseline median |
| `VOLUME_ANOMALY`, `VALUE_ANOMALY`, `volume_surge_norm` | `SIZE_SURGE` | Max within group |
| `SUSTAINED_FLOW`, `ACCUMULATION_DISTRIBUTION` | `SUSTAINED_FLOW` | Max within group |
| `LARGE_TRADE`, `REPEATED_ACTIVITY` | `MICROSTRUCTURE_BURST` | Max within group |

### Directional Pressure Weights (Default)
- `DIRECTIONAL_IMBALANCE`: `0.35`
- `CVD_MOMENTUM`: `0.20`
- `SIZE_SURGE`: `0.15`
- `SUSTAINED_FLOW`: `0.15`
- `MICROSTRUCTURE_BURST`: `0.15`

`NET_DIRECTIONAL_BIAS = BUYING_STRENGTH - SELLING_STRENGTH` (bounded `[-100.0, +100.0]`).

### Activity Intensity Weights (Default, Direction-Agnostic)
- `VOLUME_SURGE`: `0.35`
- `TRADE_VALUE_RATIO`: `0.25`
- `TRADE_COUNT_ANOMALY`: `0.20`
- `BURST_EVENTS`: `0.20`

Unknown-side volume is excluded from directional scores and included in `ACTIVITY_INTENSITY` only when eligible, with `unknown_volume_disclosed=True` and `unknown_volume_share` reported.

---

## 4. Evidence Confidence & Hard Caps

Weighted components: `SOURCE_QUALITY` (0.18), `CLASSIFICATION_COVERAGE` (0.16), `FRESHNESS` (0.12), `CLASSIFICATION_CONFIDENCE` (0.12), `KNOWN_SIDE_RATIO` (0.12), `BASELINE_ADEQUACY` (0.12), `WINDOW_COMPLETENESS` (0.08), `INDEPENDENT_BREADTH` (0.05), `DETECTOR_QUALITY` (0.05).

Hard caps:
- `INVALID`, `UNSUPPORTED_PROVIDER`, `REBUILDING`: `0.0` (`HARD_CAP_ZERO`)
- `STALE`: max `25.0` (`CAP_STALE_DATA_MAX_25`)
- Quality failure / low quality score: max `35.0` (`CAP_QUALITY_FAILURE_MAX_35`)
- `LOW_COVERAGE` (`< 0.40`) / `INSUFFICIENT_DATA`: max `39.0`
- High unknown-side ratio (`> 0.50`): max `54.0`
- Insufficient baseline (`< 3` prior windows): max `55.0`
- `PROVISIONAL` / `OPEN` aggregate: max `69.0`

---

## 5. Score Bands

- **Strength Bands (`BUYING_STRENGTH` / `SELLING_STRENGTH`):** `0–19.99: VERY_WEAK`, `20–39.99: WEAK`, `40–59.99: MODERATE`, `60–79.99: STRONG`, `80–100: VERY_STRONG`.
- **Activity Intensity Bands:** `0–19.99: VERY_LOW`, `20–39.99: LOW`, `40–59.99: MODERATE`, `60–79.99: HIGH`, `80–100: VERY_HIGH`.
- **Evidence Confidence Bands:** `0–39.99: VERY_LOW`, `40–59.99: LOW`, `60–74.99: MODERATE`, `75–89.99: HIGH`, `90–100: VERY_HIGH`.

---

## 6. Persistence, Events, & APIs

- **Alembic Migration:** `0013_flow_strength_scoring` (`market_flow_strength_scores`, `personal_market_flow_strength_scores`, `market_flow_strength_score_history`).
- **Redis Events:** `market_flow.strength_score_updated.v1`, `market_flow.activity_intensity_updated.v1`, `market_flow.score_invalidated.v1` (and `personal.*` equivalents on `ifi:personal:*`).
- **Read-only API Endpoints:**
  - `GET /api/v1/market-flow/strength`
  - `GET /api/v1/market-flow/strength/health`
  - `GET /api/v1/market-flow/strength/{instrument_key}`
  - `GET /api/v1/market-flow/strength/{instrument_key}/history`
  - `GET /api/v1/market-flow/strength/{instrument_key}/explanation`

---

## 7. Known Limitations

- `UPSTOX` remains excluded (`UNSUPPORTED_PROVIDER`) from directional execution-flow scoring because its Market Feed V3 provides quote/LTP/depth updates rather than genuine individual trade executions.
- Cross-currency notional normalization is intentionally blocked until a verified FX conversion pipeline is explicitly wired.
