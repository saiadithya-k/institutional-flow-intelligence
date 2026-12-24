# Institutional Flow UI — Backend API & Schema Mapping (Reserved Design)

**Status:** Design Reserved — awaiting project owner's reference UI before building final visualization.

## 1. Available Backend Endpoints (`PermissionCode.FLOW_READ`)
- `GET /api/v1/market-flow/trades` (`page`, `page_size`, `provider_code`, `instrument_key`, `start_time`, `end_time`, `scope`)
- `GET /api/v1/market-flow/classification/summary`
- `GET /api/v1/market-flow/strength` (M2.3.4 buying/selling strength, activity intensity, evidence confidence, net directional bias)
- `GET /api/v1/market-flow/confirmation` (M2.3.5 multi-timeframe confirmation across `1m`, `5m`, `15m`, `1h`, `4h`, `1d`)
- `GET /api/v1/market-flow/aggregation` (M2.3.6 sector & market breadth)
- `GET /api/v1/market-flow/leaderboards` (`category`, `market`, `exchange`, `timeframe`, `top_n`, `page`, `page_size`)
- `GET /api/v1/market-flow/signals/active` & `/signals/health` (M2.3.8 active signals & alert lifecycle)
- `GET /api/v1/market-flow/institutional` (M2.3.3 `INSTITUTIONAL_ACTIVITY_CANDIDATE` detections + evidence)

## 2. Mapped Data Fields for Future Reference UI
- **Identity & Scope:** `provider_code`, `instrument_id`, `provider_instrument_key`, `market`, `exchange`, `timeframe`, `data_classification`, `scope`.
- **Flow Strength:** `buying_strength` (0–100), `selling_strength` (0–100), `activity_intensity` (0–100), `evidence_confidence` (0–100), `net_directional_bias` (-100..+100), `data_coverage` (0–100), `score_status`, `explanation`.
- **Confirmation:** `short_term`, `medium_term`, `long_term`, agreement/conflict flags.
- **Signals:** `id`, `category`, `direction`, `severity`, `lifecycle_status`, `evaluation_timestamp`, `triggering_metrics`, `explanation`.
- **Real-Time / Updates:** Request-driven TanStack Query polling or Redis-backed updates when live stream feeds are active.
