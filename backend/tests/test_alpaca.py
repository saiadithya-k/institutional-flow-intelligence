"""Deterministic unit & API tests for Alpaca provider, IEX feed enforcement, and WebSocket."""

from decimal import Decimal
import json

from fastapi.testclient import TestClient
import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app
from app.market_data.providers.alpaca.client import (
    AlpacaConfigurationError,
    AlpacaRestClient,
)
from app.market_data.providers.alpaca.provider import AlpacaProvider
from app.market_data.providers.alpaca.validators import (
    AlpacaValidationError,
    assert_iex_feed,
)
from app.market_data.providers.alpaca.websocket import AlpacaWebSocketManager


def _settings(*, enabled: bool = True, key: str | None = "pk_test", secret: str | None = "sk_test") -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://x:x@localhost:5432/x",
        REDIS_URL="redis://localhost:6379/0",
        ALPACA_ENABLED=enabled,
        ALPACA_API_KEY=key,
        ALPACA_API_SECRET=secret,
    )


def test_alpaca_blocks_paid_sip_feed_configuration() -> None:
    """Config, validator, and WebSocket reject paid SIP feed on Basic plan."""
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            DATABASE_URL="postgresql+asyncpg://x:x@localhost:5432/x",
            REDIS_URL="redis://localhost:6379/0",
            ALPACA_FEED="sip",
        )

    with pytest.raises(AlpacaValidationError):
        assert_iex_feed("sip")

    with pytest.raises(AlpacaValidationError):
        AlpacaWebSocketManager(ws_url="wss://stream.data.alpaca.markets/v2/sip")


async def test_alpaca_rest_auth_headers_pagination_and_quotes() -> None:
    """AlpacaRestClient sends APCA headers, enforces IEX feed, and paginates bars."""
    seen_headers: list[dict[str, str]] = []
    seen_feeds: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        if "feed" in request.url.params:
            seen_feeds.append(request.url.params["feed"])
        p = request.url.path
        if p == "/v2/stocks/bars/latest":
            return httpx.Response(200, json={"bars": {"AAPL": {"t": "2026-12-09T15:00:00Z", "o": 230, "h": 231, "l": 229, "c": 230.5, "v": 100}}})
        if p == "/v2/stocks/bars":
            if request.url.params.get("page_token") == "p2":
                return httpx.Response(
                    200,
                    json={"bars": {"AAPL": [{"t": "2026-12-09T16:00:00Z", "o": 230.5, "h": 232, "l": 230, "c": 231.5, "v": 200}]}, "next_page_token": None},
                )
            return httpx.Response(
                200,
                json={"bars": {"AAPL": [{"t": "2026-12-09T15:00:00Z", "o": 230, "h": 231, "l": 229, "c": 230.5, "v": 100}]}, "next_page_token": "p2"},
            )
        if p == "/v2/stocks/trades/latest":
            return httpx.Response(200, json={"trades": {"AAPL": {"i": 42, "p": 231.2, "s": 10, "t": "2026-12-09T16:00:00Z", "x": "V"}}})
        if p == "/v2/stocks/quotes/latest":
            return httpx.Response(200, json={"quotes": {"AAPL": {"bp": 231.1, "bs": 5, "ap": 231.3, "as": 8, "t": "2026-12-09T16:00:00Z"}}})
        return httpx.Response(404, json={})

    no_cred = AlpacaRestClient(api_key=None, api_secret=None)
    with pytest.raises(AlpacaConfigurationError):
        await no_cred.get_latest_bars(symbols=["AAPL"])
    await no_cred.aclose()

    http_client = httpx.AsyncClient(
        base_url="https://data.alpaca.markets",
        transport=httpx.MockTransport(handler),
    )
    provider = AlpacaProvider(
        settings=_settings(),
        client=AlpacaRestClient(api_key="pk_test", api_secret="sk_test", http_client=http_client),
    )

    h = await provider.health_check()
    assert h.healthy is True
    assert seen_headers[0]["apca-api-key-id"] == "pk_test"
    assert seen_headers[0]["apca-api-secret-key"] == "sk_test"

    bars = await provider.fetch_historical_bars(symbols=["AAPL"], timeframe="1h")
    assert len(bars) == 2
    assert all(f == "iex" for f in seen_feeds)

    trades = await provider.fetch_latest_trades(symbols=["AAPL"])
    assert trades["AAPL"].price == Decimal("231.2")

    quotes = await provider.fetch_latest_quotes(symbols=["AAPL"])
    assert quotes["AAPL"].bid_price == Decimal("231.1")
    assert quotes["AAPL"].feed == "iex"

    await http_client.aclose()


async def test_alpaca_websocket_30_symbol_cap_and_batch_dedup() -> None:
    """AlpacaWebSocketManager enforces Basic 30-symbol cap and deduplicates messages."""
    ws = AlpacaWebSocketManager(api_key="pk", api_secret="sk", max_symbols=30)
    with pytest.raises(AlpacaValidationError):
        ws.set_subscriptions(trades=[f"SYM{i}" for i in range(31)])

    ws.set_subscriptions(trades=["AAPL"], quotes=["AAPL"])
    assert await ws.handle_raw_message(json.dumps([{"T": "success", "msg": "authenticated"}])) == 0
    assert ws.status()["authenticated"] is True

    batch = json.dumps([
        {"T": "t", "S": "AAPL", "t": "2026-12-09T16:00:00Z", "i": 1, "p": 231.0, "s": 10},
        {"T": "t", "S": "AAPL", "t": "2026-12-09T16:00:00Z", "i": 1, "p": 231.0, "s": 10},
    ])
    assert await ws.handle_raw_message(batch) == 1
    assert ws.status()["dropped_duplicates"] == 1


def test_alpaca_disabled_api_health_and_no_secret_leak() -> None:
    """Disabled Alpaca reports disabled cleanly and exposes no credentials."""
    app = create_app(settings=_settings(enabled=False, key="pk_never", secret="sk_never"))
    with TestClient(app) as client:
        r = client.get("/api/v1/market-data/providers/alpaca/health")
        assert r.status_code == 200
        assert r.json()["enabled"] is False
        assert r.json()["entitlement"]["permitted_feed"] == "iex"
        assert "pk_never" not in r.text
        assert "sk_never" not in r.text
