"""Unified WindowSchedulerService connecting M2.4.1, M2.4.2, workers, and persistence."""

from datetime import datetime, timezone
import time
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.events_backbone.processor import PermanentDeliveryError
from app.events_backbone.schemas import StandardEventEnvelope
from app.market_data.orchestration.enums import PipelineState
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.scheduler.backpressure import BackpressureController
from app.market_data.scheduler.enums import SchedulerJobStatus, WorkerState
from app.market_data.scheduler.models import (
    MarketProcessingWindow,
    MarketSchedulerJob,
    MarketWindowCheckpoint,
    MarketWindowRebuildHistory,
    PersonalProcessingWindow,
    PersonalWindowCheckpoint,
)
from app.market_data.scheduler.schemas import (
    EventAssignmentResult,
    ProcessingWindowRecord,
    SchedulerConfig,
    SchedulerJobRecord,
    SchedulerMetrics,
    WorkerStatusRecord,
)
from app.market_data.scheduler.window_manager import WindowLifecycleManager
from app.market_data.scheduler.worker import SupervisedStreamWorker


class WindowSchedulerService:
    """Coordinates real-time stream workers, timeframe windows, watermarks, and M2.4.1 runs."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        orchestration_service: IntelligencePipelineService | None = None,
        config: SchedulerConfig | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.config = config or SchedulerConfig()
        self.orchestration = orchestration_service or IntelligencePipelineService(
            policy_service=policy_service
        )
        self.window_manager = WindowLifecycleManager(config=self.config)
        self.backpressure = BackpressureController(self.config)
        self.session = session
        self.redis = redis_client
        self._workers: dict[str, SupervisedStreamWorker] = {}
        self._published_keys = RecentKeys()
        self._total_latency_ms: float = 0.0
        self._processed_events: int = 0

    def register_worker(self, worker: SupervisedStreamWorker) -> None:
        if worker.worker_id in self._workers:
            raise ValueError(f"Worker '{worker.worker_id}' is already registered.")
        self._workers[worker.worker_id] = worker

    async def start_workers(self) -> None:
        for w in self._workers.values():
            await w.start()

    async def stop_workers(self) -> None:
        for w in self._workers.values():
            await w.stop()

    def list_workers(self) -> list[WorkerStatusRecord]:
        return [w.status.model_copy(deep=True) for w in self._workers.values()]

    async def process_incoming_event(
        self,
        *,
        envelope: StandardEventEnvelope,
        timeframe: str = "1m",
        processing_timestamp: datetime | None = None,
        persist: bool = True,
        publish_event: bool = True,
        raise_on_failure: bool = False,
        hold_results: bool = False,
    ) -> EventAssignmentResult:
        t0 = time.perf_counter()
        proc_ts = processing_timestamp or datetime.now(timezone.utc)
        is_personal = (
            envelope.data_classification == DataClassification.PERSONAL_RESTRICTED
            or envelope.access_scope == DataAccessScope.PERSONAL
        )
        provider = envelope.provider_code or envelope.producer
        enforce_shared_pipeline_access(
            self.policy_service,
            provider,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=envelope.access_scope,
            target_is_shared_pipeline=not is_personal,
        )

        market = envelope.market or "UNITED_STATES"
        exchange = str(envelope.payload.get("exchange") or ("NSE" if market == "INDIA" else "NASDAQ"))
        scope_key = str(envelope.payload.get("instrument") or envelope.payload.get("provider_instrument_key") or envelope.instrument_id or "MARKET_WIDE")

        async with self.backpressure.acquire():
            assignment = self.window_manager.assign_event(
                event_id=envelope.event_id,
                provider_code=provider,
                market=market,
                exchange=exchange,
                scope_key=scope_key,
                timeframe=timeframe,
                event_timestamp=envelope.occurred_at,
                ingestion_timestamp=envelope.published_at,
                processing_timestamp=proc_ts,
                data_classification=envelope.data_classification,
                access_scope=envelope.access_scope,
            )

            if not assignment.rejected:
                job_id = f"job:{assignment.window.window_id}:{envelope.event_id}"
                job, is_new_job = self.window_manager.register_job_idempotent(
                    SchedulerJobRecord(job_id=job_id, window_id=assignment.window.window_id)
                )
                # A failed event may be sent again, for example from the dead-letter queue.
                if is_new_job or job.status == SchedulerJobStatus.FAILED:
                    ctx = PipelineExecutionContext(
                        event_id=envelope.event_id,
                        correlation_id=envelope.correlation_id,
                        causation_id=envelope.causation_id,
                        market=market,
                        exchange=exchange,
                        provider_code=provider,
                        instrument_id=envelope.instrument_id,
                        provider_instrument_key=scope_key,
                        timeframe=timeframe,
                        evaluation_cutoff=assignment.window.window_end,
                        event_timestamp=envelope.occurred_at,
                        processing_timestamp=proc_ts,
                        data_classification=envelope.data_classification,
                        access_scope=envelope.access_scope,
                    )
                    try:
                        run = await self.orchestration.run_pipeline(
                            context=ctx,
                            initial_payload=envelope.payload,
                            persist=persist,
                            publish_event=False,
                            hold_results=hold_results,
                        )
                    except Exception:
                        self.window_manager._jobs[job_id] = job.model_copy(
                            update={"status": SchedulerJobStatus.FAILED}
                        )
                        raise
                    failed = run.state in (PipelineState.FAILED, PipelineState.PARTIALLY_FAILED)
                    self.window_manager._jobs[job_id] = job.model_copy(
                        update={
                            "pipeline_run_id": run.pipeline_run_id,
                            "status": (
                                SchedulerJobStatus.FAILED if failed else SchedulerJobStatus.COMPLETED
                            ),
                            "attempts": 1,
                            "completed_at": datetime.now(timezone.utc),
                        }
                    )

                    if failed and raise_on_failure:
                        raise PermanentDeliveryError(f"Pipeline run failed: {run.failure_reason}")

                if persist and self.session is not None:
                    await self._persist_window(assignment.window, is_personal=is_personal)
                if publish_event and self.redis is not None:
                    await self._publish_window_event(assignment, is_personal=is_personal)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._processed_events += 1
        self._total_latency_ms += elapsed_ms
        self.window_manager.metrics.avg_processing_latency_ms = round(
            self._total_latency_ms / self._processed_events, 4
        )
        self.window_manager.metrics.last_heartbeat_at = datetime.now(timezone.utc)
        if not assignment.rejected:
            self.window_manager.metrics.last_successful_processing_at = datetime.now(timezone.utc)
        return assignment

    async def finalize_window(
        self,
        *,
        window_id: str,
        current_time_utc: datetime,
        persist: bool = True,
        publish_event: bool = True,
    ) -> tuple[ProcessingWindowRecord, bool]:
        win, newly_finalized = self.window_manager.try_finalize_window(
            window_id=window_id,
            current_time_utc=current_time_utc,
        )
        is_personal = win.data_classification == DataClassification.PERSONAL_RESTRICTED
        if newly_finalized:
            if persist and self.session is not None:
                await self._persist_window(win, is_personal=is_personal)
            if publish_event and self.redis is not None:
                ev_t = (
                    EventType.PERSONAL_MARKET_FLOW_WINDOW_FINALIZED
                    if is_personal
                    else EventType.MARKET_FLOW_WINDOW_FINALIZED
                )
                await self._emit_window_event(
                    ev_t=ev_t,
                    idem=f"win_fin:{win.window_id}",
                    win=win,
                    is_personal=is_personal,
                )
        return win, newly_finalized

    async def _persist_window(self, win: ProcessingWindowRecord, *, is_personal: bool) -> None:
        assert self.session is not None
        win_tbl = PersonalProcessingWindow if is_personal else MarketProcessingWindow
        win_uq = "uq_p_mkt_proc_win_id" if is_personal else "uq_mkt_proc_win_id"
        chk_tbl = PersonalWindowCheckpoint if is_personal else MarketWindowCheckpoint
        chk_uq = "uq_p_mkt_win_chk_wid" if is_personal else "uq_mkt_win_chk_wid"

        stmt = (
            pg_insert(win_tbl)
            .values(
                window_id=win.window_id,
                provider_code=win.provider_code,
                market=win.market,
                exchange=win.exchange,
                scope_key=win.scope_key,
                timeframe=win.timeframe,
                window_start=win.window_start,
                window_end=win.window_end,
                state=win.state.value,
                current_watermark=win.current_watermark,
                received_event_count=win.received_event_count,
                late_event_count=win.late_event_count,
                rebuild_count=win.rebuild_count,
                completeness_pct=win.completeness_pct,
                is_provisional=win.is_provisional,
                calculation_version=win.calculation_version,
                finalized_at=win.finalized_at,
                data_classification=win.data_classification.value,
            )
            .on_conflict_do_update(
                constraint=win_uq,
                set_={
                    "state": win.state.value,
                    "current_watermark": win.current_watermark,
                    "received_event_count": win.received_event_count,
                    "late_event_count": win.late_event_count,
                    "rebuild_count": win.rebuild_count,
                    "completeness_pct": win.completeness_pct,
                    "is_provisional": win.is_provisional,
                    "finalized_at": win.finalized_at,
                },
            )
        )
        await self.session.execute(stmt)

        chk = self.window_manager._checkpoints.get(win.window_id)
        if chk is not None:
            stmt_c = (
                pg_insert(chk_tbl)
                .values(
                    id=chk.checkpoint_id,
                    window_id=chk.window_id,
                    provider_code=chk.provider_code,
                    market=chk.market,
                    timeframe=chk.timeframe,
                    last_event_id=chk.last_event_id,
                    last_event_timestamp=chk.last_event_timestamp,
                    watermark=chk.watermark,
                )
                .on_conflict_do_update(
                    constraint=chk_uq,
                    set_={
                        "last_event_id": chk.last_event_id,
                        "last_event_timestamp": chk.last_event_timestamp,
                        "watermark": chk.watermark,
                    },
                )
            )
            await self.session.execute(stmt_c)

        for reb in self.window_manager.list_rebuilds():
            if reb.window_id == win.window_id:
                self.session.add(
                    MarketWindowRebuildHistory(
                        id=reb.rebuild_id,
                        window_id=reb.window_id,
                        trigger_event_id=reb.trigger_event_id,
                        previous_version=reb.previous_version,
                        new_version=reb.new_version,
                        reason=reb.reason,
                        data_classification=reb.data_classification.value,
                    )
                )
        await self.session.commit()

    async def _publish_window_event(
        self, assignment: EventAssignmentResult, *, is_personal: bool
    ) -> None:
        win = assignment.window
        if assignment.requires_rebuild:
            ev_t = (
                EventType.PERSONAL_MARKET_FLOW_WINDOW_REBUILT
                if is_personal
                else EventType.MARKET_FLOW_WINDOW_REBUILT
            )
        elif win.received_event_count == 1:
            ev_t = (
                EventType.PERSONAL_MARKET_FLOW_WINDOW_OPENED
                if is_personal
                else EventType.MARKET_FLOW_WINDOW_OPENED
            )
        else:
            ev_t = (
                EventType.PERSONAL_MARKET_FLOW_WINDOW_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_WINDOW_UPDATED
            )
        await self._emit_window_event(
            ev_t=ev_t,
            idem=f"win_ev:{ev_t.value}:{win.window_id}:{win.received_event_count}:{win.rebuild_count}",
            win=win,
            is_personal=is_personal,
        )

    async def _emit_window_event(
        self,
        *,
        ev_t: EventType,
        idem: str,
        win: ProcessingWindowRecord,
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        if idem in self._published_keys:
            return
        event = AgentEvent(
            event_type=ev_t,
            schema_version="1.0.0",
            source_agent_id=win.provider_code,
            idempotency_key=idem,
            payload={
                "window_id": win.window_id,
                "market": win.market,
                "exchange": win.exchange,
                "timeframe": win.timeframe,
                "state": win.state.value,
                "watermark": win.current_watermark.isoformat() if win.current_watermark else None,
                "received_event_count": win.received_event_count,
                "data_classification": win.data_classification.value,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal window event to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem)

    def health_summary(self) -> dict[str, Any]:
        workers = self.list_workers()
        degraded = self.backpressure.is_degraded or any(
            w.state == WorkerState.DEGRADED for w in workers
        )
        running_cnt = sum(1 for w in workers if w.state == WorkerState.RUNNING)
        if workers and running_cnt == 0 and not degraded:
            overall = "degraded"
        elif degraded:
            overall = "degraded"
        else:
            overall = "healthy"
        return {
            "status": overall,
            "workers_registered": len(workers),
            "workers_running": running_cnt,
            "backpressure_degraded": self.backpressure.is_degraded,
            "in_flight": self.backpressure.in_flight,
            "metrics": self.window_manager.metrics.model_dump(mode="json"),
        }
