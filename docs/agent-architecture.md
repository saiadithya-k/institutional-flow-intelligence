# Institutional Flow Intelligence — Multi-Agent Architecture

This document defines the multi-agent architecture for **Institutional Flow Intelligence (IFI)**.  
In **Milestone 1**, only the reusable foundation in `backend/app/agent_framework/` and the reserved namespace in `backend/app/agents/` are implemented. Individual agent algorithms will be added in subsequent milestones.

---

## 1. Agent Responsibilities (13 Reserved Agents)

| # | Agent Role | Enum (`AgentRole`) | Planned Responsibility |
| --- | --- | --- | --- |
| 1 | Supervisor Agent | `supervisor` | Coordinates system-wide mode, agent health supervision, and safe degraded transitions. |
| 2 | Market Data Agent | `market_data` | Ingests raw trades, quotes, and bars from future market data adapters and emits `market.trade.received`. |
| 3 | Data Quality Agent | `data_quality` | Validates schema, monotonicity, freshness, and outliers; emits `market.data.validated` or `market.data.rejected`. |
| 4 | Provider Health Agent | `provider_health` | Monitors feed heartbeats, latency, and disconnects; emits `market.provider.disconnected` / `market.provider.reconnected`. |
| 5 | Institutional Flow Agent | `institutional_flow` | Analyzes validated order flow for institutional footprints; emits `institutional.signal.generated` and `ranking.updated`. |
| 6 | Market Regime Agent | `market_regime` | Classifies volatility, liquidity, and structural market regimes for downstream conditioning. |
| 7 | Price Prediction Agent | `price_prediction` | Generates calibrated return/volatility forecasts from validated features. |
| 8 | Reinforcement Learning Agent | `reinforcement_learning` | Proposes candidate actions; **every action must pass independent Risk Management validation**. |
| 9 | Risk Management Agent | `risk_management` | Enforces position, drawdown, exposure, and data-freshness invariants before any paper execution. |
| 10 | Paper Execution Agent | `paper_execution` | Simulates order execution strictly in paper-trading mode (`live_trading_allowed=False`). |
| 11 | Backtesting Agent | `backtesting` | Executes historical event-replay simulations using TimescaleDB data. |
| 12 | Model Monitoring Agent | `model_monitoring` | Tracks prediction calibration, feature drift, and performance decay without auto-mutating production models. |
| 13 | Recovery and Diagnostics Agent | `recovery_diagnostics` | Consumes `agent.error.detected`, categorizes failures, tracks recovery attempts, and requests human approval for sensitive changes. |

---

## 2. Communication Flow (Redis Streams)

Agents communicate asynchronously via **Redis Streams** using consumer groups (`XADD`, `XREADGROUP`, `XACK`) so that:

- Producers and consumers remain decoupled.
- Multiple workers can scale horizontally within a consumer group.
- Unacknowledged or failed messages can be inspected, retried with exponential backoff, or routed to a Dead-Letter Queue (DLQ).

```text
[Market Data Agent]
   │  market.trade.received (ifi:stream:market.raw)
   ▼
[Data Quality Agent] ──(invalid/stale)──▶ market.data.rejected (ifi:stream:market.rejected)
   │  market.data.validated (ifi:stream:market.validated)
   ▼
[Institutional Flow / Regime / Prediction / RL Agents]
   │  institutional.signal.generated / ranking.updated
   ▼
[Risk Management Agent]  (mandatory independent validation gate)
   │  approved paper order intent
   ▼
[Paper Execution Agent]  (paper-only; live trading disabled)
```

---

## 3. Versioned Event Contracts

All events use the `AgentEvent` envelope (`backend/app/agent_framework/events.py`) with:

- `event_id`: Unique UUID string.
- `event_type`: Canonical `EventType` value.
- `schema_version`: Semantic version (`MAJOR.MINOR.PATCH`, default `"1.0.0"`).
- `timestamp`: UTC ISO-8601 timestamp.
- `correlation_id`: End-to-end trace ID across agent hops.
- `source_agent_id`: Originating agent identifier.
- `idempotency_key`: Deduplication key (defaults to `event_id`).
- `payload`: Event-specific JSON payload.

### Reserved Event Types & Streams

