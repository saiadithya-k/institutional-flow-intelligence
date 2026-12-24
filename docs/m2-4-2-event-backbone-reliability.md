# M2.4.2 — Persistent Event Backbone & Delivery Reliability

**Processing Version:** `2.4.2`  
**Status:** Implemented & Accepted  

> **Delivery Semantics:** Redis Streams provides **at-least-once** delivery. M2.4.2 achieves effective business idempotency via durable DB-backed `EventIdempotencyService`, per-key concurrency locks, and strict `XACK`-after-persistence ordering.

---

## 1. Architecture

Package: `backend/app/events_backbone/`

- `enums.py`: `EventProcessingState` (`RECEIVED`, `PROCESSING`, `PROCESSED`, `ACKNOWLEDGED`, `RETRY_PENDING`, `DEAD_LETTERED`, `REPLAYED`), `DeliveryErrorClass` (`RETRYABLE`, `PERMANENT`), `DlqDisposition` (`PENDING_REVIEW`, `REPLAYED`, `DISCARDED`).
- `envelope.py`: `StandardEventEnvelope` + `validate_and_parse_envelope` (validates major version `1.x`, rejects unsupported versions or malformed JSON, preserves backwards compatibility with `AgentEvent`).
- `consumer_group.py`: `RedisStreamConsumerManager` — idempotent `XGROUP CREATE ... MKSTREAM` (`BUSYGROUP` safe), `XREADGROUP`, `XACK` after persistence, `XPENDING`, `XAUTOCLAIM` with `min_idle_ms` active-consumer protection, and `safe_trim_stream` (refuses to trim when pending messages exist).
- `idempotency.py`: `EventIdempotencyService` with `evt:{event_id}:{consumer_group}:{processing_version}:{business_id}` and per-key `asyncio.Lock`.
- `processor.py`: `ReliableEventProcessor` — 8-step sequence reusing `ExponentialBackoffPolicy`, fail-closed `DataAccessPolicyService` checks, bounded retries, and durable DLQ routing (`ifi:dlq:*` / `ifi:personal:dlq:*`).
- `dlq_replay.py`: `DeadLetterAndReplayService` — controlled replay with `dry_run`, schema validation, current entitlement re-check (blocks revoked providers), idempotency re-check, and explicit discard with audit trail.
- `models.py` & `service.py`: `EventProcessingRecord`, `PersonalEventProcessingRecord`, `EventDeliveryAttempt`, `EventDeadLetter`, `PersonalEventDeadLetter`, `EventReplayHistory`, `ConsumerGroupRegistry`, and `EventBackboneService`.

---

## 2. Persistence, Retention, & APIs

- **Alembic Migration:** `0019_event_backbone`.
- **Redis vs. DB Persistence:** Redis Streams retains live/pending messages in AOF/RDB-backed memory (never trimmed while pending); PostgreSQL retains durable processing records, delivery attempts, DLQ envelopes, and replay history.
- **APIs:**
  - `GET /api/v1/system/events/health`
  - `GET /api/v1/system/events/streams`
  - `GET /api/v1/system/events/consumers`
  - `GET /api/v1/system/events/pending`
  - `GET /api/v1/system/events/dead-letters`
  - `GET /api/v1/system/events/dead-letters/{dlq_id}`
  - `GET /api/v1/system/events/deliveries/{event_id}`
  - `POST /api/v1/system/events/dead-letters/{dlq_id}/replay`
  - `POST /api/v1/system/events/dead-letters/{dlq_id}/discard`
