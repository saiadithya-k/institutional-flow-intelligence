"""HistoricalReplayService coordinating M2.4.4 replay, recovery, comparison, and isolation."""

from datetime import datetime, timezone
import time
from typing import Any, Awaitable, Callable
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import (
    DataAccessDeniedError,
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.replay.comparison import compare_replay_outputs
from app.market_data.replay.dependency import compute_affected_downstream_stages
from app.market_data.replay.enums import (
    PartitionStatus,
    PromotionStatus,
    ReplayMode,
    ReplayState,
    VersionReproducibilityMode,
)
from app.market_data.replay.models import (
    MarketReplayAuditHistory,
    MarketReplayCheckpoint,
    MarketReplayComparison,
    MarketReplayJob,
    MarketReplayPartition,
    MarketReplayResult,
    PersonalReplayCheckpoint,
    PersonalReplayJob,
)
from app.market_data.replay.ordering import build_ordering_key, sort_historical_events
from app.market_data.replay.reproducibility import CalculationVersionRegistry
from app.market_data.replay.resource_control import ReplayResourceController
from app.market_data.replay.schemas import (
    CalculationVersionManifest,
    ReplayAuditRecord,
    ReplayCheckpointRecord,
    ReplayComparisonReport,
    ReplayCoverageSummary,
    ReplayEventRecord,
    ReplayJobCreateRequest,
    ReplayJobRecord,
    ReplayPartitionRecord,
    ReplayRangeFilter,
    ReplayResultRecord,
)
from app.market_data.scheduler.backpressure import BackpressureController
from app.market_data.scheduler.calendars import MarketCalendarResolver

CheckpointHook = Callable[[ReplayCheckpointRecord], Awaitable[None]]


class HistoricalReplayService:
    """Controlled historical replay, recovery, dependency rebuild, and comparison service."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        orchestration_service: IntelligencePipelineService | None = None,
        orchestration_factory: Callable[[], IntelligencePipelineService] | None = None,
        calendar: MarketCalendarResolver | None = None,
        version_registry: CalculationVersionRegistry | None = None,
        live_backpressure: BackpressureController | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.orchestration = orchestration_service or IntelligencePipelineService(
            policy_service=policy_service
        )
        # Gives each replay its own engines, so old trades never mix with live results.
        self._orchestration_factory = orchestration_factory
        self._replay_orchestrations: dict[UUID, IntelligencePipelineService] = {}
        self.calendar = calendar or MarketCalendarResolver()
        self.version_registry = version_registry or CalculationVersionRegistry()
        self.resource_controller = ReplayResourceController(live_backpressure=live_backpressure)
        self.session = session
        self.redis = redis_client

        self._event_store: list[ReplayEventRecord] = []
        self._jobs: dict[UUID, ReplayJobRecord] = {}
        self._checkpoints: dict[UUID, list[ReplayCheckpointRecord]] = {}
        self._partitions: dict[UUID, list[ReplayPartitionRecord]] = {}
        self._results: dict[UUID, list[ReplayResultRecord]] = {}
        self._comparisons: dict[UUID, ReplayComparisonReport] = {}
        self._audits: dict[UUID, list[ReplayAuditRecord]] = {}
        self._processed_keys: set[tuple[UUID, str]] = set()
        self._published_keys = RecentKeys()

    def register_historical_events(self, events: list[ReplayEventRecord]) -> None:
        """Seed or append persisted historical source events for replay."""
        self._event_store.extend(events)

    def _orchestration_for(self, replay_id: UUID) -> IntelligencePipelineService:
        if self._orchestration_factory is None:
            return self.orchestration
        if replay_id not in self._replay_orchestrations:
            self._replay_orchestrations[replay_id] = self._orchestration_factory()
        return self._replay_orchestrations[replay_id]

    def _is_personal(
        self,
        *,
        scope: DataAccessScope,
        classification: DataClassification,
        provider_code: str,
    ) -> bool:
        return (
            scope == DataAccessScope.PERSONAL
            or classification == DataClassification.PERSONAL_RESTRICTED
            or provider_code.strip().upper() == "UPSTOX"
        )

    def _enforce_entitlement(
        self,
        *,
        provider_code: str,
        scope: DataAccessScope,
        classification: DataClassification,
        purposes: list[DataPurpose],
    ) -> bool:
        is_personal = self._is_personal(
            scope=scope, classification=classification, provider_code=provider_code
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=purposes,
            target_scope=scope,
            target_is_shared_pipeline=not is_personal,
        )
        return is_personal

    def _query_matching_events(self, filters: ReplayRangeFilter, *, limit: int) -> list[ReplayEventRecord]:
        matched: list[ReplayEventRecord] = []
        for ev in self._event_store:
            if ev.provider_code.upper() != filters.provider_code:
                continue
            if filters.market and ev.market.upper() != filters.market:
                continue
            if filters.exchange and ev.exchange.upper() != filters.exchange:
                continue
            if filters.instrument_id and ev.instrument_id != filters.instrument_id:
                continue
            if filters.sector and ev.sector != filters.sector:
                continue
            if filters.asset_class and ev.asset_class != filters.asset_class:
                continue
            if filters.event_category and ev.event_category != filters.event_category:
                continue
            if filters.timeframe and ev.timeframe != filters.timeframe:
                continue
            if ev.source_timestamp is not None:
                if ev.source_timestamp < filters.start_timestamp or ev.source_timestamp > filters.end_timestamp:
                    continue
            matched.append(ev)
            if len(matched) >= limit:
                break
        return matched

    def get_coverage(
        self,
        *,
        provider_code: str,
        market: str | None = None,
        timeframe: str = "1m",
        scope: DataAccessScope = DataAccessScope.TEAM,
    ) -> ReplayCoverageSummary:
        provider = provider_code.strip().upper()
        is_personal = provider == "UPSTOX" or scope == DataAccessScope.PERSONAL
        if is_personal and scope != DataAccessScope.PERSONAL:
            return ReplayCoverageSummary(provider_code=provider, market=market, timeframe=timeframe)
        events = [
            e
            for e in self._event_store
            if e.provider_code.upper() == provider
            and (market is None or e.market.upper() == market.upper())
            and e.timeframe == timeframe
            and e.source_timestamp is not None
        ]
        if not events:
            return ReplayCoverageSummary(provider_code=provider, market=market, timeframe=timeframe)
        ts_list = [e.source_timestamp for e in events if e.source_timestamp is not None]
        return ReplayCoverageSummary(
            provider_code=provider,
            market=market,
            timeframe=timeframe,
            available_events=len(events),
            earliest_timestamp=min(ts_list),
            latest_timestamp=max(ts_list),
            available_versions=self.version_registry.list_supported().get("scoring_version", []),
        )

    def _record_audit(
        self,
        *,
        replay_id: UUID,
        action: str,
        actor: str,
        previous_state: ReplayState | None,
        new_state: ReplayState | None,
        details: dict[str, Any] | None = None,
    ) -> ReplayAuditRecord:
        rec = ReplayAuditRecord(
            replay_id=replay_id,
            action=action,
            actor=actor,
            previous_state=previous_state.value if previous_state else None,
            new_state=new_state.value if new_state else None,
            details=details or {},
        )
        self._audits.setdefault(replay_id, []).append(rec)
        return rec

    async def _emit_replay_event(
        self,
        *,
        event_type: EventType,
        replay_id: UUID,
        provider_code: str,
        payload: dict[str, Any],
        is_personal: bool,
        idem_suffix: str,
    ) -> None:
        if self.redis is None:
            return
        idem_key = f"replay:{replay_id}:{event_type.value}:{idem_suffix}"
        if idem_key in self._published_keys:
            return
        stream = (
            f"ifi:personal:replay.{provider_code.lower()}"
            if is_personal
            else f"ifi:replay.{provider_code.lower()}"
        )
        ev = AgentEvent(
            event_type=event_type,
            source_agent_id="historical_replay_engine",
            correlation_id=str(replay_id),
            payload={
                "replay_id": str(replay_id),
                "is_replay": True,
                "provider_code": provider_code,
                **payload,
            },
        )
        await self.redis.xadd(stream, ev.to_stream_fields())
        self._published_keys.add(idem_key)

    async def create_job(self, req: ReplayJobCreateRequest) -> ReplayJobRecord:
        """Validate entitlement, range, mode eligibility, and reproducibility before creating a job."""
        is_personal = self._enforce_entitlement(
            provider_code=req.filters.provider_code,
            scope=req.access_scope,
            classification=req.data_classification,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.BACKTESTING, DataPurpose.STORAGE],
        )

        # Mode-specific boundary checks
        if req.mode == ReplayMode.INSTRUMENT_REPLAY and not req.filters.instrument_id:
            raise ValueError("INSTRUMENT_REPLAY requires filters.instrument_id.")
        if req.mode == ReplayMode.MARKET_REPLAY and not req.filters.market:
            raise ValueError("MARKET_REPLAY requires filters.market.")
        if req.mode == ReplayMode.SECTOR_REPLAY and not req.filters.sector:
            raise ValueError("SECTOR_REPLAY requires filters.sector.")
        if req.mode == ReplayMode.DEPENDENCY_REBUILD and req.trigger_stage is None:
            raise ValueError("DEPENDENCY_REBUILD requires trigger_stage.")

        candidates = self._query_matching_events(
            req.filters, limit=req.resource_limits.max_query_limit
        )
        if not candidates and req.mode != ReplayMode.PIPELINE_RECOVERY:
            raise ValueError("No historical source events available in requested range.")

        hist_manifest = next((e.original_versions for e in candidates if e.original_versions), None)
        repro_ok, resolved_versions, repro_reason = self.version_registry.resolve_versions(
            mode=req.reproducibility_mode,
            requested=req.requested_versions,
            historical_manifest=hist_manifest,
        )

        affected: list[str] = []
        if req.mode == ReplayMode.DEPENDENCY_REBUILD and req.trigger_stage is not None:
            affected = [
                s.value for s in compute_affected_downstream_stages(trigger_stage=req.trigger_stage)
            ]
        elif req.target_stages:
            affected = [s.value for s in req.target_stages]

        initial_state = ReplayState.PENDING if repro_ok else ReplayState.NON_REPRODUCIBLE
        job = ReplayJobRecord(
            mode=req.mode,
            state=initial_state,
            reproducibility_mode=req.reproducibility_mode,
            filters=req.filters,
            resource_limits=req.resource_limits,
            calculation_versions=resolved_versions,
            affected_stages=affected,
            source_event_count=len(candidates),
            backlog_count=len(candidates),
            operator=req.operator,
            reason=req.reason,
            failure_reason=repro_reason,
            access_scope=DataAccessScope.PERSONAL if is_personal else req.access_scope,
            data_classification=(
                DataClassification.PERSONAL_RESTRICTED if is_personal else req.data_classification
            ),
        )
        self._jobs[job.replay_id] = job
        self._checkpoints[job.replay_id] = []
        self._results[job.replay_id] = []
        self._record_audit(
            replay_id=job.replay_id,
            action="JOB_CREATED",
            actor=req.operator,
            previous_state=None,
            new_state=initial_state,
            details={"mode": req.mode.value, "reproducibility": req.reproducibility_mode.value},
        )
        await self._persist_job(job, is_personal=is_personal)
        return job

    async def execute_job(
        self,
        replay_id: UUID,
        *,
        actor: str = "system",
        crash_after_events: int | None = None,
        checkpoint_hook: CheckpointHook | None = None,
    ) -> ReplayJobRecord:
        """Execute or resume a historical replay job from its last committed checkpoint."""
        job = self._jobs.get(replay_id)
        if job is None:
            raise KeyError(f"Replay job {replay_id} not found.")
        if job.state == ReplayState.NON_REPRODUCIBLE:
            raise ValueError(job.failure_reason or "Job is marked NON_REPRODUCIBLE.")
        if job.state == ReplayState.CANCELLED:
            raise ValueError("Cancelled replay job cannot be resumed; use restart.")

        is_personal = self._enforce_entitlement(
            provider_code=job.filters.provider_code,
            scope=job.access_scope,
            classification=job.data_classification,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.BACKTESTING, DataPurpose.STORAGE],
        )

        market_key = job.filters.market or "ALL"
        self.resource_controller.acquire_market_slot(market_key, replay_id, job.resource_limits)
        prev_state = job.state
        job.state = ReplayState.RUNNING
        if job.started_at is None:
            job.started_at = datetime.now(timezone.utc)
        self._record_audit(
            replay_id=replay_id,
            action="JOB_STARTED" if prev_state == ReplayState.PENDING else "JOB_RESUMED",
            actor=actor,
            previous_state=prev_state,
            new_state=ReplayState.RUNNING,
        )
        await self._emit_replay_event(
            event_type=(
                EventType.PERSONAL_MARKET_FLOW_REPLAY_STARTED
                if is_personal
                else EventType.MARKET_FLOW_REPLAY_STARTED
            ),
            replay_id=replay_id,
            provider_code=job.filters.provider_code,
            payload={"mode": job.mode.value, "state": job.state.value},
            is_personal=is_personal,
            idem_suffix=f"start:{prev_state.value}",
        )

        try:
            raw_events = self._query_matching_events(
                job.filters, limit=job.resource_limits.max_query_limit
            )
            # Partition by market so cross-market ordering assumptions never happen
            by_market: dict[str, list[ReplayEventRecord]] = {}
            for ev in raw_events:
                by_market.setdefault(ev.market.upper(), []).append(ev)

            ordered_all: list[ReplayEventRecord] = []
            for mkt in sorted(by_market.keys()):
                batch = sort_historical_events(by_market[mkt])
                job.duplicate_skipped_count += len(batch.duplicate_event_ids)
                job.out_of_order_count += len(batch.out_of_order_event_ids)
                job.sequence_ambiguity_count += len(batch.sequence_ambiguity_event_ids)
                job.failed_count += len(batch.rejected_missing_timestamp_ids)
                ordered_all.extend(batch.ordered_events)

                part = ReplayPartitionRecord(
                    replay_id=replay_id,
                    partition_key=f"{mkt}:{job.filters.timeframe}",
                    market=mkt,
                    instrument_id=job.filters.instrument_id,
                    status=PartitionStatus.RUNNING,
                    event_count=len(batch.ordered_events),
                )
                self._partitions.setdefault(replay_id, []).append(part)

            t_start = time.perf_counter()
            events_in_run = 0
            batch_size = job.resource_limits.batch_size
            for i in range(0, len(ordered_all), batch_size):
                if job.state == ReplayState.CANCELLED:
                    break
                if job.state == ReplayState.PAUSED:
                    break

                # Recheck entitlement & duration on each batch
                self._enforce_entitlement(
                    provider_code=job.filters.provider_code,
                    scope=job.access_scope,
                    classification=job.data_classification,
                    purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
                )
                self.resource_controller.check_duration(job.started_at, job.resource_limits)
                await self.resource_controller.apply_throttling_and_live_priority(job.resource_limits)

                chunk = ordered_all[i : i + batch_size]
                last_ev: ReplayEventRecord | None = None
                for ev in chunk:
                    if (replay_id, ev.event_id) in self._processed_keys:
                        continue
                    if crash_after_events is not None and events_in_run >= crash_after_events:
                        raise RuntimeError("Simulated crash during replay processing.")

                    assert ev.source_timestamp is not None
                    ws, we = self.calendar.get_window_bounds(
                        event_timestamp_utc=ev.source_timestamp,
                        timeframe=ev.timeframe,
                        market=ev.market,
                    )
                    inst_int: int | None = None
                    if ev.instrument_id is not None and str(ev.instrument_id).isdigit():
                        inst_int = int(ev.instrument_id)
                    ctx = PipelineExecutionContext(
                        pipeline_run_id=uuid4(),
                        event_id=ev.event_id,
                        correlation_id=str(replay_id),
                        provider_code=ev.provider_code,
                        market=ev.market,
                        exchange=ev.exchange,
                        instrument_id=inst_int,
                        timeframe=ev.timeframe,
                        evaluation_cutoff=we,
                        event_timestamp=ev.source_timestamp,
                        window_start=ws,
                        window_end=we,
                        trigger_source=f"historical_replay:{replay_id}",
                        access_scope=job.access_scope,
                        data_classification=job.data_classification,
                    )
                    pipe_run = await self._orchestration_for(replay_id).run_pipeline(
                        context=ctx,
                        initial_payload={**ev.payload, "is_replay": True, "replay_id": str(replay_id)},
                        persist=False,
                        publish_event=False,
                    )
                    out_record = ReplayResultRecord(
                        replay_id=replay_id,
                        pipeline_run_id=pipe_run.pipeline_run_id,
                        event_id=ev.event_id,
                        correlation_id=replay_id,
                        market=ev.market,
                        exchange=ev.exchange,
                        instrument_id=ev.instrument_id,
                        sector=ev.sector,
                        timeframe=ev.timeframe,
                        window_start=ws,
                        window_end=we,
                        source_timestamp=ev.source_timestamp,
                        provider_code=ev.provider_code,
                        calculation_versions=job.calculation_versions,
                        outputs=ev.payload.get("metrics", {"pipeline_state": pipe_run.state.value}),
                        access_scope=job.access_scope,
                        data_classification=job.data_classification,
                    )
                    self._results.setdefault(replay_id, []).append(out_record)
                    self._processed_keys.add((replay_id, ev.event_id))
                    job.processed_count += 1
                    events_in_run += 1
                    last_ev = ev

                if last_ev is not None:
                    job.state = ReplayState.CHECKPOINTING
                    chk = ReplayCheckpointRecord(
                        replay_id=replay_id,
                        mode=job.mode,
                        source_stream_or_table=last_ev.source_stream_or_table,
                        last_event_id=last_ev.event_id,
                        last_event_timestamp=last_ev.source_timestamp,
                        last_ordering_key=build_ordering_key(last_ev),
                        current_stage=job.affected_stages[-1] if job.affected_stages else "signal_generation",
                        window_position=last_ev.source_timestamp,
                        completed_stage_ids=job.affected_stages,
                        calculation_versions=job.calculation_versions,
                        source_watermark=last_ev.source_timestamp,
                        processed_count=job.processed_count,
                        failed_count=job.failed_count,
                        data_classification=job.data_classification,
                    )
                    if checkpoint_hook is not None:
                        await checkpoint_hook(chk)
                    self._checkpoints.setdefault(replay_id, []).append(chk)
                    await self._persist_checkpoint(chk, is_personal=is_personal)
                    await self._emit_replay_event(
                        event_type=(
                            EventType.PERSONAL_MARKET_FLOW_REPLAY_CHECKPOINTED
                            if is_personal
                            else EventType.MARKET_FLOW_REPLAY_CHECKPOINTED
                        ),
                        replay_id=replay_id,
                        provider_code=job.filters.provider_code,
                        payload={"checkpoint_id": str(chk.checkpoint_id), "processed_count": job.processed_count},
                        is_personal=is_personal,
                        idem_suffix=f"chk:{chk.checkpoint_id}",
                    )
                    job.state = ReplayState.RUNNING

            elapsed = max(time.perf_counter() - t_start, 1e-6)
            job.throughput_eps = round(events_in_run / elapsed, 2)
            job.backlog_count = max(0, len(ordered_all) - job.processed_count)

            if job.state == ReplayState.RUNNING:
                job.state = (
                    ReplayState.COMPLETED_WITH_ERRORS
                    if job.failed_count > 0
                    else ReplayState.COMPLETED
                )
                job.completed_at = datetime.now(timezone.utc)
                self._replay_orchestrations.pop(replay_id, None)
                for p in self._partitions.get(replay_id, []):
                    p.status = PartitionStatus.COMPLETED
                    p.processed_count = p.event_count
                await self._emit_replay_event(
                    event_type=(
                        EventType.PERSONAL_MARKET_FLOW_REPLAY_COMPLETED
                        if is_personal
                        else EventType.MARKET_FLOW_REPLAY_COMPLETED
                    ),
                    replay_id=replay_id,
                    provider_code=job.filters.provider_code,
                    payload={"state": job.state.value, "processed_count": job.processed_count},
                    is_personal=is_personal,
                    idem_suffix="completed",
                )
        except Exception as exc:
            job.state = ReplayState.FAILED
            job.failure_reason = str(exc)
            self._record_audit(
                replay_id=replay_id,
                action="JOB_FAILED",
                actor=actor,
                previous_state=ReplayState.RUNNING,
                new_state=ReplayState.FAILED,
                details={"error": str(exc)},
            )
            await self._persist_job(job, is_personal=is_personal)
            raise
        finally:
            self.resource_controller.release_market_slot(market_key, replay_id)

        await self._persist_job(job, is_personal=is_personal)
        return job

    async def pause_job(self, replay_id: UUID, *, actor: str = "system") -> ReplayJobRecord:
        job = self._require_job(replay_id)
        prev = job.state
        job.state = ReplayState.PAUSED
        self._record_audit(
            replay_id=replay_id, action="JOB_PAUSED", actor=actor, previous_state=prev, new_state=ReplayState.PAUSED
        )
        return job

    async def cancel_job(self, replay_id: UUID, *, actor: str = "system") -> ReplayJobRecord:
        job = self._require_job(replay_id)
        prev = job.state
        job.state = ReplayState.CANCELLED
        self._replay_orchestrations.pop(replay_id, None)
        job.completed_at = datetime.now(timezone.utc)
        self._record_audit(
            replay_id=replay_id,
            action="JOB_CANCELLED",
            actor=actor,
            previous_state=prev,
            new_state=ReplayState.CANCELLED,
        )
        return job

    async def restart_job(self, replay_id: UUID, *, actor: str = "system") -> ReplayJobRecord:
        """Reset processed keys/counts and restart replay from the beginning."""
        job = self._require_job(replay_id)
        prev = job.state
        self._processed_keys = {k for k in self._processed_keys if k[0] != replay_id}
        self._results[replay_id] = []
        # The old engines remember the first attempt's trades and would treat them as duplicates.
        self._replay_orchestrations.pop(replay_id, None)
        job.processed_count = 0
        job.failed_count = 0
        job.failure_reason = None
        job.state = ReplayState.PENDING
        self._record_audit(
            replay_id=replay_id,
            action="JOB_RESTARTED",
            actor=actor,
            previous_state=prev,
            new_state=ReplayState.PENDING,
        )
        return await self.execute_job(replay_id, actor=actor)

    def compare_job_outputs(
        self,
        *,
        replay_id: UUID,
        original_outputs: dict[str, Any],
        tolerance: float = 1e-4,
        version_changed: bool = False,
        input_corrected: bool = False,
    ) -> ReplayComparisonReport:
        """Compare original vs replayed outputs after verifying entitlement."""
        job = self._require_job(replay_id)
        self._enforce_entitlement(
            provider_code=job.filters.provider_code,
            scope=job.access_scope,
            classification=job.data_classification,
            purposes=[DataPurpose.ANALYTICS],
        )
        results = self._results.get(replay_id, [])
        replayed_outputs: dict[str, Any] = {}
        for r in results:
            replayed_outputs.update(r.outputs)
        report = compare_replay_outputs(
            replay_id=replay_id,
            original_outputs=original_outputs,
            replayed_outputs=replayed_outputs,
            tolerance=tolerance,
            version_changed=version_changed,
            input_corrected=input_corrected,
        )
        self._comparisons[replay_id] = report
        return report

    def promote_results(
        self,
        *,
        replay_id: UUID,
        actor: str,
        target_scope: DataAccessScope = DataAccessScope.TEAM,
    ) -> PromotionStatus:
        """Explicitly promote validated replay results; blocks personal->shared promotion."""
        job = self._require_job(replay_id)
        is_personal = self._is_personal(
            scope=job.access_scope,
            classification=job.data_classification,
            provider_code=job.filters.provider_code,
        )
        if is_personal and target_scope != DataAccessScope.PERSONAL:
            job.promotion_status = PromotionStatus.DENIED
            self._record_audit(
                replay_id=replay_id,
                action="PROMOTION_DENIED",
                actor=actor,
                previous_state=job.state,
                new_state=job.state,
                details={"reason": "PERSONAL_RESTRICTED cannot be promoted to shared scope"},
            )
            enforce_shared_pipeline_access(
                self.policy_service,
                job.filters.provider_code,
                purposes=[DataPurpose.DASHBOARD_DISPLAY],
                target_scope=target_scope,
                target_is_shared_pipeline=True,
            )
        self._enforce_entitlement(
            provider_code=job.filters.provider_code,
            scope=target_scope,
            classification=job.data_classification,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
        )
        now = datetime.now(timezone.utc)
        job.promotion_status = PromotionStatus.PROMOTED
        for r in self._results.get(replay_id, []):
            r.promotion_status = PromotionStatus.PROMOTED
            r.promoted_at = now
            r.promoted_by = actor
        self._record_audit(
            replay_id=replay_id,
            action="RESULTS_PROMOTED",
            actor=actor,
            previous_state=job.state,
            new_state=job.state,
            details={"target_scope": target_scope.value},
        )
        return PromotionStatus.PROMOTED

    def _require_job(self, replay_id: UUID) -> ReplayJobRecord:
        job = self._jobs.get(replay_id)
        if job is None:
            raise KeyError(f"Replay job {replay_id} not found.")
        return job

    def get_job(self, replay_id: UUID, *, scope: DataAccessScope = DataAccessScope.TEAM) -> ReplayJobRecord | None:
        job = self._jobs.get(replay_id)
        if job is None:
            return None
        if scope != DataAccessScope.PERSONAL and job.data_classification == DataClassification.PERSONAL_RESTRICTED:
            return None
        return job

    def list_jobs(self, *, scope: DataAccessScope = DataAccessScope.TEAM) -> list[ReplayJobRecord]:
        items = list(self._jobs.values())
        if scope != DataAccessScope.PERSONAL:
            items = [j for j in items if j.data_classification != DataClassification.PERSONAL_RESTRICTED]
        return items

    def list_checkpoints(
        self, replay_id: UUID, *, scope: DataAccessScope = DataAccessScope.TEAM
    ) -> list[ReplayCheckpointRecord]:
        if self.get_job(replay_id, scope=scope) is None:
            return []
        return list(self._checkpoints.get(replay_id, []))

    def get_comparison(
        self, replay_id: UUID, *, scope: DataAccessScope = DataAccessScope.TEAM
    ) -> ReplayComparisonReport | None:
        if self.get_job(replay_id, scope=scope) is None:
            return None
        return self._comparisons.get(replay_id)

    def health_summary(self) -> dict[str, Any]:
        jobs = list(self._jobs.values())
        return {
            "status": "healthy",
            "total_jobs": len(jobs),
            "running_jobs": sum(1 for j in jobs if j.state == ReplayState.RUNNING),
            "completed_jobs": sum(1 for j in jobs if j.state == ReplayState.COMPLETED),
            "failed_jobs": sum(1 for j in jobs if j.state == ReplayState.FAILED),
            "live_priority_yields": self.resource_controller.live_priority_yields,
            "supported_versions": self.version_registry.list_supported(),
        }

    async def _persist_job(self, job: ReplayJobRecord, *, is_personal: bool) -> None:
        if self.session is None:
            return
        model = PersonalReplayJob if is_personal else MarketReplayJob
        stmt = (
            pg_insert(model)
            .values(
                id=uuid4(),
                replay_id=job.replay_id,
                mode=job.mode.value,
                state=job.state.value,
                reproducibility_mode=job.reproducibility_mode.value,
                provider_code=job.filters.provider_code,
                market=job.filters.market,
                exchange=job.filters.exchange,
                instrument_id=job.filters.instrument_id,
                sector=job.filters.sector,
                timeframe=job.filters.timeframe,
                start_timestamp=job.filters.start_timestamp,
                end_timestamp=job.filters.end_timestamp,
                source_event_count=job.source_event_count,
                processed_count=job.processed_count,
                failed_count=job.failed_count,
                calculation_versions=job.calculation_versions.model_dump(mode="json"),
                resource_limits=job.resource_limits.model_dump(mode="json"),
                promotion_status=job.promotion_status.value,
                operator=job.operator,
                reason=job.reason,
                failure_reason=job.failure_reason,
                access_scope=job.access_scope.value,
                data_classification=job.data_classification.value,
                started_at=job.started_at,
                completed_at=job.completed_at,
            )
            .on_conflict_do_update(
                index_elements=["replay_id"],
                set_={
                    "state": job.state.value,
                    "processed_count": job.processed_count,
                    "failed_count": job.failed_count,
                    "promotion_status": job.promotion_status.value,
                    "failure_reason": job.failure_reason,
                    "completed_at": job.completed_at,
                },
            )
        )
        await self.session.execute(stmt)
        await self.session.commit()

    async def _persist_checkpoint(self, chk: ReplayCheckpointRecord, *, is_personal: bool) -> None:
        if self.session is None:
            return
        model = PersonalReplayCheckpoint if is_personal else MarketReplayCheckpoint
        stmt = pg_insert(model).values(
            id=uuid4(),
            checkpoint_id=chk.checkpoint_id,
            replay_id=chk.replay_id,
            mode=chk.mode.value,
            source_stream_or_table=chk.source_stream_or_table,
            last_event_id=chk.last_event_id,
            last_event_timestamp=chk.last_event_timestamp,
            last_ordering_key=chk.last_ordering_key,
            current_stage=chk.current_stage,
            window_position=chk.window_position,
            completed_stage_ids=chk.completed_stage_ids,
            calculation_versions=chk.calculation_versions.model_dump(mode="json"),
            configuration_version=chk.configuration_version,
            source_watermark=chk.source_watermark,
            processed_count=chk.processed_count,
            failed_count=chk.failed_count,
            checkpoint_timestamp=chk.checkpoint_timestamp,
            data_classification=chk.data_classification.value,
        )
        await self.session.execute(stmt)
        await self.session.commit()
