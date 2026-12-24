"""Controlled DLQ inspection, dry-run validation, replay, and audit discard."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.entitlements.enums import DataPurpose
from app.entitlements.policy import (
    DataAccessDeniedError,
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.events_backbone.enums import DlqDisposition, EventProcessingState
from app.events_backbone.envelope import (
    InvalidEnvelopeError,
    validate_and_parse_envelope,
)
from app.events_backbone.idempotency import build_event_idempotency_key
from app.events_backbone.processor import EventHandler, ReliableEventProcessor
from app.events_backbone.schemas import (
    DeadLetterRecordSchema,
    ReplayRequest,
    ReplayResult,
)


class DeadLetterAndReplayService:
    """Manages durable DLQ records and entitlement-checked controlled replays."""

    def __init__(
        self,
        *,
        processor: ReliableEventProcessor,
        policy_service: DataAccessPolicyService | None,
    ) -> None:
        self.processor = processor
        self.policy_service = policy_service
        self.replay_history: list[ReplayResult] = []

    def list_dlq(self, *, include_personal: bool = False) -> list[DeadLetterRecordSchema]:
        if include_personal:
            return list(self.processor.dlq_records)
        return [
            d
            for d in self.processor.dlq_records
            if d.data_classification.value != "PERSONAL_RESTRICTED"
        ]

    def get_dlq(self, dlq_id: UUID, *, include_personal: bool = False) -> DeadLetterRecordSchema | None:
        for d in self.processor.dlq_records:
            if d.dlq_id == dlq_id:
                if not include_personal and d.data_classification.value == "PERSONAL_RESTRICTED":
                    return None
                return d
        return None

    async def replay(
        self,
        *,
        dlq_id: UUID,
        request: ReplayRequest,
        handler: EventHandler | None = None,
        include_personal: bool = False,
    ) -> ReplayResult:
        dlq = self.get_dlq(dlq_id, include_personal=include_personal)
        if dlq is None:
            raise KeyError(f"Dead-letter record {dlq_id} not found")
        if dlq.disposition == DlqDisposition.DISCARDED:
            raise ValueError("Cannot replay a discarded dead-letter record")

        # 1. Validate current schema
        try:
            env = validate_and_parse_envelope(dlq.original_envelope)
        except InvalidEnvelopeError as exc:
            res = ReplayResult(
                dlq_id=dlq_id,
                original_event_id=dlq.event_id,
                dry_run=request.dry_run,
                permitted=False,
                outcome="SCHEMA_INVALID",
                reason=str(exc),
            )
            self.replay_history.append(res)
            return res

        # 2. Recheck current entitlement (never bypass revoked entitlements)
        is_personal_stream = dlq.stream_name.startswith("ifi:personal:")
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
            self.processor.metrics.replays_blocked_entitlement += 1
            res = ReplayResult(
                dlq_id=dlq_id,
                original_event_id=dlq.event_id,
                dry_run=request.dry_run,
                permitted=False,
                outcome="ENTITLEMENT_DENIED",
                reason=str(exc),
            )
            self.replay_history.append(res)
            return res

        # 3. Recheck idempotency
        idem_key = build_event_idempotency_key(
            event_id=env.event_id,
            consumer_group=dlq.consumer_group,
            processing_version=self.processor.processing_version,
            business_id=env.idempotency_key,
        )
        already = self.processor.idempotency.get_completed(idem_key) is not None
        if already:
            res = ReplayResult(
                dlq_id=dlq_id,
                original_event_id=dlq.event_id,
                dry_run=request.dry_run,
                permitted=True,
                already_processed=True,
                outcome="ALREADY_PROCESSED_IDEMPOTENT",
                reason="Event was already durably processed; replay skipped duplicate execution.",
            )
            self.replay_history.append(res)
            return res

        if request.dry_run:
            res = ReplayResult(
                dlq_id=dlq_id,
                original_event_id=dlq.event_id,
                dry_run=True,
                permitted=True,
                already_processed=False,
                outcome="DRY_RUN_VALID",
                reason=f"Dry-run passed schema, entitlement, and idempotency checks (operator={request.operator}).",
            )
            self.replay_history.append(res)
            return res

        # 4. Execute replay
        if handler is not None:
            rec = await self.processor.process_message(
                stream_name=dlq.stream_name,
                group_name=dlq.consumer_group,
                consumer_name=f"replay:{request.operator}",
                stream_id=dlq.stream_id,
                raw_fields=dlq.original_envelope,
                handler=handler,
                delivery_attempt=dlq.delivery_attempts + 1,
            )
            if rec.state in (EventProcessingState.PROCESSED, EventProcessingState.ACKNOWLEDGED):
                rec = rec.model_copy(update={"state": EventProcessingState.REPLAYED})
                self.processor.idempotency.put_record(rec)
                for idx, item in enumerate(self.processor.dlq_records):
                    if item.dlq_id == dlq_id:
                        self.processor.dlq_records[idx] = item.model_copy(
                            update={"disposition": DlqDisposition.REPLAYED}
                        )
                        break
                self.processor.metrics.replays_executed += 1
                outcome = "REPLAYED"
            else:
                outcome = f"REPLAY_FAILED:{rec.state.value}"
        else:
            # Re-publish to original stream
            await self.processor.consumer_manager.publish(
                stream_name=dlq.stream_name,
                envelope=env,
            )
            for idx, item in enumerate(self.processor.dlq_records):
                if item.dlq_id == dlq_id:
                    self.processor.dlq_records[idx] = item.model_copy(
                        update={"disposition": DlqDisposition.REPLAYED}
                    )
                    break
            self.processor.metrics.replays_executed += 1
            outcome = "REPUBLISHED_TO_STREAM"

        res = ReplayResult(
            dlq_id=dlq_id,
            original_event_id=dlq.event_id,
            dry_run=False,
            permitted=True,
            already_processed=False,
            outcome=outcome,
            reason=request.reason,
        )
        self.replay_history.append(res)
        return res

    def discard(self, *, dlq_id: UUID, operator: str, reason: str, include_personal: bool = False) -> DeadLetterRecordSchema:
        dlq = self.get_dlq(dlq_id, include_personal=include_personal)
        if dlq is None:
            raise KeyError(f"Dead-letter record {dlq_id} not found")
        for idx, item in enumerate(self.processor.dlq_records):
            if item.dlq_id == dlq_id:
                updated = item.model_copy(
                    update={
                        "disposition": DlqDisposition.DISCARDED,
                        "failure_reason": f"{item.failure_reason} [DISCARDED by {operator}: {reason}]",
                    }
                )
                self.processor.dlq_records[idx] = updated
                return updated
        raise KeyError(f"Dead-letter record {dlq_id} not found")
