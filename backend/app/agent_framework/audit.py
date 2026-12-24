"""Audit logging interfaces and structured implementation for agent actions."""

from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.agent_framework.types import AgentRole


class AuditRecord(BaseModel):
    """Immutable audit entry for agent actions, safety checks, and recovery."""

    audit_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    agent_id: str
    agent_role: AgentRole
    action: str
    outcome: str
    correlation_id: str | None = None
    requires_human_approval: bool = False
    approved_by: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuditLogger(ABC):
    """Interface for recording auditable agent decisions and state changes."""

    @abstractmethod
    async def record(self, entry: AuditRecord) -> None:
        """Persist or emit an audit record."""


class StructuredAuditLogger(AuditLogger):
    """Default structured-log audit logger backed by Python logging."""

    def __init__(self) -> None:
        self._logger = logging.getLogger("ifi.audit")
        self._records: deque[AuditRecord] = deque(maxlen=1_000)

    async def record(self, entry: AuditRecord) -> None:
        """Store audit record in memory and emit structured log entry."""
        self._records.append(entry)
        self._logger.info(
            "AUDIT action=%s outcome=%s agent_id=%s role=%s correlation_id=%s human_approval=%s",
            entry.action,
            entry.outcome,
            entry.agent_id,
            entry.agent_role.value,
            entry.correlation_id,
            entry.requires_human_approval,
        )

    @property
    def records(self) -> list[AuditRecord]:
        """Return recorded audit entries (useful for diagnostics and tests)."""
        return list(self._records)

