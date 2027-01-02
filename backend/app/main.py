"""FastAPI application factory, lifecycle management, and middleware setup."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents.bootstrap import AgentAndWorkerRuntimeBootstrap
from app.api.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.redis import create_redis_client
from app.database.session import create_db_engine, create_session_factory
from app.events_backbone.dead_letter_store import DeadLetterStore
from app.events_backbone.service import EventBackboneService
from app.global_terminal.service import build_global_terminal
from app.market_data.fx.updates import update_fx_rates
from app.market_data.providers.alpaca.provider import AlpacaProvider
from app.market_data.providers.alpaca.websocket import AlpacaWebSocketManager
from app.market_data.providers.binance.events import BinanceEventPublisher
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.providers.binance.updates import update_binance_candles
from app.market_data.providers.binance.websocket import BinanceWebSocketManager
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from app.market_data.providers.fred.provider import FredProvider
from app.market_data.providers.nse.provider import NseBsePublicProvider
from app.market_data.providers.registry import ProviderRegistry
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.market_data.providers.twelve_data.provider import TwelveDataProvider
from app.market_data.providers.twelve_data.websocket import TwelveDataWebSocketManager
from app.market_data.aggregation.service import SectorMarketAggregationService
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.flow.analytics_service import OrderFlowAnalyticsService
from app.market_data.flow.service import TradeFlowClassificationService
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.service import InstitutionalActivityService
from app.market_data.leaderboards.service import LeaderboardRankingService
from app.market_data.live.trade_feed import LiveTradeFeedService
from app.market_data.orchestration.engine_stages import PipelineEngines
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.orchestration.state_store import restore_engines, save_state
from app.fundamental.evidence import EvidenceIntelligenceService
from app.fundamental.llm.schemas import LocalLLMConfig
from app.fundamental.llm import LocalAIGatewayService
from app.fundamental.service import FundamentalDataService
from app.monitoring.service import PipelineMonitoringService
from app.market_data.reference.loader import load_starter_list
from app.market_data.replay.service import HistoricalReplayService
from app.market_data.scheduler.service import WindowSchedulerService
from app.market_data.signals.schemas import FlowSignalRecord
from app.market_data.signals.service import InstitutionalFlowSignalService
from app.market_data.providers.upstox.provider import UpstoxProvider
from app.market_data.quotes.service import LiveQuoteService
from app.market_data.providers.upstox.websocket import UpstoxWebSocketManager
from app.market_data.quality.quality_engine import MarketDataQualityEngine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly tear down database, Redis, and provider resources."""
    settings: Settings = app.state.settings
    logger.info(
        "Starting %s v%s in %s environment",
        settings.PROJECT_NAME,
        settings.PROJECT_VERSION,
        settings.APP_ENV,
    )

    db_engine = create_db_engine(settings.DATABASE_URL)
    db_session_factory = create_session_factory(db_engine)
    redis_client = create_redis_client(settings.REDIS_URL)

    custom_registry = getattr(app.state, "provider_registry", None)
    provider_registry = custom_registry or ProviderRegistry()
    binance_provider = BinanceSpotProvider(settings=settings)
    twelve_data_provider = TwelveDataProvider(settings=settings)
    alpaca_provider = AlpacaProvider(settings=settings)
    upstox_provider = UpstoxProvider(settings=settings)
    if custom_registry is None:
        for p in (binance_provider, twelve_data_provider, alpaca_provider, upstox_provider):
            if provider_registry.get(p.provider_code) is None:
                provider_registry.register(p)

    from app.entitlements.enums import AuthorizationStatus
    from app.entitlements.policy import DataAccessPolicyService
    from app.entitlements.registry import (
        ProviderEntitlementRegistry,
        seed_default_entitlements,
    )

    entitlement_registry = seed_default_entitlements(ProviderEntitlementRegistry())
    for accepted in settings.ACCEPTED_PROVIDER_TERMS:
        entitlement_registry.update_status(
            accepted,
            AuthorizationStatus.APPROVED,
            actor="owner",
            reason="Owner listed the provider in ACCEPTED_PROVIDER_TERMS.",
        )
    data_access_policy_service = DataAccessPolicyService(entitlement_registry)

    ws_manager = BinanceWebSocketManager(
        ws_base_url=settings.BINANCE_WS_BASE_URL,
        max_retries=settings.BINANCE_RECONNECT_MAX_RETRIES,
        max_buffer_size=settings.BINANCE_MAX_BUFFER_SIZE,
        event_publisher=BinanceEventPublisher(
            redis_client,
            policy_service=data_access_policy_service,
        ),
    )
    td_ws_manager = TwelveDataWebSocketManager(
        ws_url=settings.TWELVE_DATA_WS_URL,
        api_key=settings.TWELVE_DATA_API_KEY.get_secret_value() if settings.TWELVE_DATA_API_KEY else None,
        max_symbols=settings.TWELVE_DATA_MAX_SYMBOLS_PER_BATCH,
        max_retries=settings.TWELVE_DATA_MAX_RETRIES,
    )
    alpaca_ws_manager = AlpacaWebSocketManager(
        ws_url=settings.ALPACA_STOCK_WS_URL,
        api_key=settings.ALPACA_API_KEY.get_secret_value() if settings.ALPACA_API_KEY else None,
        api_secret=settings.ALPACA_API_SECRET.get_secret_value() if settings.ALPACA_API_SECRET else None,
        max_symbols=settings.ALPACA_MAX_WS_SYMBOLS,
        max_retries=settings.ALPACA_MAX_RETRIES,
    )

    app.state.db_engine = db_engine
    app.state.db_session_factory = db_session_factory
    app.state.redis_client = redis_client
    app.state.provider_registry = provider_registry
    app.state.binance_provider = binance_provider
    app.state.binance_ws_manager = ws_manager
    app.state.twelve_data_provider = twelve_data_provider
    app.state.twelve_data_ws_manager = td_ws_manager
    app.state.alpaca_provider = alpaca_provider
    app.state.alpaca_ws_manager = alpaca_ws_manager

    frankfurter_provider = FrankfurterProvider(settings=settings)
    app.state.frankfurter_provider = frankfurter_provider

    fred_provider = FredProvider(settings=settings)
    app.state.fred_provider = fred_provider

    sec_edgar_provider = SecEdgarProvider(settings=settings)
    app.state.sec_edgar_provider = sec_edgar_provider

    upstox_ws_manager = UpstoxWebSocketManager(
        client=upstox_provider.client,
        max_reconnect_attempts=settings.UPSTOX_MAX_RECONNECT_ATTEMPTS,
        reconnect_backoff_seconds=settings.UPSTOX_RECONNECT_BACKOFF_SECONDS,
        heartbeat_timeout_seconds=settings.UPSTOX_HEARTBEAT_TIMEOUT_SECONDS,
    )

    app.state.entitlement_registry = entitlement_registry
    app.state.data_access_policy_service = data_access_policy_service
    app.state.upstox_provider = upstox_provider
    app.state.live_quote_service = LiveQuoteService(
        settings=settings,
        policy_service=data_access_policy_service,
        session_factory=db_session_factory,
        upstox_client=upstox_provider.client,
        alpaca_client=alpaca_provider.client,
    )
    app.state.upstox_ws_manager = upstox_ws_manager
    app.state.quality_engine = MarketDataQualityEngine()
    app.state.trade_flow_service = TradeFlowClassificationService(
        policy_service=data_access_policy_service,
        quality_engine=app.state.quality_engine,
    )
    app.state.order_flow_analytics_service = OrderFlowAnalyticsService(
        policy_service=data_access_policy_service,
    )
    app.state.institutional_activity_service = InstitutionalActivityService(
        policy_service=data_access_policy_service,
    )
    app.state.flow_strength_service = FlowStrengthScoringService(
        policy_service=data_access_policy_service,
    )
    app.state.confirmation_service = MultiTimeframeConfirmationService(
        policy_service=data_access_policy_service,
    )
    app.state.aggregation_service = SectorMarketAggregationService(
        policy_service=data_access_policy_service,
    )
    app.state.leaderboard_service = LeaderboardRankingService(
        policy_service=data_access_policy_service,
    )
    app.state.signal_service = InstitutionalFlowSignalService(
        policy_service=data_access_policy_service,
    )
    allow_synthetic = settings.APP_ENV == "testing"
    pipeline_engines = PipelineEngines(
        quality=app.state.quality_engine,
        trade_flow=app.state.trade_flow_service,
        order_flow=app.state.order_flow_analytics_service,
        institutional=app.state.institutional_activity_service,
        flow_strength=app.state.flow_strength_service,
        confirmation=app.state.confirmation_service,
        aggregation=app.state.aggregation_service,
        leaderboard=app.state.leaderboard_service,
        signals=app.state.signal_service,
        allow_synthetic=allow_synthetic,
    )
    if settings.LOAD_STARTER_LIST and settings.APP_ENV != "testing":
        try:
            async with db_session_factory() as list_session:
                added = await load_starter_list(list_session)
            if any(added.values()):
                logger.info("Added the starter list: %s", added)
        except Exception as exc:
            logger.warning("The starter list was not loaded (is the database migrated?): %s", exc)
    try:
        restored = await restore_engines(db_session_factory, pipeline_engines)
        logger.info("Restored saved pipeline results: %s", restored)
    except Exception as exc:
        logger.warning(
            "Saved pipeline results were not restored (is the database migrated?): %s", exc
        )

    async def _save_signal_change(signals: list[FlowSignalRecord]) -> None:
        async with db_session_factory() as signal_session:
            await app.state.signal_service.with_session(signal_session)._persist_signals(
                signals, is_personal=False
            )
            await save_state(signal_session, signals)

    app.state.signal_service.save_hook = _save_signal_change
    app.state.orchestration_service = IntelligencePipelineService(
        policy_service=data_access_policy_service,
        engines=pipeline_engines,
        session_factory=db_session_factory,
    )

    def _new_replay_pipeline() -> IntelligencePipelineService:
        return IntelligencePipelineService(
            policy_service=data_access_policy_service,
            engines=PipelineEngines.create(
                data_access_policy_service, allow_synthetic=allow_synthetic
            ),
        )

    app.state.event_backbone_service = EventBackboneService(
        redis_client=redis_client,
        policy_service=data_access_policy_service,
    )
    dead_letter_store = DeadLetterStore(db_session_factory)
    try:
        waiting = await app.state.event_backbone_service.use_dead_letter_store(dead_letter_store)
        if waiting:
            logger.info("Loaded %d failed events that can still be retried", waiting)
    except Exception as exc:
        logger.warning("Saved failed events were not loaded: %s", exc)
    app.state.scheduler_service = WindowSchedulerService(
        policy_service=data_access_policy_service,
        orchestration_service=app.state.orchestration_service,
        redis_client=redis_client,
    )
    app.state.replay_service = HistoricalReplayService(
        policy_service=data_access_policy_service,
        orchestration_factory=_new_replay_pipeline,
        live_backpressure=app.state.scheduler_service.backpressure,
        redis_client=redis_client,
    )
    nse_bse_provider = NseBsePublicProvider()
    if custom_registry is None and provider_registry.get(nse_bse_provider.provider_code) is None:
        provider_registry.register(nse_bse_provider)
    app.state.nse_bse_provider = nse_bse_provider
    app.state.fundamental_service = FundamentalDataService(
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
    )
    app.state.evidence_service = EvidenceIntelligenceService(
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
    )
    app.state.local_llm_gateway = LocalAIGatewayService(
        config=LocalLLMConfig(
            base_url=settings.LOCAL_LLM_BASE_URL,
            model_name=settings.LOCAL_LLM_MODEL,
            timeout_seconds=settings.LOCAL_LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
    )
    from app.backtesting.service import BacktestingService
    from app.paper_trading.refresh import refresh_paper_accounts
    from app.paper_trading.service import PaperTradingService
    from app.risk.service import RiskManagementService
    from app.sec_edgar.updates import update_sec_filings
    from app.security.service import SecurityService

    app.state.security_service = SecurityService(settings=settings)
    try:
        async with db_session_factory() as sec_session:
            await app.state.security_service.seed_rbac(sec_session)
            await app.state.security_service.bootstrap_super_admin_if_configured(sec_session)
            await sec_session.commit()
    except Exception as exc:
        logger.warning("Security RBAC startup seed skipped/deferred: %s", exc)

    app.state.monitoring_service = PipelineMonitoringService(
        orchestration_service=app.state.orchestration_service,
        event_backbone_service=app.state.event_backbone_service,
        scheduler_service=app.state.scheduler_service,
        replay_service=app.state.replay_service,
        provider_registry=provider_registry,
        db_engine=db_engine,
        redis_client=redis_client,
    )
    app.state.risk_service = RiskManagementService(
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
        monitoring_service=app.state.monitoring_service,
    )
    app.state.paper_trading_service = PaperTradingService(
        settings=settings,
        risk_service=app.state.risk_service,
        event_backbone=app.state.event_backbone_service,
        monitoring_service=app.state.monitoring_service,
    )
    app.state.backtesting_service = BacktestingService(
        settings=settings,
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
        monitoring_service=app.state.monitoring_service,
    )
    from app.intelligence.service import StockIntelligenceService
    from app.surveillance.service import InstitutionalSurveillanceService

    app.state.surveillance_service = InstitutionalSurveillanceService(
        settings=settings,
        policy_service=data_access_policy_service,
        institutional_service=app.state.institutional_activity_service,
        flow_strength_service=app.state.flow_strength_service,
        confirmation_service=app.state.confirmation_service,
        event_backbone=app.state.event_backbone_service,
        session_factory=db_session_factory,
    )
    app.state.agent_bootstrap = AgentAndWorkerRuntimeBootstrap(
        settings=settings,
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
        scheduler_service=app.state.scheduler_service,
        monitoring_service=app.state.monitoring_service,
        provider_registry=provider_registry,
        quality_engine=app.state.quality_engine,
        flow_scoring_service=app.state.flow_strength_service,
        confirmation_service=app.state.confirmation_service,
        aggregation_service=app.state.aggregation_service,
        leaderboard_service=app.state.leaderboard_service,
        redis_client=redis_client,
    )
    app.state.agent_bootstrap.surveillance_service = app.state.surveillance_service
    app.state.intelligence_service = StockIntelligenceService(
        policy_service=data_access_policy_service,
        surveillance=app.state.surveillance_service,
        local_ai=app.state.local_llm_gateway,
        session_factory=db_session_factory,
    )
    app.state.agent_bootstrap.add_job(
        "update stock intelligence", 60 * 60, app.state.intelligence_service.refresh_watchlists
    )
    tick = settings.SCHEDULER_TICK_INTERVAL_SECONDS
    app.state.agent_bootstrap.add_job(
        "check waiting paper orders",
        tick,
        lambda: refresh_paper_accounts(db_session_factory, app.state.paper_trading_service),
    )
    app.state.global_terminal = build_global_terminal(
        settings=settings,
        session_factory=db_session_factory,
        own_quotes=app.state.live_quote_service,
        sec_provider=sec_edgar_provider,
        watched=lambda user_id: app.state.surveillance_service.watchlists.get_priority_instrument_keys(owner_user_id=user_id),
    )
    app.state.agent_bootstrap.add_job("check price alerts", 60, app.state.global_terminal.check_alerts)
    app.state.agent_bootstrap.add_job("save failed events", tick, dead_letter_store.retry_unsaved)
    if settings.FRANKFURTER_ENABLED:
        app.state.agent_bootstrap.add_job(
            "update exchange rates",
            15 * 60,
            lambda: update_fx_rates(
                db_session_factory,
                provider=frankfurter_provider,
                settings=settings,
                policy_service=data_access_policy_service,
            ),
        )
    if settings.BINANCE_ENABLED and "BINANCE" in settings.ACCEPTED_PROVIDER_TERMS:
        app.state.agent_bootstrap.add_job(
            "update Binance candles",
            60,
            lambda: update_binance_candles(
                db_session_factory,
                provider=binance_provider,
                settings=settings,
                policy_service=data_access_policy_service,
            ),
        )
    if settings.SEC_EDGAR_ENABLED:
        app.state.agent_bootstrap.add_job(
            "update SEC filings",
            60 * 60,
            lambda: update_sec_filings(
                db_session_factory,
                provider=sec_edgar_provider,
                settings=settings,
                policy_service=data_access_policy_service,
            ),
        )
    await app.state.agent_bootstrap.start()

    app.state.live_trade_feeds = LiveTradeFeedService(
        settings=settings,
        policy_service=data_access_policy_service,
        event_backbone=app.state.event_backbone_service,
        session_factory=db_session_factory,
        binance_ws=ws_manager,
        alpaca_ws=alpaca_ws_manager,
    )
    # Without the worker nothing would read the trades, and the stream would only grow.
    if settings.ENABLE_BACKGROUND_WORKERS and settings.APP_ENV != "testing":
        await app.state.live_trade_feeds.start()

    try:
        yield
    finally:
        logger.info("Shutting down %s", settings.PROJECT_NAME)
        await app.state.live_trade_feeds.stop()
        await ws_manager.stop()
        await td_ws_manager.stop()
        await alpaca_ws_manager.stop()
        await upstox_ws_manager.stop()
        await app.state.agent_bootstrap.stop()
        await app.state.global_terminal.aclose()
        await binance_provider.rest_client.aclose()
        await twelve_data_provider.client.aclose()
        await alpaca_provider.client.aclose()
        await upstox_provider.client.aclose()
        await frankfurter_provider.client.aclose()
        await fred_provider.client.aclose()
        await sec_edgar_provider.client.aclose()
        await nse_bse_provider.client.aclose()
        await redis_client.aclose()
        await db_engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.LOG_LEVEL)

    app = FastAPI(
        title=resolved_settings.PROJECT_NAME,
        version=resolved_settings.PROJECT_VERSION,
        description=(
            "Multi-market quantitative trading research platform API. "
            "Milestone 1: Infrastructure, configuration, and health diagnostics."
        ),
        openapi_url=(
            f"{resolved_settings.API_V1_PREFIX}/openapi.json"
            if resolved_settings.docs_enabled
            else None
        ),
        docs_url="/docs" if resolved_settings.docs_enabled else None,
        redoc_url="/redoc" if resolved_settings.docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    if resolved_settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=resolved_settings.API_V1_PREFIX)
    return app


app = create_app()

