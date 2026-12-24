"""Deterministic idempotency keys and stage/run result cache for M2.4.1."""

from typing import Any

from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import (
    PipelineExecutionContext,
    PipelineRunRecord,
)


def compute_pipeline_idempotency_key(ctx: PipelineExecutionContext) -> str:
    """Deterministic key incorporating event, provider, instrument, timeframe, cutoff, and version."""
    inst = ctx.provider_instrument_key or "MARKET_WIDE"
    return (
        f"pipe:{ctx.pipeline_definition_version}:{ctx.provider_code.upper()}:"
        f"{ctx.market.upper()}:{inst}:{ctx.timeframe.lower()}:"
        f"{ctx.evaluation_cutoff.isoformat()}:{ctx.event_id}"
    )


def compute_stage_idempotency_key(
    ctx: PipelineExecutionContext,
    stage_name: PipelineStageName,
) -> str:
    inst = ctx.provider_instrument_key or "MARKET_WIDE"
    ver = ctx.calculation_versions.get(stage_name.value.lower(), ctx.pipeline_definition_version)
    return (
        f"stage:{stage_name.value}:{ver}:{ctx.provider_code.upper()}:"
        f"{ctx.market.upper()}:{inst}:{ctx.timeframe.lower()}:"
        f"{ctx.evaluation_cutoff.isoformat()}:{ctx.event_id}"
    )


MAX_CACHED_RUNS = 5_000
MAX_CACHED_STAGES = 20_000


def _put_bounded(cache: dict[str, Any], key: str, value: Any, limit: int) -> None:
    cache[key] = value
    while len(cache) > limit:
        del cache[next(iter(cache))]


class PipelineIdempotencyStore:
    """Bounded in-memory idempotency cache for completed runs and stages."""

    def __init__(self) -> None:
        self._completed_runs: dict[str, PipelineRunRecord] = {}
        self._completed_stages: dict[str, dict[str, Any]] = {}

    def get_run(self, key: str) -> PipelineRunRecord | None:
        return self._completed_runs.get(key)

    def put_run(self, key: str, run: PipelineRunRecord) -> None:
        _put_bounded(self._completed_runs, key, run, MAX_CACHED_RUNS)

    def get_stage_output(self, key: str) -> dict[str, Any] | None:
        return self._completed_stages.get(key)

    def put_stage_output(self, key: str, output: dict[str, Any]) -> None:
        _put_bounded(self._completed_stages, key, output, MAX_CACHED_STAGES)
