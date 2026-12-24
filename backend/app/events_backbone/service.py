"""Unified EventBackboneService coordinating Redis Streams, DB auditability, and DLQ replay."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.entitlements.enums import DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.events_backbone.consumer_group import RedisStreamConsumerManager
from app.events_backbone.dead_letter_store import DeadLetterStore
from app.events_backbone.dlq_replay import DeadLetterAndReplayService
from app.events_backbone.enums import EventProcessingState
from app.events_backbone.idempotency import EventIdempotencyService
from app.events_backbone.models import (
    EventDeadLetter,
    EventDeliveryAttempt,
    EventProcessingRecord,
    EventReplayHistory,
    PersonalEventDeadLetter,
    PersonalEventProcessingRecord,
)
from app.events_backbone.processor import MAX_DLQ_RECORDS, EventHandler, ReliableEventProcessor
from app.events_backbone.schemas import (
    BackboneMetrics,
    DeadLetterRecordSchema,
    EventProcessingRecordSchema,
    ReplayRequest,
    ReplayResult,
    RetryPolicyConfig,
    StandardEventEnvelope,
)

SaveBatch = Callable[[], Awaitable[Any]]


class EventBackboneService:
    """High-level persistent event backbone service."""

    def __init__(
        self,
        *,
        redis_client: Any,
        policy_service: DataAccessPolicyService | None,
        session: AsyncSession | None = None,
        retry_config: RetryPolicyConfig | None = None,
    ) -> None:
        self.redis = redis_client
        self.policy_service = policy_service
        self.session = session
        self.consumer_manager = RedisStreamConsumerManager(redis_client)
        self.idempotency = EventIdempotencyService()
        self.processor = ReliableEventProcessor(
            consumer_manager=self.consumer_manager,
            idempotency_service=self.idempotency,
            policy_service=policy_service,
            retry_config=retry_config,
        )
        self.dlq_service = DeadLetterAndReplayService(
            processor=self.processor,
            policy_service=policy_service,
        )
        self.known_streams: set[str] = set()

    async def publish(self, *, stream_name: str, envelope: StandardEventEnvelope) -> str:
        is_personal = stream_name.startswith("ifi:personal:")
        if envelope.provider_code:
            enforce_shared_pipeline_access(
                self.policy_service,
                envelope.provider_code,
                purposes=[DataPurpose.ANALYTICS],
                target_scope=envelope.access_scope,
                target_is_shared_pipeline=not is_personal,
            )
        sid = await self.consumer_manager.publish(stream_name=stream_name, envelope=envelope)
        self.known_streams.add(stream_name)
        self.processor.metrics.messages_published += 1
        return sid

    async def consume_and_process(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        handler: EventHandler,
        count: int = 10,
        block_ms: int = 50,
        save_batch: SaveBatch | None = None,
    ) -> list[EventProcessingRecordSchema]:
        """Read and process new messages.

        With `save_batch`, messages are acknowledged together after it succeeds. If it raises, none
        are acknowledged, so Redis delivers them again.
        """
        await self.consumer_manager.ensure_consumer_group(
            stream_name=stream_name,
            group_name=group_name,
        )
        self.known_streams.add(stream_name)
        msgs = await self.consumer_manager.read_batch(
            stream_name=stream_name,
            group_name=group_name,
            consumer_name=consumer_name,
            count=count,
            block_ms=block_ms,
        )
        results: list[EventProcessingRecordSchema] = []
        for stream_id, raw_fields in msgs:
            rec = await self.processor.process_message(
                stream_name=stream_name,
                group_name=group_name,
                consumer_name=consumer_name,
                stream_id=stream_id,
                raw_fields=raw_fields,
                handler=handler,
                acknowledge=save_batch is None,
            )
            if self.session is not None:
                await self._persist_processing_record(rec)
            results.append(rec)
            await asyncio.sleep(0)  # Let API requests run during a long batch.
        if save_batch is not None and results:
            await save_batch()
            results = await self.processor.acknowledge_batch(results)
        return results

    async def recover_pending(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        handler: EventHandler,
        min_idle_ms: int = 5000,
        count: int = 10,
        save_batch: SaveBatch | None = None,
    ) -> list[EventProcessingRecordSchema]:
        claimed = await self.consumer_manager.claim_abandoned_pending(
            stream_name=stream_name,
            group_name=group_name,
            consumer_name=consumer_name,
            min_idle_ms=min_idle_ms,
            count=count,
        )
        self.processor.metrics.pending_messages_claimed += len(claimed)
        results: list[EventProcessingRecordSchema] = []
        for stream_id, raw_fields in claimed:
            rec = await self.processor.process_message(
                stream_name=stream_name,
                group_name=group_name,
                consumer_name=consumer_name,
                stream_id=stream_id,
                raw_fields=raw_fields,
                handler=handler,
                delivery_attempt=2,
                acknowledge=save_batch is None,
            )
            if self.session is not None:
                await self._persist_processing_record(rec)
            results.append(rec)
        if save_batch is not None and results:
            await save_batch()
            results = await self.processor.acknowledge_batch(results)
        return results

    async def use_dead_letter_store(self, store: DeadLetterStore) -> int:
        """Save failed events from now on, and load those still waiting from before a restart."""
        self.processor.dead_letter_store = store
        known = {d.dlq_id for d in self.processor.dlq_records}
        saved = [d for d in await store.load(MAX_DLQ_RECORDS) if d.dlq_id not in known]
        self.processor.dlq_records[:0] = saved
        return len(saved)

    async def _save_decision(self, dlq_id: UUID) -> None:
        store = self.processor.dead_letter_store
        record = self.dlq_service.get_dlq(dlq_id, include_personal=True)
        if store is not None and record is not None:
            await store.save(record)

    async def discard_dlq(
        self, *, dlq_id: UUID, operator: str, reason: str, include_personal: bool = False
    ) -> DeadLetterRecordSchema:
        record = self.dlq_service.discard(
            dlq_id=dlq_id, operator=operator, reason=reason, include_personal=include_personal
        )
        await self._save_decision(dlq_id)
        return record

    async def replay_dlq(
        self,
        *,
        dlq_id: UUID,
        request: ReplayRequest,
        handler: EventHandler | None = None,
        include_personal: bool = False,
    ) -> ReplayResult:
        res = await self.dlq_service.replay(
            dlq_id=dlq_id,
            request=request,
            handler=handler,
            include_personal=include_personal,
        )
        if res.outcome in ("REPLAYED", "REPUBLISHED_TO_STREAM"):
            await self._save_decision(dlq_id)
        if self.session is not None:
            self.session.add(
                EventReplayHistory(
                    id=res.replay_execution_id,
                    dlq_id=res.dlq_id,
                    original_event_id=res.original_event_id,
                    dry_run=res.dry_run,
                    permitted=res.permitted,
                    outcome=res.outcome,
                    reason=res.reason,
                    replayed_at=res.replayed_at,
                )
            )
            await self.session.commit()
        return res

    async def _persist_processing_record(self, rec: EventProcessingRecordSchema) -> None:
        assert self.session is not None
        is_personal = rec.data_classification.value == "PERSONAL_RESTRICTED"
        table = PersonalEventProcessingRecord if is_personal else EventProcessingRecord
        uq = "uq_p_evt_proc_idem" if is_personal else "uq_evt_proc_idem"

        stmt = (
            pg_insert(table)
            .values(
                id=rec.record_id,
                event_id=rec.event_id,
                stream_id=rec.stream_id,
                stream_name=rec.stream_name,
                consumer_group=rec.consumer_group,
                consumer_name=rec.consumer_name,
                processing_version=rec.processing_version,
                idempotency_key=rec.idempotency_key,
                state=rec.state.value,
                delivery_count=rec.delivery_count,
                error_class=rec.error_class.value if rec.error_class else None,
                failure_reason=rec.failure_reason,
                processed_at=rec.processed_at,
                acknowledged_at=rec.acknowledged_at,
                data_classification=rec.data_classification.value,
                access_scope=rec.access_scope.value,
            )
            .on_conflict_do_update(
                constraint=uq,
                set_={
                    "state": rec.state.value,
                    "delivery_count": rec.delivery_count,
                    "acknowledged_at": rec.acknowledged_at,
                    "failure_reason": rec.failure_reason,
                },
            )
        )
        await self.session.execute(stmt)
        self.session.add(
            EventDeliveryAttempt(
                id=uuid4(),
                event_id=rec.event_id,
                consumer_group=rec.consumer_group,
                attempt_number=rec.delivery_count,
                outcome=rec.state.value,
                error_class=rec.error_class.value if rec.error_class else None,
                failure_reason=rec.failure_reason,
            )
        )
        if rec.state == EventProcessingState.DEAD_LETTERED:
            dlq_matches = [d for d in self.processor.dlq_records if d.event_id == rec.event_id]
            if dlq_matches:
                d = dlq_matches[-1]
                dlq_tbl = PersonalEventDeadLetter if is_personal else EventDeadLetter
                self.session.add(
                    dlq_tbl(
                        id=d.dlq_id,
                        event_id=d.event_id,
                        stream_id=d.stream_id,
                        stream_name=d.stream_name,
                        consumer_group=d.consumer_group,
                        event_type=d.event_type,
                        event_version=d.event_version,
                        correlation_id=d.correlation_id,
                        failure_category=d.failure_category.value,
                        failure_reason=d.failure_reason,
                        delivery_attempts=d.delivery_attempts,
                        disposition=d.disposition.value,
                        original_envelope=d.original_envelope,
                        data_classification=d.data_classification.value,
                        access_scope=d.access_scope.value,
                        first_failed_at=d.first_failed_at,
                        final_failed_at=d.final_failed_at,
                    )
                )
        await self.session.commit()

    def metrics(self) -> BackboneMetrics:
        return self.processor.metrics.model_copy(deep=True)
