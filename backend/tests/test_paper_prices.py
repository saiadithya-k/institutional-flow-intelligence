"""Paper orders must use the server's own prices. Nothing the browser sends may change them."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.main import create_app
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import PersonalMarketQuote
from app.market_data.timeseries.models import MarketCandle, MarketQuote, MarketTrade
from app.paper_trading.models import PaperOrderModel
from app.paper_trading.pricing import PaperPriceService
from app.risk.enums import OrderSide
from app.risk.models import RiskEvaluationRecordModel
from tests.conftest import make_test_policy_service

DB_URL = os.environ["IFI_TEST_DATABASE_URL"]
NOW = datetime.now(timezone.utc)
OTHER_USER = UUID("00000000-0000-0000-0000-0000000000bb")


@pytest.fixture
async def market():
    """A crypto coin on its own exchange, so tests do not depend on opening hours."""
    engine = create_async_engine(DB_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    code = f"T{uuid4().hex[:8].upper()}"
    async with factory() as s:
        venue = Exchange(
            exchange_code=code, exchange_name="Test", market="CRYPTO", country="-", timezone="UTC", currency="INR"
        )
        s.add(venue)
        await s.flush()
        coin = Instrument(
            exchange_id=venue.id, market="CRYPTO", asset_class="CRYPTO", symbol="COIN", trading_symbol="COIN", currency="INR"
        )
        s.add(coin)
        await s.commit()
    yield factory, code, coin.id
    async with factory() as s:
        for model in (MarketQuote, MarketTrade, MarketCandle, PersonalMarketQuote):
            await s.execute(delete(model).where(model.instrument_id == coin.id))
        await s.execute(delete(Instrument).where(Instrument.id == coin.id))
        await s.execute(delete(Exchange).where(Exchange.id == venue.id))
        await s.commit()
    await engine.dispose()


def _quote(coin: int, code: str, *, age: float = 1, bid: str = "99", ask: str = "101", provider: str = "BINANCE", **extra):
    return MarketQuote(
        **{
            "instrument_id": coin,
            "provider_code": provider,
            "source_timestamp": NOW - timedelta(seconds=age),
            "bid_price": Decimal(bid),
            "ask_price": Decimal(ask),
            "exchange_code": code,
            "original_symbol": "COIN",
            **extra,
        }
    )


def _candle(coin: int, code: str, *, close: str, closes_in: float):
    end = NOW + timedelta(seconds=closes_in)
    p = Decimal(close)
    return MarketCandle(
        instrument_id=coin, timeframe="1m", open_time=end - timedelta(minutes=1), close_time=end, provider_code="BINANCE",
        open=p, high=p, low=p, close=p, base_volume=p, quote_volume=p, trade_count=1, exchange_code=code, original_symbol="COIN",
    )


async def _price(market, side=OrderSide.BUY, approved=("BINANCE", "ALPACA")):
    factory, code, _ = market
    svc = PaperPriceService(policy_service=make_test_policy_service(list(approved)))
    async with factory() as s:
        return await svc.get_price(symbol="coin", exchange=code.lower(), side=side, session=s, now=NOW)


async def _add(market, *rows) -> None:
    async with market[0]() as s:
        s.add_all(rows)
        await s.commit()


async def test_buyers_pay_the_ask_and_sellers_get_the_bid(market) -> None:
    _, code, coin = market
    await _add(market, _quote(coin, code), _quote(coin, code, age=30, bid="1", ask="2"))
    assert (await _price(market)).price == Decimal("101")
    assert (await _price(market, OrderSide.SELL)).price == Decimal("99")


async def test_old_future_unchecked_and_unfinished_prices_are_not_used(market) -> None:
    _, code, coin = market
    await _add(
        market,
        _quote(coin, code, age=16 * 60),
        _quote(coin, code, age=-60),
        _quote(coin, code, validation_status="REJECTED"),
        _quote(coin, code, age=2, ask="0"),
        _candle(coin, code, close="500", closes_in=30),
    )
    with pytest.raises(IFIException) as exc:
        await _price(market)
    assert exc.value.error_code == "NO_MARKET_PRICE"
    await _add(market, _candle(coin, code, close="100", closes_in=-40))
    assert (await _price(market)).price == Decimal("100")


async def test_newest_price_from_an_allowed_provider_is_used(market) -> None:
    _, code, coin = market
    await _add(market, _quote(coin, code, age=60), _quote(coin, code, age=1, ask="777", provider="ALPACA"))
    assert (await _price(market)).price == Decimal("777")
    assert (await _price(market, approved=["BINANCE"])).price == Decimal("101")


async def test_unknown_symbols_are_refused(market) -> None:
    svc = PaperPriceService(policy_service=None)
    async with market[0]() as s:
        with pytest.raises(IFIException) as exc:
            await svc.get_price(symbol="NOPE", exchange=market[1], side=OrderSide.BUY, session=s)
    assert exc.value.error_code == "INSTRUMENT_NOT_FOUND"


@pytest.fixture
def api(market):
    app = create_app(
        Settings(
            APP_ENV="testing",
            DATABASE_URL=DB_URL,
            REDIS_URL=os.environ["IFI_TEST_REDIS_URL"],
            ENABLE_BACKGROUND_WORKERS=False,
            ENABLE_SCHEDULER_JOBS=False,
        )
    )
    with TestClient(app) as client:
        binance = app.state.entitlement_registry._entitlements
        binance["BINANCE"] = make_test_policy_service(["BINANCE"]).registry.get("BINANCE")
        yield client


def _account(client: TestClient, currency: str = "INR") -> str:
    body = {"name": "Price test", "base_currency": currency, "initial_capital": 100000}
    res = client.post("/api/v1/paper/accounts", json=body)
    assert res.status_code == 200, res.text
    return res.json()["account_id"]


def _order(account: str, code: str, **extra) -> dict:
    return {
        "account_id": account,
        "idempotency_key": f"k-{uuid4()}",
        "symbol": "COIN",
        "exchange": code,
        "side": "BUY",
        "quantity": 10,
        **extra,
    }


@pytest.mark.parametrize(
    "field",
    [
        {"reference_price": 1},
        {"price_timestamp": NOW.isoformat()},
        {"is_trading_session_open": True},
        {"cost_config": {"fee_bps": 0}},
        {"available_fill_quantity": 1},
        {"sector": "OTHER"},
        {"provider_code": "UPSTOX"},
    ],
)
async def test_browser_cannot_send_price_fees_or_market_state(api, market, field) -> None:
    account = _account(api)
    assert api.post("/api/v1/paper/orders", json=_order(account, market[1], **field)).status_code == 422


async def test_order_is_filled_at_the_saved_price(api, market) -> None:
    factory, code, coin = market
    account = _account(api)
    missing = api.post("/api/v1/paper/orders", json=_order(account, code))
    assert missing.status_code == 409 and missing.json()["error"]["code"] == "NO_MARKET_PRICE"

    await _add(market, _quote(coin, code))
    res = api.post("/api/v1/paper/orders", json=_order(account, code)).json()
    assert res["status"] == "FILLED", res
    assert Decimal(res["reference_price"]) == 101
    assert Decimal(res["avg_fill_price"]) == Decimal("101") * Decimal("1.0005")
    [trade] = api.get(f"/api/v1/paper/accounts/{account}/trades").json()["items"]
    assert Decimal(trade["fees"]) > 0
    # A limit below the market does not fill, whatever price the user hopes for.
    low = api.post("/api/v1/paper/orders", json=_order(account, code, order_type="LIMIT", limit_price=50)).json()
    assert low["status"] == "PENDING_TRIGGER"
    async with factory() as s:
        count = select(func.count()).select_from(PaperOrderModel).where(PaperOrderModel.account_id == UUID(account))
        assert await s.scalar(count) == 2


async def test_account_currency_must_match(api, market) -> None:
    await _add(market, _quote(market[2], market[1]))
    res = api.post("/api/v1/paper/orders", json=_order(_account(api, "USD"), market[1]))
    assert res.status_code == 422 and res.json()["error"]["code"] == "CURRENCY_MISMATCH"


async def test_risk_check_uses_the_real_portfolio_and_owner(api, market) -> None:
    factory, code, coin = market
    await _add(market, _quote(coin, code))
    account = _account(api)
    body = {k: v for k, v in _order(account, code).items() if k != "idempotency_key"}
    ok = api.post("/api/v1/risk/evaluate", json=body).json()
    assert ok["decision"] == "APPROVED" and Decimal(ok["inputs_evaluated"]["reference_price"]) == 101
    too_big = api.post("/api/v1/risk/evaluate", json={**body, "quantity": 100000}).json()
    assert too_big["decision"] == "REJECTED"
    assert api.post("/api/v1/risk/evaluate", json={**body, "portfolio": {}}).status_code == 422

    from app.security.dependencies import get_current_user

    original = api.app.dependency_overrides[get_current_user]

    async def someone_else():
        return (await original()).model_copy(update={"user_id": OTHER_USER, "username": "other"})

    api.app.dependency_overrides[get_current_user] = someone_else
    assert api.post("/api/v1/risk/evaluate", json=body).status_code == 403
    async with factory() as s:
        count = select(func.count()).select_from(RiskEvaluationRecordModel).where(
            RiskEvaluationRecordModel.account_id == UUID(account)
        )
        assert await s.scalar(count) == 2
