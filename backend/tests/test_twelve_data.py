"""Deterministic unit & API tests for Twelve Data provider, WebSocket, and credit limits."""

from decimal import Decimal
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.market_data.providers.twelve_data.client import (
    TwelveDataClient,
    TwelveDataConfigurationError,
    TwelveDataEntitlementError,
    TwelveDataRateLimitError,
    redact_td_secret,
)
from app.market_data.providers.twelve_data.provider import TwelveDataProvider
from app.market_data.providers.twelve_data.websocket import TwelveDataWebSocketManager


def _settings(*, enabled: bool = True, api_key: str | None = "td_secret_123") -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://x:x@localhost:5432/x",
        REDIS_URL="redis://localhost:6379/0",
        TWELVE_DATA_ENABLED=enabled,
        TWELVE_DATA_API_KEY=api_key,
    )


async def test_twelve_data_rest_parsing_usage_and_entitlement_errors() -> None:
    """Client parses time_series, quote, price, usage, and handles plan/credit limits."""
    secret = "td_secret_123"
    assert secret not in redact_td_secret(f"https://api.twelvedata.com/price?apikey={secret}", secret)

    no_key = TwelveDataClient(api_key=None)
    with pytest.raises(TwelveDataConfigurationError):
        await no_key.get_price(symbol="AAPL")
    await no_key.aclose()

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/api_usage":
            return httpx.Response(200, json={"current_usage": 12, "plan_limit": 800, "plan_category": "basic"})
        if p == "/time_series":
            return httpx.Response(
                200,
                json={
                    "meta": {"symbol": "AAPL", "currency": "USD", "exchange": "NASDAQ"},
                    "values": [
                        {"datetime": "2026-12-09 15:00:00", "open": "230.0", "high": "232.0", "low": "229.5", "close": "231.5", "volume": "15000"}
                    ],
                },
            )
        if p == "/price":
            return httpx.Response(200, json={"price": "231.50"})
        if p == "/quote":
            return httpx.Response(
                200,
                json={"symbol": "AAPL", "exchange": "NASDAQ", "currency": "USD", "close": "231.50", "timestamp": 1733800000},
            )
        if p == "/stocks":
            return httpx.Response(
                200,
                json={"status": "error", "code": 403, "message": "Upgrade plan to access this endpoint"},
            )
        return httpx.Response(404, json={})

    http_client = httpx.AsyncClient(
        base_url="https://api.twelvedata.com",
        transport=httpx.MockTransport(handler),
    )
    client = TwelveDataClient(
        api_key=secret,
        max_credits_per_minute=5,
        max_daily_credits=800,
        http_client=http_client,
    )
    provider = TwelveDataProvider(settings=_settings(), client=client)

    h = await provider.health_check()
    assert h.healthy is True
    assert provider.entitlement.plan_name == "basic"

    bars = await provider.fetch_time_series(symbol="AAPL", timeframe="1h", exchange="NASDAQ")
    assert len(bars) == 1
    assert bars[0].close == Decimal("231.5")

    assert await provider.fetch_price(symbol="AAPL") == Decimal("231.50")
    q = await provider.fetch_quote(symbol="AAPL")
    assert q.symbol == "AAPL"

    with pytest.raises(TwelveDataEntitlementError):
        await client.get_stocks(exchange="NASDAQ")

    # 5th credit hits per-minute limit (limit=5, 4 credits consumed above -> 5th ok, 6th fails)
    await provider.fetch_price(symbol="AAPL")
    with pytest.raises(TwelveDataRateLimitError):
        await provider.fetch_price(symbol="AAPL")

    await http_client.aclose()


async def test_twelve_data_websocket_watchlist_and_entitlement_handling() -> None:
    """TwelveDataWebSocketManager enforces watchlist caps, deduplicates, and handles plan errors."""
    ws_mgr = TwelveDataWebSocketManager(api_key="td_k", max_symbols=2)
    with pytest.raises(ValueError):
        ws_mgr.set_watchlist(["AAPL", "MSFT", "SPY"])

    ws_mgr.set_watchlist(["AAPL", "MSFT"])
    assert await ws_mgr.handle_raw_message(
        json.dumps({"event": "subscribe-status", "status": "error", "message": "Plan does not support WS"})
    ) is False
    assert ws_mgr.status()["entitlement_available"] is False

    price_msg = json.dumps({"event": "price", "symbol": "AAPL", "timestamp": 1733800000, "price": 231.5})
    assert await ws_mgr.handle_raw_message(price_msg) is True
    assert await ws_mgr.handle_raw_message(price_msg) is False
    assert ws_mgr.status()["dropped_duplicates"] == 1


def test_twelve_data_disabled_api_health_and_no_secret_leak() -> None:
    """Disabled Twelve Data reports disabled cleanly and exposes no secrets."""
    secret = "td_secret_never_expose"
    app = create_app(settings=_settings(enabled=False, api_key=secret))
    with TestClient(app) as client:
        r = client.get("/api/v1/market-data/providers/twelve-data/health")
        assert r.status_code == 200
        assert r.json()["enabled"] is False
        assert r.json()["healthy"] is False
        assert secret not in r.text
        assert secret not in client.get("/api/v1/openapi.json").text
