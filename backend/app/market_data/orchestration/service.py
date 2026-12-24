"""Fail-closed service connecting M2.3.1-M2.3.8 engines with isolated DB & Redis events."""

import asyncio
from contextlib import AsyncExitStack
import copy
from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.flow.service import insert_trades
from app.market_data.orchestration.engine_stages import (
    INTERNAL_KEYS,
    RUN_HELD_KEY,
    RUN_SAVE_TRADES_KEY,
    RUN_SESSION_KEY,
    WINDOW_CLOSE_KEY,
    PipelineEngines,
    build_engine_stage_registry,
)
from app.market_data.orchestration.enums import (
    PipelineStageName,
    PipelineState,
    StageState,
)
from app.market_data.orchestration.models import (
    MarketPipelineRun,
    MarketPipelineStageRun,
    PersonalPipelineRun,
    PersonalPipelineStageRun,
)
from app.market_data.orchestration.orchestrator import IntelligencePipelineOrchestrator
from app.market_data.orchestration.schemas import (
    OrchestrationMetrics,
    PipelineExecutionContext,
    PipelineRunRecord,
)
from app.market_data.orchestration.stage_registry import StageRegistry
from app.market_data.orchestration.state_store import HeldResults, save_state

logger = logging.getLogger(__name__)

# Wait this long after a window ends, so trades still on their way are counted first.
QUIET_WINDOW_GRACE = timedelta(seconds=10)


def build_default_stage_registry() -> StageRegistry:
    """Placeholder handlers that do no analysis, for testing the orchestrator on its own.

    The running app uses `build_engine_stage_registry` instead.
    """
    reg = StageRegistry()
    for st in PipelineStageName:
        async def _default_handler(
            ctx: PipelineExecutionContext,
            bag: dict[str, Any],
            _stage: str = st.value,
        ) -> dict[str, Any]:
            return {"stage": _stage, "provider": ctx.provider_code, "status": "ok"}

        reg.register(st, _default_handler)
    return reg


