# Institutional Activity Surveillance — API & WebSocket Mapping

All endpoints sit under `/api/v1` and require authentication + existing RBAC permissions (`PermissionCode.FLOW_READ` for reads; `PermissionCode.FLOW_READ` / user-scoped write or `ALERT_MANAGE` — specifically using existing `PermissionCode` values without altering RBAC tables unless seeded safely, with strict `owner_user_id` enforcement + `allow_all=principal.is_super_admin`).

Let's inspect/confirm exact permission codes used:
- Existing `PermissionCode.FLOW_READ` (`"flow:read"`) is held by all authenticated viewers/analysts/traders/admins (`seed_rbac`), and `PermissionCode.PAPER_CREATE` / `BACKTESTING_CREATE` are domain-specific. For user-scoped watchlist/alert/preference mutations, authenticating via `get_current_user` + `require_permission(PermissionCode.FLOW_READ)` combined with strict `owner_user_id == principal.user_id` checks preserves compatibility with existing seeded RBAC roles (`VIEWER` cannot mutate shared resources; authenticated users can manage their own personal watchlists, read/ack/dismiss their own alerts, and save their own preferences, while shared watchlist mutations require `ADMIN` or `SUPER_ADMIN` role).

---

## 1. Surveillance Endpoints (`/api/v1/surveillance`)

| Method | Path | Description | Auth / Scope |
|---|---|---|---|
| `GET` | `/api/v1/surveillance/status` | Engine health, monitored universe count, priority watchlist count, active buy/sell/validating/resolved alert counts, last cycle timestamp, provider coverage summary | `FLOW_READ` + user-scoped counts |
| `GET` | `/api/v1/surveillance/universe` | Paginated, filterable stock-level surveillance states (`market`, `exchange`, `direction`, `watchlist_only`, `search`, `page`, `page_size`) | `FLOW_READ` + `TEAM`/`PERSONAL` scope filter |
| `POST` | `/api/v1/surveillance/cycle` | Trigger an idempotent surveillance evaluation cycle (useful for on-demand refresh & integration tests) | `FLOW_READ` + user scope |
| `GET` | `/api/v1/surveillance/feed` | Chronological Live Surveillance Feed (`ALL`, `BUY`, `SELL`, `MTF`, `PERSISTENT`, `RESOLVED`, `WATCHLIST`, `limit`) | `FLOW_READ` + user isolation |
| `GET` | `/api/v1/surveillance/stocks/{instrument_key:path}` | Stock Investigation payload: identity, exchange, direction, buying/selling scores, intensity, confidence, 7 detector contributions, timeframe confirmations, provenance, alert history | `FLOW_READ` + `DataAccessPolicyService` |
| `GET` | `/api/v1/surveillance/watchlists` | List user's personal watchlists and authorized shared watchlists + monitored items enriched with latest surveillance scores | `FLOW_READ` + `owner_user_id` |
| `POST` | `/api/v1/surveillance/watchlists` | Create a watchlist (`PERSONAL` for caller; `SHARED` restricted to admin/super_admin) | `FLOW_READ` + role check for `SHARED` |
| `POST` | `/api/v1/surveillance/watchlists/{watchlist_id}/items` | Add stock (`symbol`, `exchange`, `market`, `instrument_key`, `priority_level`) idempotently | Owner / Admin for shared |
| `DELETE` | `/api/v1/surveillance/watchlists/{watchlist_id}/items/{item_id}` | Remove stock from priority watchlist cleanly without deleting universe state | Owner / Admin for shared |
| `GET` | `/api/v1/surveillance/preferences` | Get caller's persistent `SurveillancePreference` (auto-creates defaults if absent) | `FLOW_READ` + `owner_user_id` |
| `PUT` | `/api/v1/surveillance/preferences` | Update caller's alert & priority monitoring thresholds | `FLOW_READ` + `owner_user_id` |
| `WS` | `/api/v1/surveillance/ws` | Real-time in-app alert & feed push (`token` query/header auth, heartbeat ping/pong, user-scoped delivery, sequence IDs for dedup) | JWT (`AUTH_ENABLED=true`) or local owner (`AUTH_ENABLED=false`) |

