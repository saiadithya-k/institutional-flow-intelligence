"""InstitutionalSurveillanceAgent integrating surveillance cycles with Operational Agents."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.agent_framework.config import AgentConfig
from app.agent_framework.types import AgentRole
from app.agents.operational import BaseOperationalAgent
from app.agents.schemas import AgentExecutionInput
from app.entitlements.enums import DataAccessScope
from app.security.dependencies import _LOCAL_OWNER_UUID


class InstitutionalSurveillanceAgent(BaseOperationalAgent):
    """Additive operational agent driving periodic institutional surveillance cycles."""

    def __init__(self, surveillance_service: Any, *, agent_id: str = "ifi-institutional-surveillance-agent") -> None:
        super().__init__(
            config=AgentConfig(agent_id=agent_id, role=AgentRole.INSTITUTIONAL_FLOW),
            policy_service=getattr(surveillance_service, "policy_service", None),
            event_backbone=getattr(surveillance_service, "event_backbone", None),
        )
        self.surveillance_service = surveillance_service

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        warnings: list[str] = []
        owner_raw = inp.payload.get("owner_user_id") if inp.payload else None
        owner_id = UUID(str(owner_raw)) if owner_raw else _LOCAL_OWNER_UUID
        result = await self.surveillance_service.run_cycle(
            owner_user_id=owner_id,
            requested_scope=inp.access_scope or DataAccessScope.TEAM,
            publish_events=True,
        )
        return {
            "alerts_changed": len(result["alerts_changed"]),
            "feed_events": len(result["feed_events"]),
            "executed_at": datetime.now(timezone.utc).isoformat(),
            "enable_live_trading": False,
        }, warnings

    async def run_for_owners(self, owner_ids: list[UUID]) -> int:
        total = 0
        for uid in owner_ids:
            out = await self.surveillance_service.run_cycle(
                owner_user_id=uid,
                requested_scope=DataAccessScope.TEAM,
                publish_events=True,
            )
            total += len(out["alerts_changed"])
        return total
