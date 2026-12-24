"""Structured logging utilities for multi-agent execution."""

import logging
from typing import Any

from app.agent_framework.types import AgentRole


class AgentLoggerAdapter(logging.LoggerAdapter):
    """LoggerAdapter attaching agent identity and correlation context."""

    def process(
        self, msg: Any, kwargs: dict[str, Any]
    ) -> tuple[Any, dict[str, Any]]:
        extra = kwargs.setdefault("extra", {})
        if isinstance(self.extra, dict):
            for key, value in self.extra.items():
                extra.setdefault(key, value)
        return f"[{extra.get('agent_id', 'unknown')}] {msg}", kwargs


def get_agent_logger(agent_id: str, role: AgentRole) -> AgentLoggerAdapter:
    """Create a structured logger bound to an agent ID and role."""
    base_logger = logging.getLogger(f"ifi.agent.{role.value}")
    return AgentLoggerAdapter(
        base_logger,
        {"agent_id": agent_id, "agent_role": role.value},
    )