---

## 2. In-App Alert Endpoints (`/api/v1/alerts`)

| Method | Path | Description | Auth / Scope |
|---|---|---|---|
| `GET` | `/api/v1/alerts` | List alerts with filters (`state`, `direction`, `unread_only`, `watchlist_only`, `category`, `severity`, `symbol`, `page`, `page_size`) | `FLOW_READ` + `owner_user_id` isolation |
| `GET` | `/api/v1/alerts/active` | Fast filter for `DETECTED`, `VALIDATING`, `CONFIRMED`, `ACTIVE` alerts | `FLOW_READ` + `owner_user_id` isolation |
| `GET` | `/api/v1/alerts/stats` | Counts by lifecycle state, direction (`BUY`/`SELL`), unread count, watchlist alert count | `FLOW_READ` + `owner_user_id` isolation |
| `GET` | `/api/v1/alerts/policies` | List alert policy rules (system defaults + user custom overrides) | `FLOW_READ` + `owner_user_id` |
| `PUT` | `/api/v1/alerts/policies/{policy_id}` | Update configurable threshold/cooldown/enabled state on owned or admin policy | Owner / Admin |
| `GET` | `/api/v1/alerts/{alert_id}` | Detailed explainability payload for inspection drawer | `FLOW_READ` + `owner_user_id` |
| `GET` | `/api/v1/alerts/{alert_id}/history` | Immutable lifecycle state transition audit history | `FLOW_READ` + `owner_user_id` |
| `POST` | `/api/v1/alerts/{alert_id}/read` | Mark alert as read (`is_read = true`) | Owner |
| `POST` | `/api/v1/alerts/{alert_id}/acknowledge` | Acknowledge alert (records actor, timestamp, optional note) | Owner |
| `POST` | `/api/v1/alerts/{alert_id}/dismiss` | Transition alert -> `DISMISSED` with audit history entry | Owner |
| `POST` | `/api/v1/alerts/{alert_id}/resolve` | Transition alert -> `RESOLVED` with audit history entry | Owner |

---

## 3. Alert Explainability JSON Contract

Matches Phase 4 Master Prompt & platform Pydantic conventions:

```json
{
  "alert_id": "uuid",
  "symbol": "HDFCBANK",
  "exchange": "NSE",
  "market": "INDIA",
  "instrument_key": "NSE:HDFCBANK",
  "direction": "BUY",
  "category": "UNUSUAL_BUYING_ACTIVITY",
  "severity": "HIGH",
  "activity_score": 78.4,
  "buying_score": 78.4,
  "selling_score": 18.2,
  "evidence_confidence": 72.0,
  "activity_intensity": 81.5,
  "watchlist_priority": true,
  "detector_contributions": [
    {
      "detector_name": "volume_anomaly",
      "status": "TRIGGERED",
      "direction": "BUY",
      "confidence_score": 79.0,
      "observed_metric": 3.4,
      "baseline_metric": 1.0,
      "reason_codes": ["VOLUME_SURGE_3_4X"]
    }
  ],
  "timeframe_confirmations": [
    {
      "timeframe": "5m",
      "direction": "BUY",
      "buying_strength": 78.4,
      "selling_strength": 18.2,
      "confirmed": true
    }
  ],
  "data_provenance": {
    "kind": "INFERRED_ACTIVITY",
    "provider_code": "UPSTOX",
    "data_classification": "LICENSED_RESTRICTED",
    "verified_execution": false,
    "inferred_activity": true,
    "delayed": false,
    "synthetic": false,
    "unavailable": false,
    "note": "Inferred from multi-detector volume/flow metrics; not confirmation of an identifiable institution."
  },
  "triggering_detector": "volume_anomaly",
  "policy_version": "1.0.0",
  "activation_reason": "Sustained buying flow score 78.4 >= threshold 65.0 with 2 detectors active.",
  "resolution_reason": null,
  "is_read": false,
  "acknowledged_at": null,
  "first_detected_at": "2026-12-15T10:05:00Z",
  "last_updated_at": "2026-12-15T10:10:00Z",
  "lifecycle_state": "ACTIVE"
}
```
