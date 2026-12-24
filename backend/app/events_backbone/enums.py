"""Domain enums for M2.4.2 Persistent Event Backbone & Delivery Reliability."""

from enum import Enum


class EventProcessingState(str, Enum):
    """Explicit lifecycle states of a consumed event."""

    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RETRY_PENDING = "RETRY_PENDING"
    DEAD_LETTERED = "DEAD_LETTERED"
    REPLAYED = "REPLAYED"


class DeliveryErrorClass(str, Enum):
    """Classification of processing failures for retry vs. immediate DLQ."""

    RETRYABLE = "RETRYABLE"
    PERMANENT = "PERMANENT"


class DlqDisposition(str, Enum):
    """Disposition state of a dead-lettered event."""

    PENDING_REVIEW = "PENDING_REVIEW"
    REPLAYED = "REPLAYED"
    DISCARDED = "DISCARDED"
