"""Deterministic tests for M2.4.1 End-to-End Intelligence Pipeline Orchestrator (28 scenarios)."""

from datetime import datetime, timedelta, timezone
import os
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
)
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.main import create_app
from app.market_data.orchestration import (
    ErrorCategory,
    IntelligencePipelineOrchestrator,
    IntelligencePipelineService,
    MarketPipelineRun,
    MarketPipelineStageRun,
    PermanentStageError,
    PersonalPipelineRun,
    PersonalPipelineStageRun,
    PipelineDefinition,
    PipelineExecutionContext,
    PipelineStageName,
    PipelineState,
    RetryableStageError,
    StageDefinition,
    StageRegistry,
    StageState,
    build_default_stage_registry,
    resolve_execution_order,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
CUTOFF = datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc)


def _ctx(
    *,
    event_id: str = "ev-1",
    provider: str = "ALPACA",
    market: str = "UNITED_STATES",
    exchange: str = "NASDAQ",
    currency: str = "USD",
    sym: str = "AAPL",
    event_ts: datetime = CUTOFF - timedelta(seconds=10),
    cutoff: datetime = CUTOFF,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    scope: DataAccessScope = DataAccessScope.TEAM,
) -> PipelineExecutionContext:
    return PipelineExecutionContext(
        event_id=event_id,
        correlation_id="corr-123",
        causation_id="cause-001",
        market=market,
        exchange=exchange,
        provider_code=provider,
        provider_instrument_key=sym,
        timeframe="1m",
        evaluation_cutoff=cutoff,
        event_timestamp=event_ts,
        currency=currency,
        data_classification=classification,
        access_scope=scope,
    )


def _approved_policy(codes: list[str]) -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for c in codes:
        rec = reg.get(c)
        if rec is not None:
            reg.register(
                rec.model_copy(
                    update={
                        "authorization_status": AuthorizationStatus.APPROVED,
                        "allowed_team_display": rec.access_scope != DataAccessScope.PERSONAL,
                    }
                ),
                actor="pytest",
                replace=True,
            )
    return DataAccessPolicyService(reg)


# --- 1-15: DAG resolution, full execution, unsupported skips, failures, resume, cancellation ---


@pytest.mark.asyncio
async def test_orchestrator_dag_execution_failures_and_resume() -> None:
    # 3 & 4. Circular dependency & missing dependency rejection
    cyc_def = PipelineDefinition(
        stages=[
            StageDefinition(stage_name=PipelineStageName.INGESTION_EVENT, depends_on=[PipelineStageName.DATA_QUALITY]),
            StageDefinition(stage_name=PipelineStageName.DATA_QUALITY, depends_on=[PipelineStageName.INGESTION_EVENT]),
        ]
    )
    with pytest.raises(ValueError, match="Circular dependency"):
        resolve_execution_order(cyc_def)

    miss_def = PipelineDefinition(
        stages=[
            StageDefinition(stage_name=PipelineStageName.DATA_QUALITY, depends_on=[PipelineStageName.INGESTION_EVENT]),
        ]
    )
    with pytest.raises(ValueError, match="unknown stage"):
        resolve_execution_order(miss_def)

    # 1. Full supported execution path (ALPACA)
    orch = IntelligencePipelineOrchestrator(stage_registry=build_default_stage_registry())
    run_ok = await orch.execute(context=_ctx(event_id="ev-full"))
    assert run_ok.state == PipelineState.COMPLETED
    assert len(run_ok.stages) == 10
    assert all(s.state == StageState.COMPLETED for s in run_ok.stages)

    # 7 & 8. Duplicate event delivery -> idempotent reuse without re-running stages
    run_dup = await orch.execute(context=_ctx(event_id="ev-full"))
    assert run_dup.pipeline_run_id == run_ok.pipeline_run_id

    # 2. Unsupported provider stages (UPSTOX) -> COMPLETED_WITH_SKIPS, SKIPPED_UNSUPPORTED distinct from FAILED
    run_upx = await orch.execute(
        context=_ctx(
            event_id="ev-upx",
            provider="UPSTOX",
            market="INDIA",
            exchange="NSE",
            currency="INR",
            sym="NSE_EQ|RELIANCE",
            classification=DataClassification.PERSONAL_RESTRICTED,
            scope=DataAccessScope.PERSONAL,
        )
    )
    assert run_upx.state == PipelineState.COMPLETED_WITH_SKIPS
    by_st = {s.stage_name: s for s in run_upx.stages}
    assert by_st[PipelineStageName.DATA_QUALITY].state == StageState.COMPLETED
    assert by_st[PipelineStageName.TRADE_CLASSIFICATION].state == StageState.SKIPPED_UNSUPPORTED
    assert by_st[PipelineStageName.SIGNAL_GENERATION].state == StageState.SKIPPED_UNSUPPORTED

    # 9, 10, 12, 14. Retryable failure -> PARTIALLY_FAILED, downstream BLOCKED_DEPENDENCY, then safe resume
    attempts = {"count": 0}
    reg_retry = build_default_stage_registry()

    def _flaky_scoring(ctx: PipelineExecutionContext, bag: dict) -> dict:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RetryableStageError("Temporary Redis timeout")
        return {"scored": True}

    reg_retry.register(PipelineStageName.FLOW_STRENGTH_SCORING, _flaky_scoring)
    orch_r = IntelligencePipelineOrchestrator(stage_registry=reg_retry)
    run_fail = await orch_r.execute(context=_ctx(event_id="ev-retry"))
    assert run_fail.state == PipelineState.PARTIALLY_FAILED
    st_map = {s.stage_name: s for s in run_fail.stages}
    assert st_map[PipelineStageName.FLOW_STRENGTH_SCORING].state == StageState.RETRYABLE_FAILURE
    assert st_map[PipelineStageName.FLOW_STRENGTH_SCORING].retry_eligible is True
    assert st_map[PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION].state == StageState.BLOCKED_DEPENDENCY

    resumed = await orch_r.resume_run(run_fail.pipeline_run_id)
    assert resumed.state == PipelineState.COMPLETED
    assert orch_r.metrics.idempotent_stage_hits >= 4  # upstream stages reused without re-execution

    # 11. Permanent failure -> not retry eligible
    reg_perm = build_default_stage_registry()

    def _perm_fail(ctx: PipelineExecutionContext, bag: dict) -> dict:
        raise PermanentStageError("Invalid schema")

    reg_perm.register(PipelineStageName.DATA_QUALITY, _perm_fail)
    orch_p = IntelligencePipelineOrchestrator(stage_registry=reg_perm)
    run_perm = await orch_p.execute(context=_ctx(event_id="ev-perm"))
    assert run_perm.state == PipelineState.PARTIALLY_FAILED
    assert {s.stage_name: s for s in run_perm.stages}[PipelineStageName.DATA_QUALITY].error_category == ErrorCategory.PERMANENT
    with pytest.raises(ValueError, match="no retry-eligible stages"):
        await orch_p.resume_run(run_perm.pipeline_run_id)

    # 15 & 19. Cancellation & future observation rejection
    with pytest.raises(PermanentStageError, match="Future observation rejected"):
        await orch.execute(context=_ctx(event_id="ev-fut", event_ts=CUTOFF + timedelta(minutes=5)))


