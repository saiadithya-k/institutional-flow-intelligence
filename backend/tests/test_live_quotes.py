"""Latest prices: correct names and changes, honest status, and owner only."""

from datetime import datetime, timedelta, timezone
import gzip
import json
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.entitlements.policy import DataAccessPolicyService
from app.main import create_app
from app.market_data.providers.upstox.client import UpstoxClientError
from app.market_data.quotes.service import LiveQuoteService
from app.security.dependencies import get_current_user
from app.security.enums import UserStatus
from app.security.permissions import permissions_for_roles
from app.security.schemas import AuthenticatedPrincipal
from tests.test_surveillance_evidence import TEST_PG_URL, TEST_REDIS_URL

NOW = datetime(2027, 1, 4, 6, 0, tzinfo=timezone.utc)
LIST = gzip.compress(
    json.dumps(
        [
            {"segment": "NSE_EQ", "trading_symbol": "TCS", "instrument_key": "NSE_EQ|INE467B01029"},
            {"segment": "NSE_FO", "trading_symbol": "TCS", "instrument_key": "NSE_FO|1"},
        ]
    ).encode()
)


class _Policy:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed

    def check_access(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        return SimpleNamespace(allowed=self.allowed)


class _Upstox:
    has_token = True

    def __init__(self, traded: datetime = NOW, error: Exception | None = None) -> None:
        self.calls = 0
        self.traded = traded
        self.error = error

    async def get_market_quotes(self, *, instrument_keys: list[str]) -> dict:
        self.calls += 1
        if self.error:
            raise self.error
        assert "NSE_FO|1" not in instrument_keys
        return {
            "NSE_INDEX:Nifty 50": {"instrument_token": "NSE_INDEX|Nifty 50", "last_price": 25250.0, "net_change": 250.0},
            "NSE_EQ:TCS": {
                "instrument_token": "NSE_EQ|INE467B01029", "last_price": 3960.0, "net_change": -40.0,
                "last_trade_time": str(int(self.traded.timestamp() * 1000)),
            },
        }


class _Alpaca:
    has_credentials = True

    async def get_snapshots(self, *, symbols: list[str]) -> dict:
        assert "SPY" in symbols
        return {"SPY": {"latestTrade": {"t": "2027-01-01T20:59:59.123456789Z", "p": 606.0}, "prevDailyBar": {"c": 600.0}}, "AAPL": None}


def _service(monkeypatch, *, upstox=None, policy=None, **settings) -> LiveQuoteService:  # noqa: ANN001, ANN003
    values = {"UPSTOX_ENABLED": True, "ALPACA_ENABLED": True, **settings}
    service = LiveQuoteService(
        settings=SimpleNamespace(**values), policy_service=policy or _Policy(), session_factory=None,  # type: ignore[arg-type]
        upstox_client=upstox or _Upstox(), alpaca_client=_Alpaca(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=LIST))),
    )

    async def stocks(watched):  # noqa: ANN001, ANN202
        return {"NSE": {"TCS": "Tata Consultancy Services"}, "BSE": {}, "NASDAQ": {"AAPL": "Apple"}, "NYSE": {}}

    monkeypatch.setattr(service, "_stocks", stocks)
    return service


async def test_prices_have_the_right_name_change_and_status(monkeypatch) -> None:  # noqa: ANN001
    upstox = _Upstox()
    service = _service(monkeypatch, upstox=upstox)
    result = await service.latest(now=lambda: NOW + timedelta(seconds=2))
    by = {q.symbol: q for q in result.items}
    assert set(by) == {"NIFTY 50", "TCS", "SPY"}
    assert (by["TCS"].price, by["TCS"].change_pct, by["TCS"].name) == (3960.0, -1.0, "Tata Consultancy Services")
    assert by["NIFTY 50"].change_pct == 1.0
    assert by["NIFTY 50"].status == by["TCS"].status == "LIVE"
    # The US market closed days ago, so its last price must not look live, and a fund is not the index.
    assert by["SPY"].status == "LAST_PRICE" and by["SPY"].kind == "INDEX_FUND" and by["SPY"].change_pct == 1.0
    await service.latest(now=lambda: NOW + timedelta(seconds=3))
    assert upstox.calls == 1


async def test_a_closed_market_is_not_shown_as_live(monkeypatch) -> None:  # noqa: ANN001
    service = _service(monkeypatch, upstox=_Upstox(traded=NOW - timedelta(hours=18)))
    result = await service.latest(now=lambda: NOW)
    assert {q.status for q in result.items} == {"LAST_PRICE"}


@pytest.mark.parametrize(
    ("kwargs", "state"),
    [
        ({"UPSTOX_ENABLED": False}, "OFF"),
        ({"policy": _Policy(allowed=False)}, "NEEDS_TERMS"),
        ({"upstox": _Upstox(error=UpstoxClientError("Upstox Analytics Token is invalid or expired.", status_code=401))}, "ERROR"),
    ],
)
async def test_a_missing_source_says_why(monkeypatch, kwargs: dict, state: str) -> None:  # noqa: ANN001
    result = await _service(monkeypatch, **kwargs).latest(now=lambda: NOW)
    source = next(s for s in result.sources if s.provider == "UPSTOX")
    assert source.state == state and source.message
    assert not [q for q in result.items if q.source == "UPSTOX"]