class IntelligencePipelineService:
    """Orchestrates entitlement checks, pipeline execution, persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        orchestrator: IntelligencePipelineOrchestrator | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
        engines: PipelineEngines | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.engines = engines
        self.orchestrator = orchestrator or IntelligencePipelineOrchestrator(
            stage_registry=(
                build_engine_stage_registry(engines)
                if engines is not None
                else build_default_stage_registry()
            )
        )
        self.session = session
        self.session_factory = session_factory
        # The engines hold shared state between stages, so their runs go one at a time.
        self._engine_lock = asyncio.Lock()
        self._held = HeldResults()
        self.rejected_trades: int = 0
        self.redis = redis_client
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    def _enforce_context_policy(self, ctx: PipelineExecutionContext) -> bool:
        is_personal = (
            ctx.data_classification == DataClassification.PERSONAL_RESTRICTED
            or ctx.access_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            ctx.provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=ctx.access_scope,
            target_is_shared_pipeline=not is_personal,
        )
        return is_personal

    async def run_pipeline(
        self,
        *,
        context: PipelineExecutionContext,
        initial_payload: dict[str, Any] | None = None,
        persist: bool = True,
        publish_event: bool = True,
        hold_results: bool = False,
    ) -> PipelineRunRecord:
        """Run one event through the stages.

        With `hold_results`, the caller must call `save_held_results` before it treats the event as
        done. This saves the results of many events in one step instead of one by one.
        """
        is_personal = self._enforce_context_policy(context)
        if publish_event and self.redis is not None:
            await self._emit_event(
                ev_type=(
                    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STARTED
                    if is_personal
                    else EventType.MARKET_FLOW_PIPELINE_STARTED
                ),
                idem_key=f"pipe_start:{context.pipeline_run_id}",
                ctx=context,
                payload={"state": PipelineState.RUNNING.value},
                is_personal=is_personal,
            )

        if self.engines is None:
            run = await self.orchestrator.execute(context=context, initial_payload=initial_payload)
            if persist and self.session is not None:
                await self._persist_run(run, is_personal=is_personal)
        else:
            run = await self._run_with_engines(
                context,
                {k: v for k, v in (initial_payload or {}).items() if k not in INTERNAL_KEYS},
                persist=persist,
                is_personal=is_personal,
                hold_results=hold_results,
            )
        if publish_event and self.redis is not None:
            await self._publish_run_events(run, is_personal=is_personal)
        return run

    async def _run_with_engines(
        self,
        context: PipelineExecutionContext,
        payload: dict[str, Any],
        *,
        persist: bool,
        is_personal: bool,
        hold_results: bool = False,
    ) -> PipelineRunRecord:
        async with self._engine_lock, AsyncExitStack() as stack:
            session = self.session
            if persist and session is None and self.session_factory is not None:
                session = await stack.enter_async_context(self.session_factory())
            if persist and session is not None:
                payload[RUN_SESSION_KEY] = session
                payload[RUN_SAVE_TRADES_KEY] = self._save_held_trades
                if hold_results and self.session_factory is not None:
                    payload[RUN_HELD_KEY] = self._held
            run = await self.orchestrator.execute(context=context, initial_payload=payload)
            # A repeated event returns the earlier run, which is already saved.
            is_new = run.pipeline_run_id == context.pipeline_run_id
            if persist and session is not None and is_new and self._worth_saving(run):
                await session.rollback()  # Clears a transaction left broken by a failed stage.
                await self._persist_run(run, is_personal=is_personal, session=session)
            return run

    async def save_held_results(self) -> None:
        """Save what `hold_results` held back. It stays held if the database is down."""
        held = self._held
        if self.session_factory is None or not (held.trades or held.leaderboards or held.state):
            return
        async with self._engine_lock:
            await self._save_held_trades()
            async with self.session_factory() as session:
                try:
                    if self.engines is not None and held.leaderboards:
                        boards = copy.copy(self.engines.leaderboard)
                        boards.session = session
                        for snapshot in held.leaderboards.values():
                            await boards._persist_snapshot(snapshot, is_personal=False, commit=False)
                    await save_state(session, held.state.values())
                    await session.commit()
                except (DataError, IntegrityError) as exc:
                    # Trying again cannot fix this, and it must not block the trades that follow.
                    await session.rollback()
                    logger.error("Some pipeline results could not be saved: %s", exc.orig)
            held.leaderboards.clear()
            held.state.clear()

    async def _save_held_trades(self) -> None:
        trades = self._held.trades
        count = len(trades)
        if count and self.session_factory is not None:
            async with self.session_factory() as session:
                self.rejected_trades += await insert_trades(session, trades[:count])
            del trades[:count]

    async def close_quiet_windows(self, now: datetime | None = None) -> list[PipelineRunRecord]:
        """Analyze windows that ended with no newer trade to close them.

        Call this only when no trades are waiting to be processed. Otherwise a window could close
        before its own trades were counted.
        """
        if self.engines is None:
            return []
        current = now or datetime.now(timezone.utc)
        async with self._engine_lock:
            quiet = self.engines.take_quiet_windows(current - QUIET_WINDOW_GRACE)
        runs: list[PipelineRunRecord] = []
        for close in quiet:
            context = PipelineExecutionContext(
                event_id=close.event_id,
                correlation_id=close.event_id,
                market=close.market,
                exchange=close.exchange,
                provider_code=close.provider_code,
                instrument_id=close.instrument_id,
                provider_instrument_key=close.provider_instrument_key,
                timeframe=close.windows[0].aggregate.timeframe,
                evaluation_cutoff=close.cutoff,
                event_timestamp=close.cutoff,
                processing_timestamp=current,
                data_classification=close.data_classification,
            )
            try:
                self._enforce_context_policy(context)
                run = await self._run_with_engines(
                    context,
                    {WINDOW_CLOSE_KEY: close},
                    persist=True,
                    is_personal=False,
                    hold_results=True,
                )
            except Exception as exc:  # One instrument must not stop the others.
                logger.warning("Quiet window for %s was not analyzed: %s", close.provider_instrument_key, exc)
                self.engines.retry_close(close, before=current - QUIET_WINDOW_GRACE)
                continue
            if run.failure_reason:
                self.engines.retry_close(close, before=current - QUIET_WINDOW_GRACE)
                logger.warning(
                    "Quiet window for %s failed: %s", close.provider_instrument_key, run.failure_reason
                )
            runs.append(run)
        await self.save_held_results()
        return runs

    @staticmethod
    def _worth_saving(run: PipelineRunRecord) -> bool:
        """Skip run records for trades that only updated an open window; the trade itself is saved."""
        states = {s.stage_name: s.state for s in run.stages}
        return (
            run.state in (PipelineState.FAILED, PipelineState.PARTIALLY_FAILED)
            or states.get(PipelineStageName.INSTITUTIONAL_DETECTION) == StageState.COMPLETED
        )

    async def resume_run(
        self,
        run_id: UUID,
        *,
        payload_override: dict[str, Any] | None = None,
        persist: bool = True,
        publish_event: bool = True,
    ) -> PipelineRunRecord:
        prior = self.orchestrator.get_run(run_id)
        if prior is None:
            raise KeyError(f"Pipeline run {run_id} not found")
        is_personal = self._enforce_context_policy(prior.context)
        run = await self.orchestrator.resume_run(run_id, payload_override=payload_override)
        if persist and self.session is not None:
            await self._persist_run(run, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_run_events(run, is_personal=is_personal)
        return run

    async def _persist_run(
        self, run: PipelineRunRecord, *, is_personal: bool, session: AsyncSession | None = None
    ) -> None:
        session = session or self.session
        assert session is not None
        run_table = PersonalPipelineRun if is_personal else MarketPipelineRun
        run_uq = "uq_p_mkt_pipe_idem" if is_personal else "uq_mkt_pipe_idem"
        st_table = PersonalPipelineStageRun if is_personal else MarketPipelineStageRun
        ctx = run.context

        stmt = (
            pg_insert(run_table)
            .values(
                id=run.pipeline_run_id,
                pipeline_name=run.pipeline_name,
                pipeline_definition_version=run.pipeline_definition_version,
                idempotency_key=run.idempotency_key,
                event_id=ctx.event_id,
                correlation_id=ctx.correlation_id,
                provider_code=ctx.provider_code,
                market=ctx.market,
                provider_instrument_key=ctx.provider_instrument_key,
                timeframe=ctx.timeframe,
                evaluation_cutoff=ctx.evaluation_cutoff,
                state=run.state.value,
                duration_ms=run.duration_ms,
                calculation_versions=ctx.calculation_versions,
                source_watermarks={k: v.isoformat() for k, v in ctx.source_watermarks.items()},
                failure_reason=run.failure_reason,
                data_classification=ctx.data_classification.value,
                access_scope=ctx.access_scope.value,
            )
            .on_conflict_do_update(
                constraint=run_uq,
                set_={
                    "state": run.state.value,
                    "duration_ms": run.duration_ms,
                    "failure_reason": run.failure_reason,
                },
            )
        )
        # A retried event keeps its first saved run row, so link the stages to that row's id.
        run_id = (await session.execute(stmt.returning(run_table.id))).scalar_one()

        for st in run.stages:
            session.add(
                st_table(
                    id=st.stage_run_id,
                    pipeline_run_id=run_id,
                    stage_name=st.stage_name.value,
                    state=st.state.value,
                    idempotency_key=st.idempotency_key,
                    duration_ms=st.duration_ms,
                    attempts=st.attempts,
                    retry_eligible=st.retry_eligible,
                    error_category=st.error_category.value if st.error_category else None,
                    failure_reason=st.failure_reason,
                    skip_reason=st.skip_reason,
                )
            )
        await session.commit()

    async def _publish_run_events(self, run: PipelineRunRecord, *, is_personal: bool) -> None:
        ctx = run.context
        for st in run.stages:
            if st.state == StageState.COMPLETED:
                ev_t = (
                    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STAGE_COMPLETED
                    if is_personal
                    else EventType.MARKET_FLOW_PIPELINE_STAGE_COMPLETED
                )
            elif st.state in (StageState.RETRYABLE_FAILURE, StageState.PERMANENT_FAILURE):
                ev_t = (
                    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STAGE_FAILED
                    if is_personal
                    else EventType.MARKET_FLOW_PIPELINE_STAGE_FAILED
                )
            else:
                continue
            await self._emit_event(
                ev_type=ev_t,
                idem_key=f"stage_ev:{ev_t.value}:{st.idempotency_key}:{st.state.value}",
                ctx=ctx,
                payload={"stage": st.stage_name.value, "state": st.state.value},
                is_personal=is_personal,
            )

        end_ev = (
            (
                EventType.PERSONAL_MARKET_FLOW_PIPELINE_FAILED
                if is_personal
                else EventType.MARKET_FLOW_PIPELINE_FAILED
            )
            if run.state in (PipelineState.FAILED, PipelineState.PARTIALLY_FAILED)
            else (
                EventType.PERSONAL_MARKET_FLOW_PIPELINE_COMPLETED
                if is_personal
                else EventType.MARKET_FLOW_PIPELINE_COMPLETED
            )
        )
        await self._emit_event(
            ev_type=end_ev,
            idem_key=f"pipe_end:{end_ev.value}:{run.idempotency_key}:{run.state.value}",
            ctx=ctx,
            payload={"state": run.state.value, "duration_ms": run.duration_ms},
            is_personal=is_personal,
        )

    async def _emit_event(
        self,
        *,
        ev_type: EventType,
        idem_key: str,
        ctx: PipelineExecutionContext,
        payload: dict[str, Any],
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        if idem_key in self._published_keys:
            return
        event = AgentEvent(
            event_type=ev_type,
            schema_version="1.0.0",
            correlation_id=ctx.correlation_id,
            source_agent_id=ctx.provider_code,
            idempotency_key=idem_key,
            payload={
                "pipeline_run_id": str(ctx.pipeline_run_id),
                "causation_id": ctx.causation_id,
                "market": ctx.market,
                "provider_code": ctx.provider_code,
                "data_classification": ctx.data_classification.value,
                **payload,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal pipeline event to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem_key)
        self.published_events += 1
        self.orchestrator.metrics.published_events = self.published_events

    def metrics(self) -> OrchestrationMetrics:
        m = self.orchestrator.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
