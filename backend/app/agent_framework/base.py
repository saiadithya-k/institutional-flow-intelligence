"""BaseAgent abstract interface and lifecycle/safety enforcement."""

from abc import ABC, abstractmethod
from typing import Any

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.config import AgentConfig
from app.agent_framework.logging import get_agent_logger
from app.agent_framework.types import AgentHealthReport, AgentState, HealthStatus


class BaseAgent(ABC):
    """Abstract base class for all Institutional Flow Intelligence agents."""

    def __init__(
        self,
        config: AgentConfig,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.config = config
        self.agent_id = config.agent_id
        self.role = config.role
        self.state = AgentState.CREATED
        self.health_status = HealthStatus.UNKNOWN
        self.logger = get_agent_logger(self.agent_id, self.role)
        self.audit_logger: AuditLogger = audit_logger or StructuredAuditLogger()

    async def initialize(self) -> None:
        """Initialize agent resources and validate safety invariants."""
        if self.state not in (AgentState.CREATED, AgentState.STOPPED, AgentState.FAILED):
            raise RuntimeError(
                f"Cannot initialize agent '{self.agent_id}' from state '{self.state.value}'."
            )
        self.state = AgentState.INITIALIZING
        self.config.safety.enforce_invariants()
        try:
            await self.on_initialize()
            self.health_status = HealthStatus.HEALTHY
            await self._audit("agent.initialize", "success")
        except Exception as exc:
            self.state = AgentState.FAILED
            self.health_status = HealthStatus.UNHEALTHY
            await self._audit("agent.initialize", "failed", {"error": str(exc)})
            raise

    async def start(self) -> None:
        """Start agent execution."""
        if self.state not in (AgentState.INITIALIZING, AgentState.PAUSED, AgentState.STOPPED):
            raise RuntimeError(
                f"Cannot start agent '{self.agent_id}' from state '{self.state.value}'."
            )
        await self.on_start()
        self.state = AgentState.RUNNING
        self.health_status = HealthStatus.HEALTHY
        self.logger.info("Agent started")
        await self._audit("agent.start", "success")

    async def pause(self, reason: str = "manual_pause") -> None:
        """Pause agent processing safely."""
        if self.state not in (AgentState.RUNNING, AgentState.DEGRADED):
            raise RuntimeError(
                f"Cannot pause agent '{self.agent_id}' from state '{self.state.value}'."
            )
        self.state = AgentState.PAUSED
        self.logger.info("Agent paused: %s", reason)
        await self._audit("agent.pause", "success", {"reason": reason})

    async def resume(self) -> None:
        """Resume a paused agent."""
        if self.state != AgentState.PAUSED:
            raise RuntimeError(
                f"Cannot resume agent '{self.agent_id}' from state '{self.state.value}'."
            )
        self.state = AgentState.RUNNING
        self.logger.info("Agent resumed")
        await self._audit("agent.resume", "success")

    async def stop(self) -> None:
        """Gracefully stop agent execution."""
        self.state = AgentState.STOPPING
        try:
            await self.on_stop()
        finally:
            self.state = AgentState.STOPPED
            self.logger.info("Agent stopped")
            await self._audit("agent.stop", "success")

    async def enter_degraded_mode(
        self, reason: str, correlation_id: str | None = None
    ) -> None:
        """Transition agent to safe degraded mode on non-fatal failure."""
        self.state = AgentState.DEGRADED
        self.health_status = HealthStatus.DEGRADED
        self.logger.warning("Agent entered degraded mode: %s", reason)
        await self._audit(
            "agent.degraded",
            "degraded",
            {"reason": reason},
            correlation_id=correlation_id,
        )

    async def health_check(self) -> AgentHealthReport:
        """Return current agent health status."""
        report = await self.on_health_check()
        self.health_status = report.status
        return report

    async def _audit(
        self,
        action: str,
        outcome: str,
        metadata: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> None:
        await self.audit_logger.record(
            AuditRecord(
                agent_id=self.agent_id,
                agent_role=self.role,
                action=action,
                outcome=outcome,
                correlation_id=correlation_id,
                metadata=metadata or {},
            )
        )

    @abstractmethod
    async def on_initialize(self) -> None:
        """Hook for subclass initialization logic."""

    @abstractmethod
    async def on_start(self) -> None:
        """Hook for subclass startup logic."""

    @abstractmethod
    async def on_stop(self) -> None:
        """Hook for subclass shutdown cleanup."""

    @abstractmethod
    async def on_health_check(self) -> AgentHealthReport:
        """Hook for subclass-specific health diagnostics."""

