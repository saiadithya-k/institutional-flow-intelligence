"""Real trades are all kept, and live data is shown only to the administrator."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.main import create_app
from app.market_data.flow.models import TradeFlowObservation
from app.market_data.flow.schemas import RawTradeInput
from app.market_data.flow.service import TradeFlowClassificationService
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.orchestration.state_store import prune_trades
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.sec_edgar.models import SecFilingIngestionRun
from app.sec_edgar.updates import update_sec_filings
from app.security.dependencies import get_current_user
from tests.conftest import make_test_policy_service

DB_URL = os.environ["IFI_TEST_DATABASE_URL"]


def _settings(**extra) -> Settings:
    return Settings(
        **{
            "APP_ENV": "testing",
            "DATABASE_URL": DB_URL,
            "REDIS_URL": os.environ["IFI_TEST_REDIS_URL"],
            "ENABLE_BACKGROUND_WORKERS": False,
            "ENABLE_SCHEDULER_JOBS": False,
            **extra,
        }
    )


@pytest.mark.parametrize("path", ["candles?symbol=BTCUSDT", "trades?symbol=BTCUSDT"])
def test_binance_data_is_shown_only_to_the_administrator(path) -> None:
    url = f"/api/v1/market-data/{path}"
    with TestClient(create_app(_settings())) as client:
        assert client.get(url).status_code == 403  # The terms are not accepted.
    app = create_app(_settings(ACCEPTED_PROVIDER_TERMS="BINANCE"))
    with TestClient(app) as client:
        assert client.get(url).status_code == 200
        owner = app.dependency_overrides[get_current_user]

        async def viewer():
            return (await owner()).model_copy(update={"is_super_admin": False, "roles": ["VIEWER"]})

        app.dependency_overrides[get_current_user] = viewer
        assert client.get(url).status_code == 403


def test_registration_can_be_closed() -> None:
    name = f"u{uuid4().hex[:10]}"
    body = {"email": f"{name}@example.com", "username": name, "password": "Long-enough-Pass-123!"}
    with TestClient(create_app(_settings(ALLOW_REGISTRATION=False))) as client:
        res = client.post("/api/v1/auth/register", json=body)
    assert res.status_code == 403 and res.json()["error"]["code"] == "REGISTRATION_CLOSED"


def _trade(trade_id: str | None, quantity: str = "0.00011", key: str = "T", age_days: float = 0) -> RawTradeInput:
    at = datetime.now(timezone.utc) - timedelta(days=age_days)
    if not age_days:
        at = at.replace(microsecond=0)
    return RawTradeInput(
        provider_code="BINANCE", provider_instrument_key=key, exchange="BINANCE", source_timestamp=at,
        received_timestamp=at, trade_price=Decimal("47840.48"), trade_quantity=Decimal(quantity), currency="USDT",
        exchange_trade_id=trade_id, is_buyer_maker=True, data_classification="LICENSED_RESTRICTED",
    )


def test_trades_filled_together_are_not_duplicates() -> None:
    svc = TradeFlowClassificationService(
        policy_service=make_test_policy_service(["BINANCE"]), quality_engine=MarketDataQualityEngine()
    )

    def outcome(raw: RawTradeInput) -> str:
        return svc.assess_quality(raw).outcome.value

    first = _trade("1")
    second = first.model_copy(update={"exchange_trade_id": "2"})
    assert outcome(first) != "DUPLICATE"
    assert outcome(second) != "DUPLICATE"
    assert outcome(first) == "DUPLICATE"  # The same trade sent again.
    no_id = first.model_copy(update={"exchange_trade_id": None})
    assert outcome(no_id) != "DUPLICATE"
    assert outcome(no_id.model_copy(update={"trade_quantity": Decimal("0.5")})) != "DUPLICATE"


async def test_only_old_single_trades_are_deleted() -> None:
    engine = create_async_engine(DB_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = f"P{uuid4().hex[:8]}"
    try:
        for trade_id, age in (("old", 2.1), ("kept", 1.9)):
            raw = _trade(trade_id, key=key, age_days=age)
            async with factory() as s:
                svc = TradeFlowClassificationService(
                    policy_service=make_test_policy_service(["BINANCE"]),
                    quality_engine=MarketDataQualityEngine(),
                    session=s,
                )
                assert await svc.process_trade(raw, publish_event=False)
                await s.commit()
        assert await prune_trades(factory, 2) >= 1
        async with factory() as s:
            left = await s.scalars(
                select(TradeFlowObservation.exchange_trade_id).where(TradeFlowObservation.provider_instrument_key == key)
            )
            assert list(left) == ["kept"]
    finally:
        async with factory() as s:
            await s.execute(delete(TradeFlowObservation).where(TradeFlowObservation.provider_instrument_key == key))
            await s.commit()
        await engine.dispose()


async def test_sec_filings_load_once_a_day_for_known_us_stocks() -> None:
    engine = create_async_engine(DB_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    symbol = f"Z{uuid4().hex[:6].upper()}"
    asked: list[str] = []

    async def catalogue():
        return [
            {"cik_str": 999000111, "ticker": symbol, "title": "Known"},
            {"cik_str": 999000222, "ticker": f"{symbol}X", "title": "Unknown"},
        ]

    async def submissions(cik, **_):
        asked.append(cik)
        raise ValueError("stop here")

    provider = SimpleNamespace(fetch_company_tickers_catalogue=catalogue, fetch_company_submissions=submissions)

    async def update():
        return await update_sec_filings(
            factory, provider=provider, settings=_settings(), policy_service=make_test_policy_service()  # type: ignore[arg-type]
        )

    made_venue = None
    run_ids = []
    try:
        async with factory() as s:
            await s.execute(delete(SecFilingIngestionRun).where(SecFilingIngestionRun.sync_type == "FILINGS"))
            venue = await s.scalar(select(Exchange).where(Exchange.exchange_code == "NYSE"))
            if venue is None:
                venue = made_venue = Exchange(
                    exchange_code="NYSE", exchange_name="NYSE", market="UNITED_STATES", country="US",
                    timezone="America/New_York", currency="USD",
                )
                s.add(venue)
                await s.flush()
            s.add(
                Instrument(
                    exchange_id=venue.id, market="UNITED_STATES", asset_class="EQUITY", symbol=symbol,
                    trading_symbol=symbol, currency="USD",
                )
            )
            await s.commit()
        failed = await update()
        run_ids.append(failed.id)
        assert failed.status == "FAILED" and asked == ["0999000111"]
        assert await update() is not None  # A failed update is tried again.
        async with factory() as s:
            saved = await s.get(SecFilingIngestionRun, failed.id)
            saved.status = "COMPLETED"
            await s.commit()
        asked.clear()
        assert await update() is None and asked == []
    finally:
        async with factory() as s:
            await s.execute(delete(SecFilingIngestionRun).where(SecFilingIngestionRun.sync_type == "FILINGS"))
            await s.execute(delete(Instrument).where(Instrument.symbol == symbol))
            if made_venue is not None:
                await s.execute(delete(Exchange).where(Exchange.id == made_venue.id))
            await s.commit()
        await engine.dispose()


@pytest.mark.parametrize(("accepted", "expected"), [("BINANCE", True), ("", False)])
def test_candles_are_updated_only_when_the_terms_are_accepted(accepted, expected) -> None:
    app = create_app(_settings(ACCEPTED_PROVIDER_TERMS=accepted, BINANCE_ENABLED=True))
    with TestClient(app):
        names = [name for name, _, _ in app.state.agent_bootstrap._jobs]
    assert ("update Binance candles" in names) is expected
