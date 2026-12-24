# M2.3.8 — Institutional Flow Signal & Alert Engine

**Calculation Version:** `2.3.8`  
**Status:** Implemented & Accepted  

> **Important Semantic Boundary:** Signals are deterministic analytical observations derived from M2.3.4–M2.3.7 outputs. They are **not** trade instructions, institutional identity claims, or price predictions.

---

## 1. Architecture

Package: `backend/app/market_data/signals/`

- `enums.py`: `SignalCategory` (25 categories: 13 company, 6 sector, 6 market), `SignalDirection`, `SignalSeverity` (`INFO`, `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), `SignalLifecycleStatus` (`DETECTED`, `ACTIVE`, `STRENGTHENING`, `WEAKENING`, `ACKNOWLEDGED`, `RESOLVED`, `INVALIDATED`, `EXPIRED`), `NotificationStatus`.
- `rules.py`: `SignalRuleRegistry` with versioned `SignalRuleDefinition` defaults and quality floor protection (`min_evidence_confidence >= 25.0` for directional rules).
- `severity.py`: `compute_signal_severity` — combines strength, confidence, coverage, confirmation, and persistence (`CRITICAL` never assigned from raw score alone).
- `deduplication.py`: `compute_signal_fingerprint` and `AlertDeduplicationAndCooldown` (cooldown suppression with auditable `AlertDeliveryRecord`; critical invalidations never suppressed).
- `lifecycle.py`: `SignalLifecycleManager` — deduplicated active updates, explicit reactivation after resolution/expiration, immediate invalidation on stale/invalid/unsupported inputs, acknowledgement, and resolution.
- `explanations.py`, `engine.py`, `models.py`, `service.py`: Deterministic explanations, isolated DB persistence (`market_flow_signals`, `market_flow_signal_history`, `market_flow_signal_rules`, `market_flow_alert_delivery_log`, `personal_flow_signals`, `personal_flow_signal_history`), and fail-closed `DataAccessPolicyService` + Redis Streams publishing.

---

## 2. APIs & Events

- **Alembic Migration:** `0017_flow_signals`.
- **Redis Events:** `market_flow.signal_detected.v1`, `market_flow.signal_updated.v1`, `market_flow.signal_escalated.v1`, `market_flow.signal_acknowledged.v1`, `market_flow.signal_resolved.v1`, `market_flow.signal_invalidated.v1`, `market_flow.signal_expired.v1` (and `personal.*` equivalents on `ifi:personal:*`).
- **API Endpoints:**
  - `GET /api/v1/market-flow/signals/health`
  - `GET /api/v1/market-flow/signals`
  - `GET /api/v1/market-flow/signals/active`
  - `GET /api/v1/market-flow/signals/summary`
  - `GET /api/v1/market-flow/signals/rules`
  - `GET /api/v1/market-flow/signals/{signal_id}`
  - `GET /api/v1/market-flow/signals/{signal_id}/history`
  - `POST /api/v1/market-flow/signals/{signal_id}/acknowledge`
  - `POST /api/v1/market-flow/signals/{signal_id}/resolve`

---

## 3. Known Limitations

- Internal stream/delivery-log abstraction only; external notification channels (email, SMS, Telegram, Discord, etc.) are intentionally not connected.
- `UPSTOX` remains excluded (`UNSUPPORTED_PROVIDER`) from execution-flow signal generation.
