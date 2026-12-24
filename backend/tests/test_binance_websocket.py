"""Unit tests for BinanceWebSocketManager lifecycle, deduplication, and limits."""

import asyncio
import json

import pytest

from app.market_data.providers.binance.constants import WS_MAX_STREAMS_PER_CONNECTION
from app.market_data.providers.binance.websocket import BinanceWebSocketManager


def test_stream_builder_and_limit_enforcement() -> None:
    """Stream builder validates intervals and enforces 1024-stream limit."""
    streams = BinanceWebSocketManager.build_stream_names(
        ["BTCUSDT", "ETHUSDT"],
        include_trade=True,
        kline_intervals=["1m", "1h"],
        include_book_ticker=True,
    )
    assert "btcusdt@trade" in streams
    assert "btcusdt@kline_1m" in streams
    assert "ethusdt@bookTicker" in streams

    with pytest.raises(ValueError):
        BinanceWebSocketManager.build_stream_names(
            ["BTCUSDT"], kline_intervals=["invalid_tf"]
        )

    many_symbols = [f"SYM{i}USDT" for i in range(WS_MAX_STREAMS_PER_CONNECTION + 1)]
    with pytest.raises(ValueError):
        BinanceWebSocketManager.build_stream_names(
            many_symbols, include_trade=True, include_book_ticker=False
        )


async def test_websocket_message_buffering_and_deduplication() -> None:
    """Incoming messages are buffered up to max_buffer_size and duplicates are dropped."""
    mgr = BinanceWebSocketManager(max_buffer_size=3)
    msg1 = json.dumps({"data": {"e": "trade", "s": "BTCUSDT", "t": 1001, "p": "50000"}})
    msg2 = json.dumps({"data": {"e": "trade", "s": "BTCUSDT", "t": 1002, "p": "50001"}})

    assert await mgr.handle_raw_message(msg1) is True
    assert await mgr.handle_raw_message(msg1) is False  # duplicate dropped
    assert await mgr.handle_raw_message(msg2) is True

    status = mgr.status()
    assert status["buffered_messages"] == 2
    assert status["dropped_duplicates"] == 1


async def test_websocket_reconnect_backoff_and_graceful_shutdown() -> None:
    """WebSocket manager reconnects with backoff and stops cleanly on shutdown."""
    attempts = 0

    class FakeWS:
        def __init__(self, fail_on_recv: bool) -> None:
            self._fail = fail_on_recv
            self._sent = False

        async def __aenter__(self) -> "FakeWS":
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

        async def recv(self) -> str:
            if self._fail:
                raise ConnectionResetError("Simulated drop")
            if not self._sent:
                self._sent = True
                return json.dumps({"data": {"e": "trade", "s": "BTCUSDT", "t": 55}})
            await asyncio.sleep(0.2)
            raise asyncio.TimeoutError

    def fake_connect(url: str, **kwargs: object) -> FakeWS:
        nonlocal attempts
        attempts += 1
        return FakeWS(fail_on_recv=(attempts == 1))

    mgr = BinanceWebSocketManager(max_retries=3, connect_fn=fake_connect)
    mgr.backoff.config.initial_delay_seconds = 0.01
    mgr.set_subscriptions(["btcusdt@trade"])

    await mgr.start()
    await asyncio.sleep(0.15)
    status = mgr.status()
    assert status["connected"] is True
    assert status["reconnect_count"] >= 1
    assert status["buffered_messages"] == 1

    await mgr.stop()
    assert mgr.status()["running"] is False
    assert mgr.status()["connected"] is False

