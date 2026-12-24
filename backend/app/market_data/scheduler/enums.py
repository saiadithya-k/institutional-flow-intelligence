"""Domain enums for M2.4.3 Real-Time Processing & Window Scheduler."""

from enum import Enum


class WindowState(str, Enum):
    """Explicit lifecycle states of a time-windowed processing unit."""

    OPEN = "OPEN"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    FINALIZED = "FINALIZED"
    REBUILDING = "REBUILDING"
    INVALIDATED = "INVALIDATED"


class LateEventClassification(str, Enum):
    """Event-time lateness classification relative to window end & watermark."""

    ON_TIME = "ON_TIME"
    LATE_WITHIN_TOLERANCE = "LATE_WITHIN_TOLERANCE"
    LATE_REQUIRES_REBUILD = "LATE_REQUIRES_REBUILD"
    TOO_LATE = "TOO_LATE"
    FUTURE_REJECTED = "FUTURE_REJECTED"


class WorkerState(str, Enum):
    """Operational state of a supervised background stream worker."""

    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    DEGRADED = "DEGRADED"
    STOPPING = "STOPPING"


class SchedulerJobStatus(str, Enum):
    """Execution status of an idempotent scheduled window job."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