| Event Type | Redis Stream |
| --- | --- |
| `market.trade.received` | `ifi:stream:market.raw` |
| `market.data.validated` | `ifi:stream:market.validated` |
| `market.data.rejected` | `ifi:stream:market.rejected` |
| `market.provider.disconnected` | `ifi:stream:provider.status` |
| `market.provider.reconnected` | `ifi:stream:provider.status` |
| `institutional.signal.generated` | `ifi:stream:signals.institutional` |
| `ranking.updated` | `ifi:stream:rankings` |
| `agent.health.changed` | `ifi:stream:agent.health` |
| `agent.error.detected` | `ifi:stream:agent.errors` |
| `agent.recovery.completed` | `ifi:stream:agent.recovery` |

---

## 4. Error Handling & Reliability

Defined in `backend/app/agent_framework/reliability.py`:

- **Error Categorization:** `TRANSIENT`, `DATA_QUALITY`, `CONNECTIVITY`, `CONFIGURATION`, `SAFETY_VIOLATION`, `INTERNAL` with `LOW` / `MEDIUM` / `HIGH` / `CRITICAL` severity.
- **Error Registry (`ErrorRegistry`):** Centralized tracking of structured `ErrorRecord` entries and resolution state.
- **Exponential Backoff (`ExponentialBackoffPolicy`):** Capped exponential retry delays with configurable jitter.
- **Circuit Breakers (`CircuitBreaker`):** `CLOSED` → `OPEN` → `HALF_OPEN` state machine to isolate failing external calls or runaway loops.
- **Dead-Letter Queue (`DeadLetterQueue`):** Captures `DeadLetterRecord` envelopes after retry exhaustion for inspection or replay.
- **Idempotency (`IdempotencyStore`):** Prevents duplicate side effects when re-delivering or replaying events.
- **Event Replay (`EventReplayService`):** Controlled stream/DLQ replay scoped by stream name, ID range, and `correlation_id`.

---

## 5. Recovery Procedures & Human Approval

- `RecoveryStrategy` evaluates an `ErrorRecord` alongside prior `RecoveryAttempt` history and returns a `RecoveryDecision`.
- **Safe Degraded Mode:** On non-fatal failures, agents call `enter_degraded_mode()` (`AgentState.DEGRADED`, `HealthStatus.DEGRADED`), halting risky downstream actions rather than failing silently.
- **Human Approval Gate:** Any `RecoveryDecision` with `requires_human_approval=True` or `modifies_trading_model=True` **cannot auto-execute** (`can_auto_execute()` returns `False`) until a `HumanApprovalRequest` is explicitly approved.
- Production models and trading algorithms are never automatically modified.

---

## 6. Agent Lifecycle

```text
CREATED ──▶ INITIALIZING ──▶ RUNNING ◀──▶ PAUSED
                 │              │
                 ▼              ├──▶ DEGRADED (safe fallback)
               FAILED           │
                                ▼
                            STOPPING ──▶ STOPPED
```

`AgentRegistry` tracks active agents by `agent_id` and `AgentRole`, while `AgentLifecycleManager` coordinates `initialize_all()`, `start_all()`, `stop_all()` (in reverse order), and `health_summary()`.

---

## 7. Safety Architecture

Enforced via `AgentSafetyPolicy` (`backend/app/agent_framework/config.py`) and `AuditLogger` (`backend/app/agent_framework/audit.py`):

1. **Paper-Only Execution:** `paper_trading_only=True` and `live_trading_allowed=False` are strictly validated invariants.
2. **Independent Risk Gate:** `require_risk_validation_for_rl=True` ensures RL actions cannot reach execution without Risk Management approval.
3. **Data Freshness & Validity:** `reject_stale_or_invalid_data=True` prevents stale or malformed data from influencing signals or orders.
4. **Full Auditability:** Every lifecycle transition, degraded-mode switch, safety decision, and recovery action emits an immutable `AuditRecord`.

---

## 8. Future Implementation Milestones

- **Milestone 2:** Market Data, Data Quality, and Provider Health agents + TimescaleDB hypertables + Redis Streams transport adapter.
- **Milestone 3:** Institutional Flow and Market Regime agents + ranking API/WebSocket streaming.
- **Milestone 4:** Price Prediction, Backtesting, and Model Monitoring agents.
- **Milestone 5:** Reinforcement Learning, Risk Management, and Paper Execution agents.
- **Milestone 6:** Supervisor and Recovery/Diagnostics automation + UI dashboard integration.

