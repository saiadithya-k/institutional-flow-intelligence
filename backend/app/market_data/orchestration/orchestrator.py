"""Deterministic, dependency-aware IntelligencePipelineOrchestrator for M2.4.1."""

from datetime import datetime, timezone
import inspect
import time
from typing import Any
from uuid import UUID

from app.entitlements.policy import DataAccessDeniedError
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.orchestration.dependency_resolver import resolve_execution_order
from app.market_data.orchestration.enums import (
    ErrorCategory,
    PipelineStageName,
    PipelineState,
    StageState,
)
from app.market_data.orchestration.idempotency import (
    PipelineIdempotencyStore,
    compute_pipeline_idempotency_key,
    compute_stage_idempotency_key,
)
from app.market_data.orchestration.pipeline_definition import (
    build_default_pipeline_definition,
)
from app.market_data.orchestration.schemas import (
    OrchestrationMetrics,
    PipelineDefinition,
    PipelineExecutionContext,
    PipelineRunRecord,
    StageExecutionRecord,
)
from app.market_data.orchestration.stage_registry import (
    PermanentStageError,
    RetryableStageError,
    StageNotApplicable,
    StageRegistry,
)


MAX_RETAINED_RUNS = 5_000


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class IntelligencePipelineOrchestrator:
    """Executes the versioned M2.3 DAG with idempotency, capability gating, and failure isolation."""

    def __init__(
        self,
        *,
        definition: PipelineDefinition | None = None,
        stage_registry: StageRegistry | None = None,
        idempotency_store: PipelineIdempotencyStore | None = None,
    ) -> None:
        self.definition = definition or build_default_pipeline_definition()
        self.ordered_stages = resolve_execution_order(self.definition)
        self.stage_registry = stage_registry or StageRegistry()
        self.idempotency_store = idempotency_store or PipelineIdempotencyStore()
        self._runs: dict[UUID, PipelineRunRecord] = {}
        self._cancelled_runs: set[UUID] = set()
        self.metrics = OrchestrationMetrics()

    def cancel_run(self, run_id: UUID) -> PipelineRunRecord:
        self._cancelled_runs.add(run_id)
        run = self._runs.get(run_id)
        if run is None:
            raise KeyError(f"Pipeline run {run_id} not found")
        if run.state in (PipelineState.PENDING, PipelineState.RUNNING):
            run = run.model_copy(
                update={
                    "state": PipelineState.CANCELLED,
                    "ended_at": datetime.now(timezone.utc),
                    "failure_reason": "Cancelled by operator",
                }
            )
            self._runs[run_id] = run
            self.metrics.cancelled_runs += 1
        return run

    async def execute(
        self,
        *,
        context: PipelineExecutionContext,
        initial_payload: dict[str, Any] | None = None,
        resumed_from_run_id: UUID | None = None,
    ) -> PipelineRunRecord:
        pipe_key = compute_pipeline_idempotency_key(context)
        existing = self.idempotency_store.get_run(pipe_key)
        if existing is not None and existing.state in (
            PipelineState.COMPLETED,
            PipelineState.COMPLETED_WITH_SKIPS,
        ) and resumed_from_run_id is None:
            return existing

        # Future look-ahead guard
        if _to_utc(context.event_timestamp) > _to_utc(context.evaluation_cutoff):
            raise PermanentStageError(
                f"Future observation rejected: event_timestamp {context.event_timestamp.isoformat()} > evaluation_cutoff {context.evaluation_cutoff.isoformat()}"
            )

        t0 = time.perf_counter()
        started_at = datetime.now(timezone.utc)
        self.metrics.total_runs += 1
        self.metrics.active_runs += 1

        shared_bag: dict[str, Any] = dict(initial_payload or {})
        stage_records: dict[PipelineStageName, StageExecutionRecord] = {}

        cap = get_provider_trade_capability(context.provider_code)
        trade_supported = cap.trade_level_supported if cap is not None else False

        for st_def in self.ordered_stages:
            st_name = st_def.stage_name
            st_key = compute_stage_idempotency_key(context, st_name)

            if context.pipeline_run_id in self._cancelled_runs:
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.BLOCKED_DEPENDENCY,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    failure_reason="Pipeline cancelled",
                )
                continue

            # 1. Check upstream dependencies
            dep_states = [stage_records[d].state for d in st_def.depends_on]
            if any(
                ds in (StageState.RETRYABLE_FAILURE, StageState.PERMANENT_FAILURE, StageState.BLOCKED_DEPENDENCY)
                for ds in dep_states
            ):
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.BLOCKED_DEPENDENCY,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    failure_reason="Blocked by upstream stage failure",
                )
                continue

            if st_def.requires_trade_level_capability and not trade_supported:
                self.metrics.unsupported_stage_skips += 1
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.SKIPPED_UNSUPPORTED,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    skip_reason=f"Provider '{context.provider_code}' does not support trade-level execution flow",
                )
                continue

            if StageState.SKIPPED_NOT_APPLICABLE in dep_states:
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.SKIPPED_NOT_APPLICABLE,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    skip_reason="Skipped because an earlier stage had nothing to do",
                )
                continue

            if StageState.SKIPPED_UNSUPPORTED in dep_states:
                self.metrics.unsupported_stage_skips += 1
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.SKIPPED_UNSUPPORTED,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    skip_reason="Skipped because upstream dependency is unsupported",
                )
                continue

            # 2. Idempotent completed-stage reuse
            cached_out = self.idempotency_store.get_stage_output(st_key)
            if cached_out is not None:
                self.metrics.idempotent_stage_hits += 1
                shared_bag[st_name.value] = cached_out
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.COMPLETED,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    attempts=0,
                    output_summary={"cached": True},
                )
                continue

            # 3. Execute stage handler with exception boundary
            handler = self.stage_registry.get(st_name)
            if handler is None:
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.SKIPPED_NOT_APPLICABLE,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    skip_reason=f"No handler registered for {st_name.value}",
                )
                continue

            st_t0 = time.perf_counter()
            st_start = datetime.now(timezone.utc)
            try:
                res = handler(context, shared_bag)
                if inspect.isawaitable(res):
                    res = await res
                st_end = datetime.now(timezone.utc)
                dur_ms = round((time.perf_counter() - st_t0) * 1000.0, 4)
                out_dict = dict(res or {})
                shared_bag[st_name.value] = out_dict
                self.idempotency_store.put_stage_output(st_key, out_dict)
                self.metrics.stage_latency_ms[st_name.value] = dur_ms
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.COMPLETED,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    started_at=st_start,
                    ended_at=st_end,
                    duration_ms=dur_ms,
                    attempts=1,
                    output_summary={"keys": sorted(out_dict.keys())},
                )
            except StageNotApplicable as exc:
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.SKIPPED_NOT_APPLICABLE,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    started_at=st_start,
                    ended_at=datetime.now(timezone.utc),
                    duration_ms=round((time.perf_counter() - st_t0) * 1000.0, 4),
                    attempts=1,
                    skip_reason=str(exc),
                )
            except RetryableStageError as exc:
                st_end = datetime.now(timezone.utc)
                dur_ms = round((time.perf_counter() - st_t0) * 1000.0, 4)
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.RETRYABLE_FAILURE,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    started_at=st_start,
                    ended_at=st_end,
                    duration_ms=dur_ms,
                    attempts=1,
                    retry_eligible=True,
                    error_category=ErrorCategory.RETRYABLE,
                    failure_reason=str(exc),
                )
            except (PermanentStageError, DataAccessDeniedError, ValueError, Exception) as exc:
                st_end = datetime.now(timezone.utc)
                dur_ms = round((time.perf_counter() - st_t0) * 1000.0, 4)
                stage_records[st_name] = StageExecutionRecord(
                    stage_name=st_name,
                    state=StageState.PERMANENT_FAILURE,
                    idempotency_key=st_key,
                    depends_on=st_def.depends_on,
                    started_at=st_start,
                    ended_at=st_end,
                    duration_ms=dur_ms,
                    attempts=1,
                    retry_eligible=False,
                    error_category=ErrorCategory.PERMANENT,
                    failure_reason=str(exc),
                )

        ordered_records = [stage_records[s.stage_name] for s in self.ordered_stages]
        ended_at = datetime.now(timezone.utc)
        total_ms = round((time.perf_counter() - t0) * 1000.0, 4)

        has_fail = any(
            r.state in (StageState.RETRYABLE_FAILURE, StageState.PERMANENT_FAILURE)
            for r in ordered_records
        )
        has_completed = any(r.state == StageState.COMPLETED for r in ordered_records)
        has_skip = any(
            r.state in (StageState.SKIPPED_UNSUPPORTED, StageState.SKIPPED_NOT_APPLICABLE)
            for r in ordered_records
        )

        if context.pipeline_run_id in self._cancelled_runs:
            p_state = PipelineState.CANCELLED
            self.metrics.cancelled_runs += 1
        elif has_fail and has_completed:
            p_state = PipelineState.PARTIALLY_FAILED
            self.metrics.partially_failed_runs += 1
        elif has_fail:
            p_state = PipelineState.FAILED
            self.metrics.failed_runs += 1
        elif has_skip:
            p_state = PipelineState.COMPLETED_WITH_SKIPS
            self.metrics.completed_with_skips_runs += 1
            self.metrics.last_successful_execution = ended_at
        else:
            p_state = PipelineState.COMPLETED
            self.metrics.completed_runs += 1
            self.metrics.last_successful_execution = ended_at

        self.metrics.active_runs = max(0, self.metrics.active_runs - 1)
        run = PipelineRunRecord(
            pipeline_run_id=context.pipeline_run_id,
            pipeline_name=self.definition.pipeline_name,
            pipeline_definition_version=self.definition.version,
            idempotency_key=pipe_key,
            context=context,
            state=p_state,
            started_at=started_at,
            ended_at=ended_at,
            duration_ms=total_ms,
            stages=ordered_records,
            failure_reason=next(
                (r.failure_reason for r in ordered_records if r.failure_reason), None
            ),
            resumed_from_run_id=resumed_from_run_id,
        )
        self._runs[run.pipeline_run_id] = run
        while len(self._runs) > MAX_RETAINED_RUNS:
            oldest = next(iter(self._runs))
            del self._runs[oldest]
            self._cancelled_runs.discard(oldest)
        if p_state in (PipelineState.COMPLETED, PipelineState.COMPLETED_WITH_SKIPS):
            self.idempotency_store.put_run(pipe_key, run)
        return run

    async def resume_run(
        self,
        run_id: UUID,
        *,
        payload_override: dict[str, Any] | None = None,
    ) -> PipelineRunRecord:
        """Safely resume a PARTIALLY_FAILED or FAILED run that has retryable failures."""
        prior = self._runs.get(run_id)
        if prior is None:
            raise KeyError(f"Pipeline run {run_id} not found")
        if prior.state in (PipelineState.COMPLETED, PipelineState.CANCELLED):
            raise ValueError(f"Cannot resume pipeline run in state {prior.state.value}")
        if not any(s.retry_eligible for s in prior.stages):
            raise ValueError("Pipeline run has no retry-eligible stages to resume")

        self.metrics.resumed_runs += 1
        new_ctx = prior.context.model_copy(
            update={"processing_timestamp": datetime.now(timezone.utc)}
        )
        return await self.execute(
            context=new_ctx,
            initial_payload=payload_override,
            resumed_from_run_id=prior.pipeline_run_id,
        )

    def get_run(self, run_id: UUID) -> PipelineRunRecord | None:
        return self._runs.get(run_id)

    def list_runs(self) -> list[PipelineRunRecord]:
        return sorted(self._runs.values(), key=lambda r: r.context.evaluation_cutoff, reverse=True)
