# M2.3.3 — Institutional Activity Detection Engine

**Status:** Implemented (Backend + Tests + Migration `0012_institutional_activity`)

> **Important Disclaimer:** IFI detects unusual activity patterns consistent with possible institutional participation (`INSTITUTIONAL_ACTIVITY_CANDIDATE`, `POSSIBLE_ACCUMULATION`, `POSSIBLE_DISTRIBUTION`). It does **not** identify actual institutional traders or prove institutional intent.

## 1. Seven Deterministic Detectors

| Detector | Module | Algorithm & Thresholds |
| :--- | :--- | :--- |
| **A. Volume Anomaly** | `volume_anomaly.py` | Compares elapsed-time normalized classified volume against prior completed windows (`min_baseline_samples=3`, `surge_threshold=2.0x`) |
| **B. Value Anomaly** | `value_anomaly.py` | Currency-isolated notional surge (`surge_threshold=2.0x`), never mixing currencies |
| **C. Sustained Flow** | `sustained_flow.py` | `>=3` consecutive valid windows with consistent delta & `abs(imbalance) >= 0.20`, requiring `classification_coverage >= 0.60` |
| **D. Large Trade** | `large_trade.py` | Instrument-relative `median + 5.0 * MAD` over `>=10` historical trades (tracks direction + `UNKNOWN` separately) |
| **E. Repeated Activity** | `repeated_activity.py` | Deduplicates trades and segments same-side bursts (`>=3` trades within `5s`, `>=2` bursts) |
| **F. Price-Flow Divergence** | `price_flow_divergence.py` | Aligned return vs flow delta/imbalance (`FALLING_PRICE_POSITIVE_FLOW`, `RISING_PRICE_NEGATIVE_FLOW`, `FLAT_PRICE_DIRECTIONAL_FLOW`) |
| **G. Accumulation / Distribution** | `accumulation_distribution.py` | Rule-based hypothesis (`POSSIBLE_ACCUMULATION` / `POSSIBLE_DISTRIBUTION`) requiring `>=2` independent evidence categories |

---

## 2. Confidence Formula & Candidate Lifecycle

- **Confidence (`confidence.py`):** Groups correlated `VOLUME_ANOMALY` and `VALUE_ANOMALY` into `SIZE_SURGE` (`max` rather than summing), adds breadth bonus (`+0.08` per extra independent category up to `+0.20`), scales by `classification_coverage`, and subtracts `unknown_ratio * 0.40`. Capped at `0.95`; hard failures or `< 0.40` coverage yield `INSUFFICIENT` (`0.0`).
- **Lifecycle (`engine.py`):** `DETECTED` -> `ACTIVE` / `STRENGTHENING` / `WEAKENING` -> `RESOLVED` / `INVALIDATED` with deterministic candidate keys and inactivity expiry.

---

## 3. Persistence, Events & APIs

- **Tables (`0012_institutional_activity`):** `institutional_activity_candidates`, `personal_institutional_activity_candidates` (isolated), `institutional_activity_evidence`, `institutional_activity_history`.
- **Events:** `institutional_activity.candidate_detected.v1`, `candidate_updated.v1`, `candidate_resolved.v1`, `evidence_recorded.v1` (plus isolated `personal.institutional_activity.*` streams).
- **Read-Only APIs:** `GET /api/v1/institutional-activity/candidates`, `/candidates/{candidate_id}`, `/instruments/{instrument_key}/summary`, `/detectors`, `/evidence`, `/health`.
