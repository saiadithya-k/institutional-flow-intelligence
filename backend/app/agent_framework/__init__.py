"""Reusable multi-agent infrastructure foundation for Institutional Flow Intelligence."""

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.base import BaseAgent
from app.agent_framework.config import (
    AgentConfig,
    AgentSafetyPolicy,
    BackoffConfig,
    CircuitBreakerConfig,
)
from app.agent_framework.events import AgentEvent, EventType, STREAM_NAMES
from app.agent_framework.logging import AgentLoggerAdapter, get_agent_logger
from app.agent_framework.registry import AgentLifecycleManager, AgentRegistry
from app.agent_framework.reliability import (
    CircuitBreaker,
    CircuitBreakerState,
    DeadLetterQueue,
    DeadLetterRecord,
    ErrorCategory,
    ErrorRecord,
    ErrorRegistry,
    EventReplayRequest,
    EventReplayService,
    ExponentialBackoffPolicy,
    HumanApprovalRequest,
    IdempotencyStore,
    InMemoryErrorRegistry,
    RecoveryAttempt,
    RecoveryDecision,
    RecoveryStrategy,
)
from app.agent_framework.types import (
    AgentHealthReport,
    AgentRole,
    AgentState,
    ErrorSeverity,
    HealthStatus,
)

__all__ = [
    "AgentConfig",
    "AgentEvent",
    "AgentHealthReport",
    "AgentLifecycleManager",
    "AgentLoggerAdapter",
    "AgentRegistry",
    "AgentRole",
    "AgentSafetyPolicy",
    "AgentState",
    "AuditLogger",
    "AuditRecord",
    "BackoffConfig",
    "BaseAgent",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerState",
    "DeadLetterQueue",
    "DeadLetterRecord",
    "ErrorCategory",
    "ErrorRecord",
    "ErrorRegistry",
    "ErrorSeverity",
    "EventReplayRequest",
    "EventReplayService",
    "EventType",
    "ExponentialBackoffPolicy",
    "HealthStatus",
    "HumanApprovalRequest",
    "IdempotencyStore",
    "InMemoryErrorRegistry",
    "RecoveryAttempt",
    "RecoveryDecision",
    "RecoveryStrategy",
    "STREAM_NAMES",
    "StructuredAuditLogger",
    "get_agent_logger",
]

