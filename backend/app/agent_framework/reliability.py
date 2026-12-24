"""Reliability primitives: backoff, circuit breakers, DLQ, idempotency, replay, errors, and recovery."""

from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime, timezone
from enum import Enum
import random
import time
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.events import AgentEvent
from app.agent_framework.types import ErrorCategory, ErrorSeverity


class ExponentialBackoffPolicy:
    """Calculates capped exponential backoff delays with optional jitter."""

    def __init__(self, config: BackoffConfig | None = None) -> None:
        self.config = config or BackoffConfig()

    def can_retry(self, attempt: int) -> bool:
        """Return True if the 1-based attempt number is within max_retries."""
        if attempt < 1:
            return False
        return attempt <= self.config.max_retries

    def compute_delay(self, attempt: int, *, apply_jitter: bool = True) -> float:
        """Return delay in seconds for a 1-based retry attempt."""
        if attempt < 1:
            raise ValueError("attempt must be >= 1.")
        if attempt > self.config.max_retries:
            raise ValueError(
                f"attempt ({attempt}) exceeds max_retries ({self.config.max_retries})."
            )
        raw_delay = self.config.initial_delay_seconds * (
            self.config.multiplier ** (attempt - 1)
        )
        capped_delay = min(raw_delay, self.config.max_delay_seconds)
        if not apply_jitter or self.config.jitter_ratio == 0:
            return capped_delay
        jitter_span = capped_delay * self.config.jitter_ratio
        return max(0.0, capped_delay + random.uniform(-jitter_span, jitter_span))


class CircuitBreakerState(str, Enum):
    """States for a circuit breaker."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Circuit breaker protecting external calls or failing agent loops."""

    def __init__(self, name: str, config: CircuitBreakerConfig | None = None) -> None:
        self.name = name
        self.config = config or CircuitBreakerConfig()
        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._opened_at: float | None = None
        self._half_open_calls = 0

    @property
    def state(self) -> CircuitBreakerState:
        """Evaluate current state, transitioning OPEN -> HALF_OPEN after cooldown."""
        if self._state == CircuitBreakerState.OPEN and self._opened_at is not None:
            elapsed = time.monotonic() - self._opened_at
            if elapsed >= self.config.recovery_timeout_seconds:
                self._state = CircuitBreakerState.HALF_OPEN
                self._half_open_calls = 0
        return self._state

    def allow_request(self) -> bool:
        """Return True if a call is permitted under the current breaker state."""
        current = self.state
        if current == CircuitBreakerState.CLOSED:
            return True
        if current == CircuitBreakerState.OPEN:
            return False
        if self._half_open_calls < self.config.half_open_max_calls:
            self._half_open_calls += 1
            return True
        return False

    def record_success(self) -> None:
        """Reset breaker to CLOSED on successful execution."""
        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._opened_at = None
        self._half_open_calls = 0

    def record_failure(self) -> None:
        """Increment failure count and open breaker if threshold is reached."""
        current = self.state
        if current == CircuitBreakerState.HALF_OPEN:
            self._trip()
            return

        self._failure_count += 1
        if self._failure_count >= self.config.failure_threshold:
            self._trip()

    def _trip(self) -> None:
        self._state = CircuitBreakerState.OPEN
        self._opened_at = time.monotonic()
        self._half_open_calls = 0


class DeadLetterRecord(BaseModel):
    """Event envelope routed to a dead-letter queue after exhausting retries."""

    dlq_id: str = Field(default_factory=lambda: str(uuid4()))
    event: AgentEvent
    failure_reason: str
    error_category: ErrorCategory
    attempts: int = Field(ge=1)
    failed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DeadLetterQueue(ABC):
    """Interface for storing and inspecting unprocessable events."""

    @abstractmethod
    async def publish(self, record: DeadLetterRecord) -> None:
        """Push a failed event record into the dead-letter queue."""

    @abstractmethod
    async def list_records(self, limit: int = 100) -> list[DeadLetterRecord]:
        """Retrieve dead-letter records for diagnostics or replay."""


