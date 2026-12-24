"""Asynchronous WebSocket stream manager for Binance Spot public streams."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any

import websockets

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.events import EventType
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.market_data.providers.binance.constants import (
    BINANCE_EXCHANGE_CODE,
    SUPPORTED_KLINE_INTERVALS,
    WS_MAX_INCOMING_MESSAGES_PER_SECOND,
    WS_MAX_STREAMS_PER_CONNECTION,
    WS_PROACTIVE_RECONNECT_SECONDS,
)
from app.market_data.providers.binance.events import BinanceEventPublisher

logger = logging.getLogger(__name__)


class BinanceWebSocketManager:
    """Manages public Binance Spot WebSocket streams with bounded reconnect and buffering."""

    def __init__(
        self,
        *,
        ws_base_url: str = "wss://data-stream.binance.vision",
        max_retries: int = 5,
        max_buffer_size: int = 1000,
        event_publisher: BinanceEventPublisher | None = None,
        connect_fn: Callable[..., Any] | None = None,
        on_message: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.ws_base_url = ws_base_url.rstrip("/")
        self.max_buffer_size = max_buffer_size
        self.event_publisher = event_publisher
        self._connect_fn = connect_fn or websockets.connect
        self.on_message = on_message

        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=1.0,
                max_delay_seconds=60.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self.circuit_breaker = CircuitBreaker(
            "binance_spot_ws",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )

        self._streams: list[str] = []
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer_size)
        self._seen_keys: deque[str] = deque(maxlen=max_buffer_size)
        self._running = False
        self._connected = False
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._connected_at: datetime | None = None
        self._last_message_at: datetime | None = None
        self._reconnect_count = 0
        self._dropped_duplicates = 0
        self._last_error: str | None = None
        self._msg_timestamps: deque[float] = deque()

    @staticmethod
    def build_stream_names(
        symbols: list[str],
        *,
        include_trade: bool = True,
        kline_intervals: list[str] | None = None,
        include_book_ticker: bool = True,
        include_depth_100ms: bool = False,
    ) -> list[str]:
        """Build validated Binance stream names respecting 1024-stream limit."""
        streams: list[str] = []
        for sym in symbols:
            lower = sym.strip().lower()
            if not lower:
                continue
            if include_trade:
                streams.append(f"{lower}@trade")
            for interval in kline_intervals or []:
                if interval not in SUPPORTED_KLINE_INTERVALS:
                    raise ValueError(f"Unsupported kline interval '{interval}'.")
                streams.append(f"{lower}@kline_{interval}")
            if include_book_ticker:
                streams.append(f"{lower}@bookTicker")
            if include_depth_100ms:
                streams.append(f"{lower}@depth@100ms")

        if len(streams) > WS_MAX_STREAMS_PER_CONNECTION:
            raise ValueError(
                f"Requested {len(streams)} streams, exceeding Binance limit of "
                f"{WS_MAX_STREAMS_PER_CONNECTION} per connection."
            )
        return streams

    def set_subscriptions(self, streams: list[str]) -> None:
        """Validate and set stream subscriptions."""
        if len(streams) > WS_MAX_STREAMS_PER_CONNECTION:
            raise ValueError(
                f"Cannot subscribe to more than {WS_MAX_STREAMS_PER_CONNECTION} streams."
            )
        self._streams = list(dict.fromkeys(streams))

    def build_combined_url(self) -> str:
        """Build Binance combined stream URL."""
        if not self._streams:
            raise ValueError("No streams configured for WebSocket connection.")
        joined = "/".join(self._streams)
        return f"{self.ws_base_url}/stream?streams={joined}"

    async def send_command(self, ws: Any, payload: dict[str, Any]) -> None:
        """Send an outgoing control message respecting Binance 5 msg/sec limit."""
        now = time.monotonic()
        while self._msg_timestamps and now - self._msg_timestamps[0] >= 1.0:
            self._msg_timestamps.popleft()
        if len(self._msg_timestamps) >= WS_MAX_INCOMING_MESSAGES_PER_SECOND:
            sleep_for = 1.0 - (now - self._msg_timestamps[0])
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
        await ws.send(json.dumps(payload))
        self._msg_timestamps.append(time.monotonic())

    async def start(self) -> None:
        """Start background WebSocket loop."""
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Gracefully shut down WebSocket loop."""
        self._running = False
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._connected = False

    def _dedup_key(self, message: dict[str, Any]) -> str | None:
        data = message.get("data", message)
        etype = data.get("e")
        sym = data.get("s")
        if etype == "trade" and "t" in data:
            return f"trade:{sym}:{data['t']}"
        if etype == "kline" and "k" in data:
            k = data["k"]
            return f"kline:{sym}:{k.get('i')}:{k.get('t')}:{k.get('x')}"
        if "u" in data and sym:
            return f"book:{sym}:{data['u']}"
        return None

    async def handle_raw_message(self, raw_text: str) -> bool:
        """Parse, deduplicate, and buffer one incoming WebSocket message."""
        parsed = json.loads(raw_text)
        key = self._dedup_key(parsed)
        if key is not None:
            if key in self._seen_keys:
                self._dropped_duplicates += 1
                return False
            self._seen_keys.append(key)

        self._last_message_at = datetime.now(timezone.utc)
        self._buffer.append(parsed)
        if self.on_message is not None:
            try:
                await self.on_message(parsed)
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("Skipped an unreadable Binance message: %r", exc)
        return True

    async def _publish_status_event(self, event_type: EventType, reason: str) -> None:
        if self.event_publisher is None:
            return
        event = self.event_publisher.build_market_event(
            event_type=event_type,
            exchange_code=BINANCE_EXCHANGE_CODE,
            instrument_id="binance_spot_ws",
            exchange_timestamp=datetime.now(timezone.utc),
            payload={"reason": reason, "streams_count": len(self._streams)},
        )
        await self.event_publisher.publish_event(event)

    async def _run_loop(self) -> None:
        attempt = 0
        while not self._stop_event.is_set():
            if not self.circuit_breaker.allow_request():
                self._last_error = "WebSocket circuit breaker is open."
                await asyncio.sleep(1.0)
                continue

            url = self.build_combined_url()
            try:
                async with self._connect_fn(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    open_timeout=10,
                ) as ws:
                    self._connected = True
                    self._connected_at = datetime.now(timezone.utc)
                    self.circuit_breaker.record_success()
                    if attempt > 0:
                        self._reconnect_count += 1
                        await self._publish_status_event(
                            EventType.MARKET_PROVIDER_RECONNECTED,
                            "reconnected",
                        )
                    attempt = 0

                    started_monotonic = time.monotonic()
                    while not self._stop_event.is_set():
                        # Proactive reconnect before 24h Binance connection lifetime
                        if (
                            time.monotonic() - started_monotonic
                            >= WS_PROACTIVE_RECONNECT_SECONDS
                        ):
                            logger.info("Proactive 23h Binance WebSocket reconnect.")
                            break

                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                            await self.handle_raw_message(raw)
                        except asyncio.TimeoutError:
                            continue

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._connected = False
                self._last_error = str(exc)
                self.circuit_breaker.record_failure()
                await self._publish_status_event(
                    EventType.MARKET_PROVIDER_DISCONNECTED, str(exc)
                )
                attempt += 1
                if not self.backoff.can_retry(attempt):
                    logger.error(
                        "Binance WebSocket exhausted max_retries (%d): %s",
                        self.backoff.config.max_retries,
                        exc,
                    )
                    self._running = False
                    break
                delay = self.backoff.compute_delay(attempt)
                logger.warning(
                    "Binance WebSocket disconnected (%s); retrying in %.2fs",
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)

    def status(self) -> dict[str, Any]:
        """Return non-sensitive WebSocket connection telemetry."""
        return {
            "running": self._running,
            "connected": self._connected,
            "streams_count": len(self._streams),
            "buffered_messages": len(self._buffer),
            "dropped_duplicates": self._dropped_duplicates,
            "reconnect_count": self._reconnect_count,
            "circuit_breaker_state": self.circuit_breaker.state.value,
            "connected_at": self._connected_at.isoformat() if self._connected_at else None,
            "last_message_at": (
                self._last_message_at.isoformat() if self._last_message_at else None
            ),
            "last_error": self._last_error,
        }