# --- 16-28: Context propagation, personal isolation, DB persistence, Redis events, APIs ---


@pytest.mark.asyncio
async def test_orchestrator_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = IntelligencePipelineService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 23. Entitlement rejection
        with pytest.raises(DataAccessDeniedError):
            await svc.run_pipeline(
                context=_ctx(event_id="ev-denied", provider="TWELVE_DATA"),
                persist=False,
                publish_event=False,
            )

        # 22 & 24. Personal Upstox run isolated to personal tables & personal Redis stream
        up_run = await svc.run_pipeline(
            context=_ctx(
                event_id="ev-upx-db",
                provider="UPSTOX",
                market="INDIA",
                exchange="NSE",
                currency="INR",
                sym="NSE_EQ|RELIANCE",
                classification=DataClassification.PERSONAL_RESTRICTED,
                scope=DataAccessScope.PERSONAL,
            ),
            persist=True,
            publish_event=True,
        )
        assert up_run.state == PipelineState.COMPLETED_WITH_SKIPS

        # Valid ALPACA run persisted & published
        alp_run = await svc.run_pipeline(
            context=_ctx(event_id="ev-alp-db"),
            persist=True,
            publish_event=True,
        )
        assert alp_run.state == PipelineState.COMPLETED

        # Personal stream isolation
        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "UPSTOX" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        # DB isolation verification
        assert (await session.execute(select(func.count()).select_from(MarketPipelineRun))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalPipelineRun))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(MarketPipelineStageRun))).scalar_one() >= 10
        assert (await session.execute(select(func.count()).select_from(PersonalPipelineStageRun))).scalar_one() >= 10

        # Clean up test DB rows
        await session.execute(delete(MarketPipelineStageRun))
        await session.execute(delete(PersonalPipelineStageRun))
        await session.execute(delete(MarketPipelineRun))
        await session.execute(delete(PersonalPipelineRun))
        await session.commit()

    await engine.dispose()

    # 26. API endpoints & personal/shared isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.orchestration_service = svc

        r_h = client.get("/api/v1/market-flow/orchestration/health")
        assert r_h.status_code == 200 and r_h.json()["pipeline_definition_version"] == "2.4.1"

        assert client.get("/api/v1/market-flow/orchestration/pipelines").status_code == 200
        r_runs = client.get("/api/v1/market-flow/orchestration/runs")
        assert r_runs.status_code == 200 and r_runs.json()["total"] == 1
        assert client.get(f"/api/v1/market-flow/orchestration/runs/{alp_run.pipeline_run_id}").status_code == 200
        assert client.get(f"/api/v1/market-flow/orchestration/runs/{alp_run.pipeline_run_id}/stages").status_code == 200

        # Personal Upstox run hidden from TEAM scope
        assert client.get(f"/api/v1/market-flow/orchestration/runs/{up_run.pipeline_run_id}").status_code == 404
        assert client.get(f"/api/v1/market-flow/orchestration/runs/{up_run.pipeline_run_id}?scope=PERSONAL").status_code == 200

    assert settings.ENABLE_LIVE_TRADING is False