class IdempotencyStore(ABC):
    """Interface for deduplicating event processing by idempotency key."""

    @abstractmethod
    async def is_processed(self, key: str) -> bool:
        """Return True if the event key has already been processed."""

    @abstractmethod
    async def mark_processed(self, key: str, ttl_seconds: int = 86400) -> None:
        """Record an event key as processed."""


class EventReplayRequest(BaseModel):
    """Parameters for replaying events from Redis Streams or a dead-letter queue."""

    stream_name: str
    from_event_id: str = "0-0"
    to_event_id: str = "+"
    correlation_id: str | None = None
    max_events: int = Field(default=1000, ge=1, le=10000)


class EventReplayService(ABC):
    """Interface for controlled event replay during diagnostics or recovery."""

    @abstractmethod
    async def replay(self, request: EventReplayRequest) -> int:
        """Replay matching events and return the number re-enqueued."""


class ErrorRecord(BaseModel):
    """Structured error record tracked by the ErrorRegistry."""

    error_id: str = Field(default_factory=lambda: str(uuid4()))
    agent_id: str
    category: ErrorCategory
    severity: ErrorSeverity
    message: str
    correlation_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved: bool = False


class ErrorRegistry(ABC):
    """Interface for registering, querying, and resolving agent errors."""

    @abstractmethod
    async def register_error(self, error: ErrorRecord) -> None:
        """Record a categorized agent error."""

    @abstractmethod
    async def get_recent_errors(
        self, agent_id: str | None = None, limit: int = 50
    ) -> list[ErrorRecord]:
        """Return recent errors, optionally filtered by agent_id."""

    @abstractmethod
    async def mark_resolved(self, error_id: str) -> bool:
        """Mark an error as resolved; return True if found."""


class InMemoryErrorRegistry(ErrorRegistry):
    """In-memory ErrorRegistry implementation for Milestone 1 foundation & tests."""

    def __init__(self) -> None:
        self._errors: deque[ErrorRecord] = deque(maxlen=1_000)

    async def register_error(self, error: ErrorRecord) -> None:
        self._errors.append(error)

    async def get_recent_errors(
        self, agent_id: str | None = None, limit: int = 50
    ) -> list[ErrorRecord]:
        items = (
            [e for e in self._errors if e.agent_id == agent_id]
            if agent_id
            else list(self._errors)
        )
        return items[-limit:]

    async def mark_resolved(self, error_id: str) -> bool:
        for err in self._errors:
            if err.error_id == error_id:
                err.resolved = True
                return True
        return False


class HumanApprovalRequest(BaseModel):
    """Request for human sign-off before applying sensitive recovery/config changes."""

    approval_id: str = Field(default_factory=lambda: str(uuid4()))
    agent_id: str
    proposed_action: str
    reason: str
    approved: bool = False
    approved_by: str | None = None
    requested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RecoveryAttempt(BaseModel):
    """Tracks an individual recovery attempt for an agent error."""

    attempt_id: str = Field(default_factory=lambda: str(uuid4()))
    agent_id: str
    error_id: str
    strategy_name: str
    attempt_number: int = Field(ge=1)
    succeeded: bool
    notes: str | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RecoveryDecision(BaseModel):
    """Outcome of evaluating a recovery strategy."""

    strategy_name: str
    action: str
    safe_degraded_mode: bool = True
    requires_human_approval: bool = False
    modifies_trading_model: bool = False
    approval_request: HumanApprovalRequest | None = None

    def can_auto_execute(self) -> bool:
        """Sensitive or model-modifying changes must never auto-execute."""
        if self.modifies_trading_model or self.requires_human_approval:
            return bool(
                self.approval_request is not None and self.approval_request.approved
            )
        return True


class RecoveryStrategy(ABC):
    """Interface for diagnosing errors and proposing safe recovery actions."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique strategy identifier."""

    @abstractmethod
    async def evaluate(
        self,
        error: ErrorRecord,
        previous_attempts: list[RecoveryAttempt],
    ) -> RecoveryDecision:
        """Determine the next safe recovery decision for an error."""