def test_only_the_owner_sees_prices_and_accepting_terms_approves_upstox() -> None:
    app = create_app(
        Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, APP_ENV="testing", ACCEPTED_PROVIDER_TERMS="UPSTOX")
    )
    policy: DataAccessPolicyService

    async def viewer() -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(
            user_id=uuid4(), email="v@example.com", username="viewer", status=UserStatus.ACTIVE,
            is_super_admin=False, roles=["VIEWER"], permissions=permissions_for_roles(["VIEWER"]),
        )

    url = "/api/v1/market-data/quotes/latest"
    with TestClient(app) as client:
        policy = app.state.data_access_policy_service
        assert policy.registry.get("UPSTOX").authorization_status.value == "APPROVED"
        states = {s["provider"]: s["state"] for s in client.get(url).json()["sources"]}
        assert states == {"UPSTOX": "OFF", "ALPACA": "OFF"}
        app.dependency_overrides[get_current_user] = viewer
        assert client.get(url).status_code == 403


def test_upstox_works_from_docker_for_the_owner_only() -> None:
    app = create_app(Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, APP_ENV="testing", AUTH_ENABLED=True))

    def as_user(owner: bool):  # noqa: ANN202
        async def user() -> AuthenticatedPrincipal:
            role = "SUPER_ADMIN" if owner else "VIEWER"
            return AuthenticatedPrincipal(
                user_id=uuid4(), email="o@example.com", username="o", status=UserStatus.ACTIVE,
                is_super_admin=owner, roles=[role], permissions=permissions_for_roles([role]),
            )

        return user

    with TestClient(app, client=("172.18.0.1", 5000)) as client:
        app.dependency_overrides[get_current_user] = as_user(True)
        assert client.get("/api/v1/upstox/status").status_code == 200
        app.dependency_overrides[get_current_user] = as_user(False)
        assert client.get("/api/v1/upstox/status").status_code == 403


@pytest.mark.asyncio
async def test_chart_bars_join_history_with_today() -> None:
    bar = lambda day, close: SimpleNamespace(open_time_utc=day, open=1, high=2, low=0.5, close=close, volume=10)  # noqa: E731
    asked = []
    OPEN = datetime(2027, 1, 3, 18, 30, tzinfo=timezone.utc)  # 4 January, 00:00 in India.

    class _Charts(_Upstox):
        async def get_historical_candles_v3(self, **options):  # noqa: ANN003, ANN201
            asked.append(options)
            return [bar(OPEN - timedelta(days=1), 11), bar(OPEN - timedelta(days=2), 10)]

        async def get_intraday_candles_v3(self, **options):  # noqa: ANN003, ANN201
            return [bar(OPEN, 12)]

    settings = Settings(DATABASE_URL="postgresql+asyncpg://a:b@localhost/x", REDIS_URL="redis://localhost/0", UPSTOX_ENABLED=True)
    service = LiveQuoteService(settings=settings, policy_service=_Policy(), session_factory=None, upstox_client=_Charts(), alpaca_client=None)
    ask = {"symbol": "NIFTY 50", "exchange": "NSE", "source": "UPSTOX", "interval": "1d"}
    bars = await service.candles(**ask)
    assert [b[4] for b in bars] == [10, 11, 12]
    assert bars[-1][0] == datetime(2027, 1, 4, tzinfo=timezone.utc).timestamp()
    assert asked[0]["instrument_key"] == "NSE_INDEX|Nifty 50"
    await service.candles(**ask)
    assert len(asked) == 1, "Kept for a minute."
    service.policy = _Policy(allowed=False)
    service._charts.clear()
    with pytest.raises(IFIException, match="terms"):
        await service.candles(**ask)


@pytest.mark.asyncio
async def test_last_prices_stay_when_upstox_refuses_and_requests_are_few() -> None:
    settings = Settings(DATABASE_URL="postgresql+asyncpg://a:b@localhost/x", REDIS_URL="redis://localhost/0", UPSTOX_ENABLED=True)
    upstox = _Upstox()
    service = LiveQuoteService(settings=settings, policy_service=_Policy(), session_factory=None, upstox_client=upstox, alpaca_client=SimpleNamespace(has_credentials=False))

    async def stocks(_: object) -> dict:
        return {"NSE": {f"S{i}": f"S{i}" for i in range(200)} | {"TCS": "TCS"}, "BSE": {}, "NASDAQ": {}, "NYSE": {}}

    async def keys(_: str) -> dict:
        return {f"S{i}": f"NSE_EQ|{i}" for i in range(200)} | {"TCS": "NSE_EQ|INE467B01029"}

    service._stocks, service._upstox_keys = stocks, keys
    clock = [NOW]
    first = await service.latest(now=lambda: clock[0])
    assert upstox.calls == 1, "One request for 200 stocks."
    assert {q.symbol for q in first.items} == {"NIFTY 50", "TCS"}
    clock[0] += timedelta(seconds=9)
    await service.latest(now=lambda: clock[0])
    assert upstox.calls == 1
    clock[0] += timedelta(hours=1)
    upstox.error = UpstoxClientError("Upstox rate limit.", status_code=429)
    later = await service.latest(now=lambda: clock[0])
    assert [q.price for q in later.items] == [q.price for q in first.items]
    assert {q.status for q in later.items} == {"LAST_PRICE"}
    assert later.sources[0].state == "ERROR" and "last prices" in later.sources[0].message
    clock[0] += timedelta(days=2)
    assert (await service.latest(now=lambda: clock[0])).items == []
