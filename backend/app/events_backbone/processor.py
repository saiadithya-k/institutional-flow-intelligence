"""Reliable 8-step event processor with bounded ExponentialBackoffPolicy and DLQ routing."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
import inspect
import logging
import time
from typing import Any

from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.entitlements.enums import DataPurpose
from app.entitlements.policy import (
    DataAccessDeniedError,
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.events_backbone.consumer_group import RedisStreamConsumerManager
from app.events_backbone.dead_letter_store import DeadLetterStore
from app.events_backbone.enums import (
    DeliveryErrorClass,
    DlqDisposition,
    EventProcessingState,
)
from app.events_backbone.envelope import (
    InvalidEnvelopeError,
    validate_and_parse_envelope,
)
from app.events_backbone.idempotency import (
    EventIdempotencyService,
    build_event_idempotency_key,
)
from app.events_backbone.schemas import (
    BackboneMetrics,
    DeadLetterRecordSchema,
    EventProcessingRecordSchema,
    RetryPolicyConfig,
    StandardEventEnvelope,
)

EventHandler = Callable[
    [StandardEventEnvelope],
    Awaitable[dict[str, Any]] | dict[str, Any],
]

logger = logging.getLogger(__name__)

MAX_DLQ_RECORDS = 10_000


class RetryableDeliveryError(Exception):
    """Transient infrastructure error eligible for bounded exponential backoff."""


class PermanentDeliveryError(Exception):
    """Non-retryable schema, entitlement, or business validation error."""


class ReliableEventProcessor:
    """Executes the strict 8-step reliable consumption & acknowledgement sequence."""

    def __init__(
        self,
        *,
        consumer_manager: RedisStreamConsumerManager,
        idempotency_service: EventIdempotencyService,
        policy_service: DataAccessPolicyService | None,
        retry_config: RetryPolicyConfig | None = None,
        processing_version: str = "2.4.2",
    ) -> None:
        self.consumer_manager = consumer_manager
        self.idempotency = idempotency_service
        self.policy_service = policy_service
        self.retry_config = retry_config or RetryPolicyConfig()
        self.backoff = ExponentialBackoffPolicy(self.retry_config.backoff)
        self.processing_version = processing_version
        self.dlq_records: list[DeadLetterRecordSchema] = []
        self.dead_letter_store: DeadLetterStore | None = None
        self.metrics = BackboneMetrics()
        self._ack_latency_sum: float = 0.0

    async def process_message(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        stream_id: str,
        raw_fields: dict[str, Any],
        handler: EventHandler,
        delivery_attempt: int = 1,
        acknowledge: bool = True,
    ) -> EventProcessingRecordSchema:
        """Process a single Redis Stream entry with durable idempotency & XACK-last.

        With `acknowledge=False` the caller must save the results and then call `acknowledge_batch`.
        """
        t0 = time.perf_counter()
        is_personal_stream = stream_name.startswith("ifi:personal:")

        # Step 2 & 3: Validate envelope & version
        try:
            env = validate_and_parse_envelope(raw_fields)
        except InvalidEnvelopeError as exc:
            return await self._send_to_dlq(
                stream_name=stream_name,
                group_name=group_name,
                consumer_name=consumer_name,
                stream_id=stream_id,
                raw_fields=raw_fields,
                envelope=None,
                error_class=DeliveryErrorClass.PERMANENT,
                reason=str(exc),
                attempts=delivery_attempt,
            )

        # Step 4: Validate entitlement & personal/shared isolation
        try:
            if env.provider_code:
                enforce_shared_pipeline_access(
                    self.policy_service,
                    env.provider_code,
                    purposes=[DataPurpose.ANALYTICS],
                    target_scope=env.access_scope,
                    target_is_shared_pipeline=not is_personal_stream,
                )
        except DataAccessDeniedError as exc:
            return await self._send_to_dlq(
                stream_name=stream_name,
                group_name=group_name,
                consumer_name=consumer_name,
                stream_id=stream_id,
                raw_fields=raw_fields,
                envelope=env,
                error_class=DeliveryErrorClass.PERMANENT,
                reason=f"Entitlement denied: {exc}",
                attempts=delivery_attempt,
            )

        # Step 5: Check idempotency under per-key lock
        idem_key = build_event_idempotency_key(
            event_id=env.event_id,
            consumer_group=group_name,
            processing_version=self.processing_version,
            business_id=env.idempotency_key,
        )
        lock = self.idempotency.get_lock(idem_key)
        async with lock:
            completed = self.idempotency.get_completed(idem_key)
            if completed is not None:
                self.metrics.idempotent_duplicates_skipped += 1
                # Safe XACK on redelivery without re-executing business handler
                try:
                    await self.consumer_manager.acknowledge(
                        stream_name=stream_name,
                        group_name=group_name,
                        stream_id=stream_id,
                        consumer_name=consumer_name,
                    )
                    completed = completed.model_copy(
                        update={
                            "state": EventProcessingState.ACKNOWLEDGED,
                            "acknowledged_at": datetime.now(timezone.utc),
                        }
                    )
                    self.idempotency.put_record(completed)
                except Exception:
                    pass
                return completed

            # Step 6 & 7: Execute handler and persist durable state BEFORE XACK
            try:
                res = handler(env)
                if inspect.isawaitable(res):
                    res = await res
                now_ts = datetime.now(timezone.utc)
                rec = EventProcessingRecordSchema(
                    event_id=env.event_id,
                    stream_id=stream_id,
                    stream_name=stream_name,
                    consumer_group=group_name,
                    consumer_name=consumer_name,
                    processing_version=self.processing_version,
                    idempotency_key=idem_key,
                    state=EventProcessingState.PROCESSED,
                    delivery_count=delivery_attempt,
                    processed_at=now_ts,
                    result_summary=dict(res or {}),
                    data_classification=env.data_classification,
                    access_scope=env.access_scope,
                )
                self.idempotency.put_record(rec)
                self.metrics.messages_processed += 1
                self.metrics.last_successful_processing = now_ts
                if is_personal_stream:
                    self.metrics.personal_events_isolated += 1
            except RetryableDeliveryError as exc:
                if delivery_attempt < self.retry_config.max_attempts and self.backoff.can_retry(delivery_attempt):
                    delay = self.backoff.compute_delay(delivery_attempt, apply_jitter=False)
                    now_ts = datetime.now(timezone.utc)
                    rec = EventProcessingRecordSchema(
                        event_id=env.event_id,
                        stream_id=stream_id,
                        stream_name=stream_name,
                        consumer_group=group_name,
                        consumer_name=consumer_name,
                        processing_version=self.processing_version,
                        idempotency_key=idem_key,
                        state=EventProcessingState.RETRY_PENDING,
                        delivery_count=delivery_attempt,
                        error_class=DeliveryErrorClass.RETRYABLE,
                        failure_reason=str(exc),
                        next_retry_at=now_ts + timedelta(seconds=delay),
                        data_classification=env.data_classification,
                        access_scope=env.access_scope,
                    )
                    self.idempotency.put_record(rec)
                    self.metrics.retry_scheduled_count += 1
                    return rec
                return await self._send_to_dlq(
                    stream_name=stream_name,
                    group_name=group_name,
                    consumer_name=consumer_name,
                    stream_id=stream_id,
                    raw_fields=raw_fields,
                    envelope=env,
                    error_class=DeliveryErrorClass.RETRYABLE,
                    reason=f"Retry exhaustion after {delivery_attempt} attempt(s): {exc}",
                    attempts=delivery_attempt,
                )
            except (PermanentDeliveryError, ValueError, Exception) as exc:
                return await self._send_to_dlq(
                    stream_name=stream_name,
                    group_name=group_name,
                    consumer_name=consumer_name,
                    stream_id=stream_id,
                    raw_fields=raw_fields,
                    envelope=env,
                    error_class=DeliveryErrorClass.PERMANENT,
                    reason=str(exc),
                    attempts=delivery_attempt,
                )

            if not acknowledge:
                return rec

            # Step 8: Explicit XACK only after durable processing & persistence
            try:
                await self.consumer_manager.acknowledge(
                    stream_name=stream_name,
                    group_name=group_name,
                    stream_id=stream_id,
                    consumer_name=consumer_name,
                )
                ack_ts = datetime.now(timezone.utc)
                rec = rec.model_copy(
                    update={
                        "state": EventProcessingState.ACKNOWLEDGED,
                        "acknowledged_at": ack_ts,
                    }
                )
                self.idempotency.put_record(rec)
                self.metrics.messages_acknowledged += 1
                ack_ms = (time.perf_counter() - t0) * 1000.0
                self._ack_latency_sum += ack_ms
                self.metrics.avg_ack_latency_ms = round(
                    self._ack_latency_sum / self.metrics.messages_acknowledged, 4
                )
            except Exception:
                # DB persistence already succeeded (state=PROCESSED); redelivery will hit idempotency
                pass
            return rec

    async def acknowledge_batch(
        self, records: list[EventProcessingRecordSchema]
    ) -> list[EventProcessingRecordSchema]:
        """XACK records processed with `acknowledge=False`, after their results are saved."""
        waiting = [r for r in records if r.state == EventProcessingState.PROCESSED]
        if not waiting:
            return records
        first = waiting[0]
        try:
            await self.consumer_manager.acknowledge(
                stream_name=first.stream_name,
                group_name=first.consumer_group,
                stream_id=[r.stream_id for r in waiting],
                consumer_name=first.consumer_name,
            )
        except Exception:
            return records  # The results are saved; redelivery will find them already processed.
        now_ts = datetime.now(timezone.utc)
        self.metrics.messages_acknowledged += len(waiting)
        out: list[EventProcessingRecordSchema] = []
        for rec in records:
            if rec.state == EventProcessingState.PROCESSED:
                rec = rec.model_copy(
                    update={"state": EventProcessingState.ACKNOWLEDGED, "acknowledged_at": now_ts}
                )
                self.idempotency.put_record(rec)
            out.append(rec)
        return out

    async def _send_to_dlq(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        stream_id: str,
        raw_fields: dict[str, Any],
        envelope: StandardEventEnvelope | None,
        error_class: DeliveryErrorClass,
        reason: str,
        attempts: int,
    ) -> EventProcessingRecordSchema:
        now_ts = datetime.now(timezone.utc)
        ev_id = envelope.event_id if envelope else str(raw_fields.get("event_id") or stream_id)
        dlq = DeadLetterRecordSchema(
            event_id=ev_id,
            stream_id=stream_id,
            stream_name=stream_name,
            consumer_group=group_name,
            event_type=envelope.event_type if envelope else str(raw_fields.get("event_type") or "UNKNOWN"),
            event_version=envelope.event_version if envelope else str(raw_fields.get("event_version") or "UNKNOWN"),
            correlation_id=envelope.correlation_id if envelope else str(raw_fields.get("correlation_id") or ev_id),
            causation_id=envelope.causation_id if envelope else None,
            provider_code=envelope.provider_code if envelope else raw_fields.get("provider_code"),
            processing_version=self.processing_version,
            failure_category=error_class,
            failure_reason=reason,
            delivery_attempts=attempts,
            first_failed_at=now_ts,
            final_failed_at=now_ts,
            data_classification=envelope.data_classification if envelope else (
                "PERSONAL_RESTRICTED" if stream_name.startswith("ifi:personal:") else "LICENSED_RESTRICTED"
            ),
            access_scope=envelope.access_scope if envelope else (
                "PERSONAL" if stream_name.startswith("ifi:personal:") else "TEAM"
            ),
            original_envelope=dict(raw_fields),
        )
        self.dlq_records.append(dlq)
        if self.dead_letter_store is not None:
            await self.dead_letter_store.save(dlq)
        if len(self.dlq_records) > MAX_DLQ_RECORDS:
            # Drop a record that is already dealt with. If there is none, the oldest one goes.
            drop = next(
                (i for i, d in enumerate(self.dlq_records) if d.disposition != DlqDisposition.PENDING_REVIEW), 0
            )
            lost = self.dlq_records.pop(drop)
            if self.dead_letter_store is not None:
                await self.dead_letter_store.forget(lost)
            if lost.disposition == DlqDisposition.PENDING_REVIEW:
                logger.warning("Dead-letter list is full; event %s can no longer be replayed.", lost.event_id)
        self.metrics.dlq_count += 1

        # Also publish to isolated Redis DLQ stream if Redis is available
        dlq_stream = (
            f"ifi:personal:dlq:{stream_name}"
            if stream_name.startswith("ifi:personal:")
            else f"ifi:dlq:{stream_name}"
        )
        try:
            await self.consumer_manager.redis.xadd(
                dlq_stream,
                {
                    "dlq_id": str(dlq.dlq_id),
                    "event_id": dlq.event_id,
                    "original_stream": stream_name,
                    "failure_reason": reason[:500],
                },
            )
            await self.consumer_manager.acknowledge(
                stream_name=stream_name,
                group_name=group_name,
                stream_id=stream_id,
                consumer_name=consumer_name,
            )
        except Exception:
            pass

        rec = EventProcessingRecordSchema(
            event_id=ev_id,
            stream_id=stream_id,
            stream_name=stream_name,
            consumer_group=group_name,
            consumer_name=consumer_name,
            processing_version=self.processing_version,
            idempotency_key=build_event_idempotency_key(
                event_id=ev_id,
                consumer_group=group_name,
                processing_version=self.processing_version,
            ),
            state=EventProcessingState.DEAD_LETTERED,
            delivery_count=attempts,
            error_class=error_class,
            failure_reason=reason,
            data_classification=dlq.data_classification,
            access_scope=dlq.access_scope,
        )
        self.idempotency.put_record(rec)
        return rec
