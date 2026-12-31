"""Lifespan bootstrap for operational IFI agents, supervised workers, and scheduler jobs."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any

from app.agent_framework.registry import AgentLifecycleManager, AgentRegistry
from app.agents.operational import (
    BaseOperationalAgent,
    DataQualityAgent,
    InstitutionalFlowAgent,
    MarketDataAgent,
    ProviderHealthAgent,
    RecoveryDiagnosticsAgent,
    SupervisorAgent,
)
from app.agents.schemas import AgentExecutionInput
from app.core.config import Settings
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.orchestration.state_store import prune_history, prune_trades
from app.market_data.scheduler.enums import WorkerState
from app.market_data.scheduler.schemas import SchedulerConfig, WorkerStatusRecord
from app.market_data.scheduler.service import WindowSchedulerService
from app.market_data.scheduler.worker import SupervisedStreamWorker
from app.monitoring.schemas import ConsumerHealthSnapshot
from app.monitoring.service import PipelineMonitoringService

logger = logging.getLogger(__name__)


class AgentAndWorkerRuntimeBootstrap:
    """Coordinates agent registry, supervised stream workers, and distributed-locked scheduler jobs."""

    def __init__(
        self,
        *,
        settings: Settings,
        policy_service: Any,
        event_backbone: EventBackboneService,
        scheduler_service: WindowSchedulerService,
        monitoring_service: PipelineMonitoringService,
        provider_registry: Any = None,
        quality_engine: Any = None,
        flow_scoring_service: Any = None,
        confirmation_service: Any = None,
        aggregation_service: Any = None,
        leaderboard_service: Any = None,
        redis_client: Any = None,
    ) -> None:
        self.settings = settings
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.scheduler = scheduler_service
        self.monitoring = monitoring_service
        self.redis = redis_client

        self.registry = AgentRegistry()
        self.lifecycle = AgentLifecycleManager(self.registry)
        self._scheduler_task: asyncio.Task[None] | None = None
        self._jobs: list[tuple[str, float, Callable[[], Awaitable[Any]]]] = []
        self._job_tasks: list[asyncio.Task[None]] = []
        self._running = False
        self._history_pruned_at = float("-inf")
        self._registered_job_ids: tuple[str, ...] = (
            "ifi_market_data_quality_check",
            "ifi_provider_health_check",
            "ifi_institutional_flow_analysis",
            "ifi_cross_timeframe_aggregation",
            "ifi_agent_health_and_diagnostics",
        )

        # Register the 6 operational IFI agents idempotently
        agents: list[BaseOperationalAgent] = [
            MarketDataAgent(
                provider_registry=provider_registry,
                flow_scoring_service=flow_scoring_service,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
            DataQualityAgent(
                quality_engine=quality_engine,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
            ProviderHealthAgent(
                provider_registry=provider_registry,
                monitoring_service=monitoring_service,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
            InstitutionalFlowAgent(
                flow_scoring_service=flow_scoring_service,
                confirmation_service=confirmation_service,
                aggregation_service=aggregation_service,
                leaderboard_service=leaderboard_service,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
            RecoveryDiagnosticsAgent(
                monitoring_service=monitoring_service,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
            SupervisorAgent(
                agent_registry=self.registry,
                policy_service=policy_service,
                event_backbone=event_backbone,
            ),
        ]
        for ag in agents:
            if self.registry.get(ag.agent_id) is None:
                self.registry.register(ag)

    def add_job(self, name: str, every_seconds: float, run: Callable[[], Awaitable[Any]]) -> None:
        """Add a job to run repeatedly once the scheduler starts. Each job has its own task."""
        self._jobs.append((name, every_seconds, run))

    async def _repeat(self, name: str, every_seconds: float, run: Callable[[], Awaitable[Any]]) -> None:
        first = True
        while True:
            try:
                if first:
                    logger.info("Job '%s' started; it runs every %.0f seconds", name, every_seconds)
                result = await run()
                if first:
                    logger.info("Job '%s' finished its first run: %s", name, str(result)[:300])
                first = False
            except Exception as exc:
                logger.warning("Job '%s' failed and will run again later: %s", name, exc)
            await asyncio.sleep(every_seconds)

    async def start(self, *, start_workers: bool | None = None) -> None:
        """Initialize agents, register jobs, and optionally start background workers & scheduler."""
        await self.lifecycle.initialize_all()
        await self.lifecycle.start_all()

        now = datetime.now(timezone.utc)
        for jid in self._registered_job_ids:
            self.monitoring.register_scheduler_job_status(
                job_id=jid,
                enabled=self.settings.ENABLE_SCHEDULER_JOBS,
                next_scheduled_execution_at=now + timedelta(seconds=self.settings.SCHEDULER_TICK_INTERVAL_SECONDS),
            )

        worker_id = "ifi-market-raw-worker"
        stream_name = "ifi:stream:market.raw"
        group_name = self.settings.WORKER_CONSUMER_GROUP

        if worker_id not in {w.worker_id for w in self.scheduler.list_workers()}:
            async def _on_stream_event(env: StandardEventEnvelope) -> None:
                await self.scheduler.process_incoming_event(
                    envelope=env,
                    timeframe="1m",
                    persist=True,
                    publish_event=False,
                    # Failed events go to the dead-letter queue instead of being marked done.
                    raise_on_failure=True,
                    hold_results=True,
                )
                self.monitoring.register_consumer_heartbeat(
                    ConsumerHealthSnapshot(
                        consumer_name=worker_id,
                        group_name=group_name,
                        stream_name=stream_name,
                        is_active=True,
                        last_activity_at=datetime.now(timezone.utc),
                    )
                )

            def _on_worker_heartbeat(status: WorkerStatusRecord) -> None:
                self.monitoring.register_consumer_heartbeat(
                    ConsumerHealthSnapshot(
                        consumer_name=worker_id,
                        group_name=group_name,
                        stream_name=stream_name,
                        is_active=status.state in (WorkerState.RUNNING, WorkerState.STARTING),
                        last_activity_at=status.last_heartbeat_at or datetime.now(timezone.utc),
                    )
                )

            worker = SupervisedStreamWorker(
                worker_id=worker_id,
                stream_name=stream_name,
                group_name=group_name,
                backbone=self.event_backbone,
                on_event=_on_stream_event,
                on_heartbeat=_on_worker_heartbeat,
                config=SchedulerConfig(
                    max_in_flight=max(1, self.settings.WORKER_CONCURRENCY),
                    batch_size=200,
                    poll_interval_seconds=0.1,
                    pending_claim_idle_ms=1000,
                ),
                save_batch=self.scheduler.orchestration.save_held_results,
                on_idle=self.scheduler.orchestration.close_quiet_windows,
                trim_stream=True,
            )
            self.scheduler.register_worker(worker)
            self.monitoring.register_consumer_heartbeat(
                ConsumerHealthSnapshot(
                    consumer_name=worker_id,
                    group_name=group_name,
                    stream_name=stream_name,
                    is_active=True,
                    last_activity_at=now,
                )
            )

        should_run = (
            start_workers
            if start_workers is not None
            else (self.settings.ENABLE_BACKGROUND_WORKERS and self.settings.APP_ENV != "testing")
        )
        if should_run:
            await self.scheduler.start_workers()
            if self.settings.ENABLE_SCHEDULER_JOBS and self._scheduler_task is None:
                self._running = True
                self._scheduler_task = asyncio.create_task(self._scheduler_loop())
                self._job_tasks = [asyncio.create_task(self._repeat(*job)) for job in self._jobs]

    async def run_scheduled_cycle(self) -> bool:
        """Execute one distributed-lock-protected scheduler cycle across operational agents."""
        lock_key = "ifi:lock:scheduler_cycle"
        if self.redis is not None:
            try:
                acquired = await self.redis.set(lock_key, "locked", nx=True, ex=15)
                if not acquired:
                    return False
            except Exception as exc:
                logger.warning("Scheduler lock check failed, proceeding cautiously: %s", exc)

        job_agent_pairs = [
            ("ifi_market_data_quality_check", "ifi-data-quality-agent"),
            ("ifi_provider_health_check", "ifi-provider-health-agent"),
            ("ifi_institutional_flow_analysis", "ifi-institutional-flow-agent"),
            ("ifi_cross_timeframe_aggregation", "ifi-market-data-agent"),
            ("ifi_agent_health_and_diagnostics", "ifi-supervisor-agent"),
        ]
        for jid, aid in job_agent_pairs:
            t0 = time.perf_counter()
            ag = self.registry.get(aid)
            failed = False
            if isinstance(ag, BaseOperationalAgent):
                res = await ag.execute(
                    AgentExecutionInput(
                        provider_code="FRANKFURTER",
                        market="FX",
                        exchange="FRANKFURTER",
                        source_provenance=f"scheduler:{jid}",
                    )
                )
                failed = not res.success
            dur = round((time.perf_counter() - t0) * 1000.0, 2)
            now = datetime.now(timezone.utc)
            self.monitoring.register_scheduler_job_status(
                job_id=jid,
                enabled=self.settings.ENABLE_SCHEDULER_JOBS,
                last_execution_at=now,
                next_scheduled_execution_at=now + timedelta(seconds=self.settings.SCHEDULER_TICK_INTERVAL_SECONDS),
                duration_ms=dur,
                failed=failed,
            )
        surveillance_svc = getattr(self, "surveillance_service", None)
        if surveillance_svc is not None:
            try:
                await surveillance_svc.run_scheduled_surveillance_pass()
            except Exception as exc:
                logger.warning("Scheduled surveillance pass error: %s", exc)
        return True

    async def _scheduler_loop(self) -> None:
        # Execute an initial cycle shortly after startup so monitoring reflects real execution
        await asyncio.sleep(0.2)
        while self._running:
            try:
                await self.run_scheduled_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Scheduler cycle error: %s", exc)
            await self._prune_history_hourly()
            await asyncio.sleep(self.settings.SCHEDULER_TICK_INTERVAL_SECONDS)

    async def _prune_history_hourly(self) -> None:
        factory = self.scheduler.orchestration.session_factory
        if factory is None or time.monotonic() - self._history_pruned_at < 3600:
            return
        self._history_pruned_at = time.monotonic()
        try:
            await prune_history(factory)
            await prune_trades(factory, self.settings.TRADE_KEEP_DAYS)
        except Exception as exc:
            logger.warning("Old trades and history were not deleted: %s", exc)

    async def stop(self) -> None:
        """Gracefully stop scheduler loop, supervised workers, and all operational agents."""
        self._running = False
        for task in self._job_tasks:
            task.cancel()
        await asyncio.gather(*self._job_tasks, return_exceptions=True)
        self._job_tasks = []
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            try:
                await asyncio.wait_for(
                    self._scheduler_task, timeout=self.settings.WORKER_SHUTDOWN_TIMEOUT_SECONDS
                )
            except (asyncio.CancelledError, TimeoutError):
                pass
            self._scheduler_task = None
        await self.scheduler.stop_workers()
        await self.lifecycle.stop_all()

    def list_agent_telemetry(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for ag in self.registry.list_agents():
            if isinstance(ag, BaseOperationalAgent):
                m = ag.runtime_metrics.model_copy(
                    update={"state": ag.state.value, "health_status": ag.health_status.value}
                )
                out.append(m.model_dump(mode="json"))
        return out
