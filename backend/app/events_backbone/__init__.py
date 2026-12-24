"""M2.4.2 Persistent Event Backbone & Delivery Reliability package."""

from app.events_backbone.consumer_group import RedisStreamConsumerManager
from app.events_backbone.dlq_replay import DeadLetterAndReplayService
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
from app.events_backbone.models import (
    ConsumerGroupRegistry,
    EventDeadLetter,
    EventDeliveryAttempt,
    EventProcessingRecord,
    EventReplayHistory,
    PersonalEventDeadLetter,
    PersonalEventProcessingRecord,
)
from app.events_backbone.processor import (
    PermanentDeliveryError,
    ReliableEventProcessor,
    RetryableDeliveryError,
)
from app.events_backbone.schemas import (
    BackboneMetrics,
    ConsumerGroupInfo,
    DeadLetterRecordSchema,
    EventProcessingRecordSchema,
    ReplayRequest,
    ReplayResult,
    RetryPolicyConfig,
    StandardEventEnvelope,
)
from app.events_backbone.service import EventBackboneService

__all__ = [
    "BackboneMetrics",
    "ConsumerGroupInfo",
    "ConsumerGroupRegistry",
    "DeadLetterAndReplayService",
    "DeadLetterRecordSchema",
    "DeliveryErrorClass",
    "DlqDisposition",
    "EventBackboneService",
    "EventDeadLetter",
    "EventDeliveryAttempt",
    "EventIdempotencyService",
    "EventProcessingRecord",
    "EventProcessingRecordSchema",
    "EventProcessingState",
    "EventReplayHistory",
    "InvalidEnvelopeError",
    "PermanentDeliveryError",
    "PersonalEventDeadLetter",
    "PersonalEventProcessingRecord",
    "RedisStreamConsumerManager",
    "ReliableEventProcessor",
    "ReplayRequest",
    "ReplayResult",
    "RetryPolicyConfig",
    "RetryableDeliveryError",
    "StandardEventEnvelope",
    "build_event_idempotency_key",
    "validate_and_parse_envelope",
]
