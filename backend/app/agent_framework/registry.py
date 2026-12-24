"""Agent registry and lifecycle management."""

import logging

from app.agent_framework.base import BaseAgent
from app.agent_framework.types import AgentHealthReport, AgentRole

logger = logging.getLogger(__name__)


class AgentRegistry:
    """Central registry tracking active agent instances by ID and role."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        """Register an agent instance; raises ValueError on duplicate ID."""
        if agent.agent_id in self._agents:
            raise ValueError(f"Agent '{agent.agent_id}' is already registered.")
        self._agents[agent.agent_id] = agent
        logger.info("Registered agent '%s' (%s)", agent.agent_id, agent.role.value)

    def unregister(self, agent_id: str) -> BaseAgent | None:
        """Remove and return an agent by ID if present."""
        return self._agents.pop(agent_id, None)

    def get(self, agent_id: str) -> BaseAgent | None:
        """Return a registered agent by ID."""
        return self._agents.get(agent_id)

    def list_agents(self, role: AgentRole | None = None) -> list[BaseAgent]:
        """List all registered agents, optionally filtered by role."""
        if role is None:
            return list(self._agents.values())
        return [agent for agent in self._agents.values() if agent.role == role]

    @property
    def count(self) -> int:
        """Return number of registered agents."""
        return len(self._agents)


class AgentLifecycleManager:
    """Coordinates initialization, startup, shutdown, and health checks across agents."""

    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry

    async def initialize_all(self) -> None:
        """Initialize all enabled agents in registration order."""
        for agent in self.registry.list_agents():
            if agent.config.enabled:
                await agent.initialize()

    async def start_all(self) -> None:
        """Start all enabled agents in registration order."""
        for agent in self.registry.list_agents():
            if agent.config.enabled:
                await agent.start()

    async def stop_all(self) -> None:
        """Stop all registered agents in reverse registration order."""
        for agent in reversed(self.registry.list_agents()):
            await agent.stop()

    async def health_summary(self) -> list[AgentHealthReport]:
        """Collect health reports from all registered agents."""
        reports: list[AgentHealthReport] = []
        for agent in self.registry.list_agents():
            reports.append(await agent.health_check())
        return reports

