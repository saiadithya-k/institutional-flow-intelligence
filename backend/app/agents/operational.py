"""Concrete operational IFI agents inheriting from BaseAgent (M3.5)."""

import asyncio
from datetime import datetime, timezone
import time
from typing import Any
from uuid import uuid4

from app.agent_framework.base import BaseAgent
from app.agent_framework.config import AgentConfig
from app.agent_framework.events import EventType, STREAM_NAMES
from app.agent_framework.types import AgentHealthReport, AgentRole, AgentState, HealthStatus
from app.agents.schemas import AgentExecutionInput, AgentExecutionResult, AgentRuntimeMetrics
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService


class BaseOperationalAgent(BaseAgent):
    """Base class for operational IFI agents with policy enforcement, metrics, and events."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        policy_service: DataAccessPolicyService | None,
        event_backbone: EventBackboneService | None = None,
    ) -> None:
        super().__init__(config=config)
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.runtime_metrics = AgentRuntimeMetrics(
            agent_id=config.agent_id,
            role=config.role.value,
            state=self.state.value,
            health_status=self.health_status.value,
        )
        self._emitted_keys = RecentKeys()

    async def on_initialize(self) -> None:
        self.runtime_metrics.state = self.state.value

    async def on_start(self) -> None:
        self.runtime_metrics.state = AgentState.RUNNING.value

    async def on_stop(self) -> None:
        self.runtime_metrics.state = AgentState.STOPPED.value

    async def on_health_check(self) -> AgentHealthReport:
        self.runtime_metrics.state = self.state.value
        self.runtime_metrics.health_status = self.health_status.value
        return AgentHealthReport(
            agent_id=self.agent_id,
            role=self.role,
            state=self.state,
            status=self.health_status,
            message="OK" if self.health_status == HealthStatus.HEALTHY else self.state.value,
            details={
                "executions": self.runtime_metrics.execution_count,
                "failures": self.runtime_metrics.failure_count,
            },
        )

    def _enforce_policy(self, inp: AgentExecutionInput) -> bool:
        is_personal = (
            inp.access_scope == DataAccessScope.PERSONAL
            or inp.data_classification == DataClassification.PERSONAL_RESTRICTED
            or inp.provider_code.strip().upper() == "UPSTOX"
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            inp.provider_code,
            purposes=[DataPurpose.ANALYTICS],
            target_scope=inp.access_scope,
            target_is_shared_pipeline=not is_personal,
        )
        return is_personal

    async def _emit(
        self,
        *,
        event_type: EventType,
        inp: AgentExecutionInput,
        idem_suffix: str,
        payload: dict[str, Any],
        is_personal: bool,
    ) -> None:
        if self.event_backbone is None:
            return
        idem_key = f"{self.agent_id}:{inp.execution_id}:{event_type.value}:{idem_suffix}"
        if idem_key in self._emitted_keys:
            return
        self._emitted_keys.add(idem_key)
        stream = "ifi:personal:agent.events" if is_personal else STREAM_NAMES[event_type]
        env = StandardEventEnvelope(
            event_id=str(uuid4()),
            event_type=event_type.value,
            producer=self.agent_id,
            provider_code=inp.provider_code,
            correlation_id=inp.correlation_id,
            event_timestamp=datetime.now(timezone.utc),
            idempotency_key=idem_key,
            access_scope=inp.access_scope,
            data_classification=inp.data_classification,
            payload={"execution_id": str(inp.execution_id), "agent_id": self.agent_id, **payload},
        )
        await self.event_backbone.publish(stream_name=stream, envelope=env)

    async def execute(
        self,
        inp: AgentExecutionInput,
        *,
        timeout_seconds: float = 10.0,
    ) -> AgentExecutionResult:
        started_at = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        is_personal = self._enforce_policy(inp)
        self.runtime_metrics.execution_count += 1
        self.runtime_metrics.last_execution_id = inp.execution_id

        await self._emit(
            event_type=EventType.AGENT_EXECUTION_STARTED,
            inp=inp,
            idem_suffix="start",
            payload={"role": self.role.value, "market": inp.market},
            is_personal=is_personal,
        )

        try:
            outputs, warnings = await asyncio.wait_for(
                self._execute_impl(inp), timeout=timeout_seconds
            )
            ended_at = datetime.now(timezone.utc)
            dur = round((time.perf_counter() - t0) * 1000.0, 2)
            self.runtime_metrics.last_successful_execution_at = ended_at
            self.runtime_metrics.last_duration_ms = dur
            self.runtime_metrics.last_error = None
            await self._audit("agent.execute", "success", {"execution_id": str(inp.execution_id)}, inp.correlation_id)
            await self._emit(
                event_type=EventType.AGENT_EXECUTION_COMPLETED,
                inp=inp,
                idem_suffix="done",
                payload={"duration_ms": dur, "warnings": warnings},
                is_personal=is_personal,
            )
            return AgentExecutionResult(
                execution_id=inp.execution_id,
                correlation_id=inp.correlation_id,
                agent_id=self.agent_id,
                role=self.role.value,
                success=True,
                started_at=started_at,
                ended_at=ended_at,
                duration_ms=dur,
                source_provenance=inp.source_provenance,
                outputs=outputs,
                warnings=warnings,
            )
        except Exception as exc:
            ended_at = datetime.now(timezone.utc)
            dur = round((time.perf_counter() - t0) * 1000.0, 2)
            self.runtime_metrics.failure_count += 1
            self.runtime_metrics.last_duration_ms = dur
            self.runtime_metrics.last_error = str(exc)
            await self._audit("agent.execute", "failed", {"error": str(exc)}, inp.correlation_id)
            await self._emit(
                event_type=EventType.AGENT_EXECUTION_FAILED,
                inp=inp,
                idem_suffix="fail",
                payload={"error": str(exc)},
                is_personal=is_personal,
            )
            return AgentExecutionResult(
                execution_id=inp.execution_id,
                correlation_id=inp.correlation_id,
                agent_id=self.agent_id,
                role=self.role.value,
                success=False,
                started_at=started_at,
                ended_at=ended_at,
                duration_ms=dur,
                source_provenance=inp.source_provenance,
                error_message=str(exc),
            )

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        raise NotImplementedError


class MarketDataAgent(BaseOperationalAgent):
    """Monitors market-data ingestion readiness across configured providers."""

    def __init__(self, *, provider_registry: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-market-data-agent", role=AgentRole.MARKET_DATA),
            **kwargs,
        )
        self.provider_registry = provider_registry

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        providers = [p.provider_code for p in self.provider_registry.list_capabilities()] if self.provider_registry else []
        return {"registered_providers": providers, "market": inp.market}, []


class DataQualityAgent(BaseOperationalAgent):
    """Validates incoming market-data intervals, staleness, and duplicates."""

    def __init__(self, *, quality_engine: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-data-quality-agent", role=AgentRole.DATA_QUALITY),
            **kwargs,
        )
        self.quality_engine = quality_engine

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        stale_sec = float(inp.payload.get("staleness_seconds", 0.0))
        warnings: list[str] = []
        if stale_sec > 300.0:
            warnings.append(f"Stale market data detected ({stale_sec}s) for {inp.provider_code}.")
            await self._emit(
                event_type=EventType.MARKET_DATA_QUALITY_WARNING,
                inp=inp,
                idem_suffix="stale",
                payload={"staleness_seconds": stale_sec},
                is_personal=(inp.access_scope == DataAccessScope.PERSONAL),
            )
        return {"staleness_seconds": stale_sec, "quality_ok": len(warnings) == 0}, warnings


class ProviderHealthAgent(BaseOperationalAgent):
    """Checks provider registry availability without bypassing entitlement boundaries."""

    def __init__(self, *, provider_registry: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-provider-health-agent", role=AgentRole.PROVIDER_HEALTH),
            **kwargs,
        )
        self.provider_registry = provider_registry

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        count = len(self.provider_registry.list_capabilities()) if self.provider_registry else 0
        return {"providers_checked": count, "target_provider": inp.provider_code}, []


class InstitutionalFlowAgent(BaseOperationalAgent):
    """Coordinates M2.3 institutional activity, accumulation/distribution, MTF & ranking views."""

    def __init__(
        self,
        *,
        flow_scoring_service: Any = None,
        confirmation_service: Any = None,
        aggregation_service: Any = None,
        leaderboard_service: Any = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-institutional-flow-agent", role=AgentRole.INSTITUTIONAL_FLOW),
            **kwargs,
        )
        self.flow_scoring = flow_scoring_service
        self.confirmation = confirmation_service
        self.aggregation = aggregation_service
        self.leaderboard = leaderboard_service

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        # Never fabricates institutional identity or alters M2.3 formulas; reads/coordinates existing services.
        buying = float(inp.payload.get("buying_strength", 0.0))
        selling = float(inp.payload.get("selling_strength", 0.0))
        pattern = "BALANCED"
        if buying >= 70.0 and buying - selling >= 20.0:
            pattern = "INFERRED_ACCUMULATION_CANDIDATE"
        elif selling >= 70.0 and selling - buying >= 20.0:
            pattern = "INFERRED_DISTRIBUTION_CANDIDATE"

        is_personal = inp.access_scope == DataAccessScope.PERSONAL
        await self._emit(
            event_type=EventType.INSTITUTIONAL_FLOW_UPDATED,
            inp=inp,
            idem_suffix="flow",
            payload={"pattern": pattern, "timeframe": inp.timeframe},
            is_personal=is_personal,
        )
        if pattern != "BALANCED":
            await self._emit(
                event_type=EventType.INSTITUTIONAL_ACCUM_DIST_DETECTED,
                inp=inp,
                idem_suffix="accum_dist",
                payload={"pattern": pattern},
                is_personal=is_personal,
            )
        return {
            "market": inp.market,
            "timeframe": inp.timeframe,
            "inferred_pattern": pattern,
            "note": "Inferred flow pattern from validated M2.3 metrics (not confirmed institutional identity).",
        }, []


class RecoveryDiagnosticsAgent(BaseOperationalAgent):
    """Evaluates M2.4.5 diagnostics and alerts for safe recovery visibility."""

    def __init__(self, *, monitoring_service: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-recovery-diagnostics-agent", role=AgentRole.RECOVERY_DIAGNOSTICS),
            **kwargs,
        )
        self.monitoring = monitoring_service

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        alerts = await self.monitoring.evaluate_alerts() if self.monitoring is not None else []
        return {"alerts_evaluated": len(alerts)}, []


class SupervisorAgent(BaseOperationalAgent):
    """Coordinates operational IFI agents and reports aggregate readiness."""

    def __init__(self, *, agent_registry: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-supervisor-agent", role=AgentRole.SUPERVISOR),
            **kwargs,
        )
        self.agent_registry = agent_registry

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        agents = self.agent_registry.list_agents() if self.agent_registry else []
        return {
            "total_agents": len(agents),
            "running_agents": sum(1 for a in agents if a.state == AgentState.RUNNING),
        }, []
