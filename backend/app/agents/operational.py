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


CURRENT_SCORE_SECONDS = 3600


def _shared_scores(flow_scoring_service: Any) -> list[Any]:
    """Latest flow scores, without the owner's personal-only data."""
    return [
        s
        for s in flow_scoring_service.engine.list_latest_scores()
        if s.data_classification != DataClassification.PERSONAL_RESTRICTED
    ]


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
            self.runtime_metrics.last_output = outputs
            self.runtime_metrics.last_warnings = warnings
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

    def __init__(self, *, provider_registry: Any = None, flow_scoring_service: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-market-data-agent", role=AgentRole.MARKET_DATA),
            **kwargs,
        )
        self.provider_registry = provider_registry
        self.flow_scoring = flow_scoring_service

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        providers = [p.provider_code for p in self.provider_registry.list_capabilities()] if self.provider_registry else []
        out: dict[str, Any] = {"registered_providers": providers, "market": inp.market}
        if self.flow_scoring is None:
            return out, []
        scores = _shared_scores(self.flow_scoring)
        newest = max((s.window_end for s in scores), default=None)
        out["instruments_with_flow_data"] = len({(s.provider_code, s.provider_instrument_key) for s in scores})
        out["newest_window_end"] = newest.isoformat() if newest else None
        return out, [] if scores else ["No individual trades have been processed yet. Live feeds may be off."]


class DataQualityAgent(BaseOperationalAgent):
    """Validates incoming market-data intervals, staleness, and duplicates."""

    def __init__(self, *, quality_engine: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-data-quality-agent", role=AgentRole.DATA_QUALITY),
            **kwargs,
        )
        self.quality_engine = quality_engine

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        if "staleness_seconds" not in inp.payload and self.quality_engine is not None:
            return self._report_engine_quality()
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


    def _report_engine_quality(self) -> tuple[dict[str, Any], list[str]]:
        """Summarize what the quality engine really saw. With no data there is no verdict."""
        m = self.quality_engine.get_overview()
        out = {
            "observations_checked": m.total_received,
            "rejected": m.rejected,
            "duplicates": m.duplicate,
            "stale": m.stale_observations,
            "quality_score": m.overall_quality_score if m.total_received else None,
            "quality_ok": (m.rejected / m.total_received < 0.05) if m.total_received else None,
        }
        if not m.total_received:
            return out, ["No market data has been checked since the start, so quality is unknown."]
        if not out["quality_ok"]:
            return out, [f"{m.rejected} of {m.total_received} observations were rejected."]
        return out, []


class ProviderHealthAgent(BaseOperationalAgent):
    """Checks provider registry availability without bypassing entitlement boundaries."""

    def __init__(self, *, provider_registry: Any = None, monitoring_service: Any = None, **kwargs: Any) -> None:
        super().__init__(
            config=AgentConfig(agent_id="ifi-provider-health-agent", role=AgentRole.PROVIDER_HEALTH),
            **kwargs,
        )
        self.provider_registry = provider_registry
        self.monitoring = monitoring_service

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        count = len(self.provider_registry.list_capabilities()) if self.provider_registry else 0
        out: dict[str, Any] = {"providers_checked": count, "target_provider": inp.provider_code}
        if self.monitoring is None:
            return out, []
        snaps = self.monitoring.list_providers()
        out["available"] = sorted(s.provider_code for s in snaps if s.available and not s.is_stale)
        out["stale"] = sorted(s.provider_code for s in snaps if s.is_stale)
        out["unavailable"] = sorted(s.provider_code for s in snaps if not s.available)
        return out, [f"{code} data is stale." for code in out["stale"]]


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
        self._reported = RecentKeys()

    async def _execute_impl(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        # Never fabricates institutional identity or alters M2.3 formulas; reads/coordinates existing services.
        if "buying_strength" not in inp.payload and self.flow_scoring is not None:
            return await self._review_latest_scores(inp)
        buying = float(inp.payload.get("buying_strength", 0.0))
        selling = float(inp.payload.get("selling_strength", 0.0))
        pattern = self._pattern(buying, selling)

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


    @staticmethod
    def _pattern(buying: float, selling: float) -> str:
        if buying >= 70.0 and buying - selling >= 20.0:
            return "INFERRED_ACCUMULATION_CANDIDATE"
        if selling >= 70.0 and selling - buying >= 20.0:
            return "INFERRED_DISTRIBUTION_CANDIDATE"
        return "BALANCED"

    async def _review_latest_scores(self, inp: AgentExecutionInput) -> tuple[dict[str, Any], list[str]]:
        """Look at the newest score of every instrument, and report each new pattern once."""
        now = datetime.now(timezone.utc)
        scores = _shared_scores(self.flow_scoring)
        current = [s for s in scores if (now - s.window_end).total_seconds() <= CURRENT_SCORE_SECONDS]
        found: list[dict[str, Any]] = []
        for s in current:
            pattern = self._pattern(s.buying_strength, s.selling_strength)
            if pattern == "BALANCED":
                continue
            found.append({"instrument": s.provider_instrument_key, "timeframe": s.timeframe, "pattern": pattern})
            key = f"{s.provider_code}:{s.provider_instrument_key}:{s.timeframe}:{s.window_end.isoformat()}:{pattern}"
            if key in self._reported:
                continue
            self._reported.add(key)
            await self._emit(
                event_type=EventType.INSTITUTIONAL_ACCUM_DIST_DETECTED,
                inp=inp.model_copy(
                    update={
                        "provider_code": s.provider_code,
                        "market": s.market,
                        "data_classification": s.data_classification,
                    }
                ),
                idem_suffix=key,
                payload={"pattern": pattern, "instrument": s.provider_instrument_key, "timeframe": s.timeframe},
                is_personal=False,
            )
        warnings = []
        if not scores:
            warnings.append("There are no flow scores yet, so there is nothing to review.")
        elif not current:
            warnings.append("All flow scores are old. No current activity can be reported.")
        return {
            "scores_reviewed": len(scores),
            "current_scores": len(current),
            "patterns": found[:50],
            "note": "Inferred flow pattern from validated M2.3 metrics (not confirmed institutional identity).",
        }, warnings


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
