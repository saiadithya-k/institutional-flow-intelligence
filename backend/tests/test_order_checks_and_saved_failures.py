"""Waiting paper orders, position values, saved failed events and exchange-rate updates."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select

from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataClassification
from app.events_backbone.dead_letter_store import TABLES, DeadLetterStore
from app.events_backbone.models import EventDeadLetter, PersonalEventDeadLetter
from app.events_backbone.schemas import ReplayRequest, StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.fx.models import FxSyncRun
from app.market_data.fx.updates import update_fx_rates
from app.market_data.timeseries.models import MarketQuote
from app.paper_trading.enums import PaperOrderType
from app.paper_trading.models import (
    PaperAccountModel,
    PaperLedgerEntryModel,
    PaperOrderModel,
    PaperPositionModel,
    PaperTradeModel,
)
from app.paper_trading.refresh import refresh_paper_accounts
from app.paper_trading.schemas import CreatePaperAccountRequest, PlacePaperOrderRequest
from app.paper_trading.service import PaperTradingService
from app.risk.enums import OrderSide
from app.risk.service import RiskManagementService
from app.security.models import SecurityUserModel
from tests.conftest import make_test_policy_service
from tests.test_paper_prices import DB_URL, market  # noqa: F401

NOW = datetime.now(timezone.utc)


class Desk:
    """One paper account, and a market whose price the test sets."""

    def __init__(self, market) -> None:
        self.factory, self.code, self.coin = market
        policy = make_test_policy_service(["BINANCE"])
        settings = Settings(APP_ENV="testing", DATABASE_URL=DB_URL, REDIS_URL="redis://localhost/15")
        self.service = PaperTradingService(settings=settings, risk_service=RiskManagementService(policy_service=policy))
        self.owner = str(uuid4())
        self.ticks = 0

    async def open(self) -> None:
        async with self.factory() as s:
            acct = await self.service.create_account(
                owner_id=self.owner, req=CreatePaperAccountRequest(name="T", initial_capital=Decimal(100000)), session=s
            )
            await s.commit()
        self.account = acct.account_id

    async def price(self, value: str, age: float = 0) -> None:
        self.ticks += 1
        at = datetime.now(timezone.utc) - timedelta(seconds=age) + timedelta(microseconds=self.ticks)
        async with self.factory() as s:
            s.add(
                MarketQuote(
                    instrument_id=self.coin, provider_code="BINANCE", source_timestamp=at, bid_price=Decimal(value),
                    ask_price=Decimal(value), exchange_code=self.code, original_symbol="COIN",
                )
            )
            await s.commit()

    async def order(self, side: str = "BUY", kind: str = "MARKET", qty: int = 10, available=None, **extra):
        async with self.factory() as s:
            res = await self.service.place_order(
                owner_id=self.owner,
                req=PlacePaperOrderRequest(
                    account_id=self.account, idempotency_key=f"k-{uuid4()}", symbol="COIN", exchange=self.code,
                    side=OrderSide(side), order_type=PaperOrderType(kind), quantity=Decimal(qty), **extra,
                ),
                session=s,
                available_fill_quantity=available,
            )
            await s.commit()
        return res

    async def refresh(self) -> dict[str, int]:
        return await refresh_paper_accounts(self.factory, self.service)

    async def get(self, order_id):
        async with self.factory() as s:
            return await self.service.get_order(order_id=order_id, owner_id=self.owner, session=s)

    async def position(self) -> PaperPositionModel | None:
        async with self.factory() as s:
            return await s.scalar(select(PaperPositionModel).where(PaperPositionModel.account_id == self.account))

    async def row(self, s) -> PaperAccountModel:
        return await s.scalar(select(PaperAccountModel).where(PaperAccountModel.account_id == self.account))

    async def books_match(self) -> bool:
        async with self.factory() as s:
            return (
                await self.service.reconstruct_portfolio_from_ledger(
                    account_id=self.account, owner_id=self.owner, session=s
                )
            ).integrity_ok


@pytest.fixture
async def desk(market):  # noqa: F811
    d = Desk(market)
    await d.open()
    yield d
    async with d.factory() as s:
        for model in (PaperLedgerEntryModel, PaperTradeModel, PaperOrderModel, PaperPositionModel, PaperAccountModel):
            await s.execute(delete(model).where(model.account_id == d.account))
        await s.commit()


async def test_limit_order_fills_when_its_price_is_reached(desk) -> None:
    await desk.price("100")
    order = await desk.order(kind="LIMIT", limit_price=Decimal(95))
    assert order.status.value == "PENDING_TRIGGER"
    await desk.price("96")
    await desk.refresh()
    assert (await desk.get(order.order_id)).status.value == "PENDING_TRIGGER"

    await desk.price("94")
    # Two checks at the same time must fill it once.
    await asyncio.gather(desk.refresh(), desk.refresh())
    done = await desk.get(order.order_id)
    assert done.status.value == "FILLED" and done.filled_quantity == 10
    assert done.reference_price == 94 and done.avg_fill_price <= 95 and done.rejection_reason is None
    assert (await desk.position()).quantity == 10
    assert await desk.books_match()


async def test_rest_of_a_partly_filled_order_is_filled_later(desk) -> None:
    await desk.price("90")
    order = await desk.order(kind="LIMIT", limit_price=Decimal(95), available=Decimal(4))
    assert order.status.value == "PARTIALLY_FILLED" and order.filled_quantity == 4
    await desk.price("94")
    await desk.refresh()
    done = await desk.get(order.order_id)
    assert done.status.value == "FILLED" and done.filled_quantity == 10
    assert order.avg_fill_price < done.avg_fill_price < Decimal(95)
    assert (await desk.position()).quantity == 10
    assert await desk.books_match()


async def test_stop_loss_sells_even_when_loss_limits_are_reached(desk) -> None:
    await desk.price("100")
    await desk.order(qty=100)
    stop = await desk.order("SELL", "STOP_LOSS", 100, stop_price=Decimal(90))
    assert stop.status.value == "PENDING_TRIGGER"
    async with desk.factory() as s:
        acct = await desk.row(s)
        acct.peak_equity = Decimal(1_000_000)  # A deep loss from the highest value.
        await s.commit()
    await desk.price("80")
    assert (await desk.order(qty=1)).status.value == "REJECTED"
    assert (await desk.order("SELL", qty=1)).status.value == "REJECTED"
    await desk.refresh()
    assert (await desk.get(stop.order_id)).status.value == "FILLED"
    assert (await desk.position()).quantity == 0


async def test_order_that_can_no_longer_be_covered_is_refused(desk) -> None:
    await desk.price("100")
    await desk.order()
    stop = await desk.order("SELL", "STOP_LOSS", stop_price=Decimal(90))
    await desk.order("SELL")
    await desk.price("80")
    await desk.refresh()
    refused = await desk.get(stop.order_id)
    assert refused.status.value == "REJECTED" and "INSUFFICIENT_POSITION" in refused.rejection_reason
    assert await desk.books_match()


async def test_position_values_follow_the_price_but_old_prices_are_ignored(desk) -> None:
    await desk.price("100")
    await desk.order()
    await desk.price("120")
    await desk.refresh()
    pos = await desk.position()
    assert pos.last_reference_price == 120
    assert pos.unrealized_pnl == ((120 - pos.avg_entry_price) * 10).quantize(Decimal("0.0001"))
    async with desk.factory() as s:
        assert (await desk.row(s)).peak_equity > 100000
        await s.execute(delete(MarketQuote).where(MarketQuote.instrument_id == desk.coin))
        await s.commit()
    await desk.price("50", age=20 * 60)
    await desk.refresh()
    assert (await desk.position()).last_reference_price == 120


async def test_accounts_not_in_use_are_left_alone(desk) -> None:
    await desk.price("100")
    order = await desk.order(kind="LIMIT", limit_price=Decimal(95))
    await desk.price("94")
    user = UUID(desk.owner)
    async with desk.factory() as s:
        name = f"u{uuid4().hex[:10]}"
        s.add(SecurityUserModel(user_id=user, email=f"{name}@t.local", username=name, password_hash="x", status="DISABLED"))
        await s.commit()
    try:
        await desk.refresh()
        assert (await desk.get(order.order_id)).status.value == "PENDING_TRIGGER"
        async with desk.factory() as s:
            await s.execute(delete(SecurityUserModel).where(SecurityUserModel.user_id == user))
            (await desk.row(s)).owner_user_id = None  # As in the oldest accounts.
            await s.commit()
        await desk.refresh()
        assert (await desk.get(order.order_id)).status.value == "PENDING_TRIGGER"
    finally:
        async with desk.factory() as s:
            await s.execute(delete(SecurityUserModel).where(SecurityUserModel.user_id == user))
            await s.commit()


@pytest.fixture
async def failures(market):  # noqa: F811
    factory = market[0]
    redis = Redis.from_url(os.environ["IFI_TEST_REDIS_URL"], decode_responses=True)
    stream = f"ifi:stream:test.{uuid4().hex[:8]}"

    def backbone() -> EventBackboneService:
        return EventBackboneService(redis_client=redis, policy_service=make_test_policy_service(["BINANCE"]))

    yield SimpleNamespace(factory=factory, redis=redis, stream=stream, backbone=backbone)
    async with factory() as s:
        for table in TABLES:
            await s.execute(delete(table).where(table.stream_name.contains(stream)))
        await s.commit()
    await redis.delete(stream, f"ifi:dlq:{stream}")
    await redis.aclose()


async def _fail_one(f, svc: EventBackboneService, event_id: str) -> None:
    async def broken(env):
        raise ValueError("no")

    env = StandardEventEnvelope(
        event_id=event_id, event_type="market.trade", producer="t", provider_code="BINANCE", event_timestamp=NOW,
        idempotency_key=event_id, payload={"price": "1"},
    )
    await svc.publish(stream_name=f.stream, envelope=env)
    await svc.consume_and_process(stream_name=f.stream, group_name="g", consumer_name="c", handler=broken)


async def test_failed_event_can_be_retried_after_a_restart(failures) -> None:
    first = failures.backbone()
    await first.use_dead_letter_store(DeadLetterStore(failures.factory))
    await _fail_one(failures, first, "e-1")
    await _fail_one(failures, first, "e-2")

    second = failures.backbone()
    await second.use_dead_letter_store(DeadLetterStore(failures.factory))
    mine = [d for d in second.dlq_service.list_dlq() if d.stream_name == failures.stream]
    assert [(d.event_id, d.provider_code, d.failure_reason) for d in mine] == [
        ("e-1", "BINANCE", "no"), ("e-2", "BINANCE", "no"),
    ]
    res = await second.replay_dlq(dlq_id=mine[0].dlq_id, request=ReplayRequest(operator="t", reason="fixed"))
    assert res.outcome == "REPUBLISHED_TO_STREAM"
    seen = []

    async def works(env):
        seen.append((env.event_id, env.payload["price"]))

    await second.consume_and_process(stream_name=failures.stream, group_name="g", consumer_name="c", handler=works)
    assert seen == [("e-1", "1")]
    await second.discard_dlq(dlq_id=mine[1].dlq_id, operator="t", reason="not needed")

    left = await DeadLetterStore(failures.factory).load(100)
    assert not [d for d in left if d.stream_name == failures.stream]


async def test_failed_events_are_saved_later_when_the_database_is_down(failures) -> None:
    def down():
        raise ConnectionError("database is down")

    store = DeadLetterStore(down)
    svc = failures.backbone()
    svc.processor.dead_letter_store = store
    await _fail_one(failures, svc, "e-1")
    assert len(store.unsaved) == 1
    store.factory = failures.factory
    await store.retry_unsaved()
    assert not store.unsaved
    assert [d.event_id for d in await store.load(100) if d.stream_name == failures.stream] == ["e-1"]


async def test_malformed_and_personal_events_are_saved_in_the_right_table(failures) -> None:
    svc = failures.backbone()
    await svc.use_dead_letter_store(DeadLetterStore(failures.factory))
    for stream, event in ((failures.stream, "x" * 300), (f"ifi:personal:{failures.stream}", "p")):
        await svc.processor.process_message(
            stream_name=stream, group_name="g", consumer_name="c", stream_id="1-1",
            raw_fields={"event_id": event, "event_version": "v" * 50, "note": "a\x00b"}, handler=lambda env: {},
        )
    async with failures.factory() as s:
        shared = (await s.scalars(select(EventDeadLetter).where(EventDeadLetter.stream_name == failures.stream))).all()
        personal = (
            await s.scalars(
                select(PersonalEventDeadLetter).where(PersonalEventDeadLetter.stream_name.contains(failures.stream))
            )
        ).all()
    assert [len(r.event_id) for r in shared] == [128]
    assert [r.event_id for r in personal] == ["p"]
    assert personal[0].access_scope == DataAccessScope.PERSONAL.value
    assert personal[0].data_classification == DataClassification.PERSONAL_RESTRICTED.value


async def test_events_dropped_from_a_full_list_are_dropped_from_the_table(failures, monkeypatch) -> None:
    monkeypatch.setattr("app.events_backbone.processor.MAX_DLQ_RECORDS", 2)
    svc = failures.backbone()
    svc.processor.dead_letter_store = DeadLetterStore(failures.factory)
    for i in range(3):
        await _fail_one(failures, svc, f"e-{i}")
    async with failures.factory() as s:
        ids = select(EventDeadLetter.event_id).where(EventDeadLetter.stream_name == failures.stream)
        assert sorted(await s.scalars(ids)) == ["e-1", "e-2"]


async def test_exchange_rates_load_once_and_then_only_what_is_new(market) -> None:  # noqa: F811
    factory = market[0]
    asked: list[date] = []

    class Provider:
        async def get_currencies(self):
            return []

        async def get_historical_rates(self, *, from_date, **_):
            asked.append(from_date)
            return []

    # A base currency of its own keeps this away from other rates in the database.
    settings = Settings(
        APP_ENV="testing", DATABASE_URL=DB_URL, REDIS_URL="redis://localhost/15", FRANKFURTER_INITIAL_BASE_CURRENCY="XTS"
    )

    async def update():
        return await update_fx_rates(
            factory, provider=Provider(), settings=settings, policy_service=make_test_policy_service()  # type: ignore[arg-type]
        )

    try:
        run = await update()
        assert run.status == "COMPLETED" and run.to_date - asked[0] == timedelta(days=365)
        assert await update() is None
        async with factory() as s:
            saved = await s.get(FxSyncRun, run.id)
            saved.completed_at -= timedelta(hours=7)
            await s.commit()
        asked.clear()
        assert (await update()).status == "COMPLETED"
        assert asked == [run.to_date - timedelta(days=7)]
    finally:
        async with factory() as s:
            await s.execute(delete(FxSyncRun).where(FxSyncRun.base_currency == "XTS"))
            await s.commit()
            assert await s.scalar(select(func.count()).select_from(FxSyncRun).where(FxSyncRun.base_currency == "XTS")) == 0
