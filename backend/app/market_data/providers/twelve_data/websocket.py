"""Asynchronous WebSocket manager for Twelve Data with entitlement & watchlist limits."""

import asyncio
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
from typing import Any

import websockets

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy

logger = logging.getLogger(__name__)


class TwelveDataWebSocketManager:
    """Manages Twelve Data WebSocket streaming with bounded retries and entitlement handling."""

    def __init__(
        self,
        *,
        ws_url: str = "wss://ws.twelvedata.com",
        api_key: str | None = None,
        max_symbols: int = 10,
        max_retries: int = 3,
        max_buffer_size: int = 1000,
        connect_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.ws_url = ws_url.rstrip("/")
        self._api_key = api_key.strip() if api_key else None
        self.max_symbols = max_symbols
        self._connect_fn = connect_fn or websockets.connect

        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(initial_delay_seconds=1.0, max_delay_seconds=60.0, multiplier=2.0, max_retries=max_retries)
        )
        self.circuit_breaker = CircuitBreaker(
            "twelve_data_ws",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )
        self._symbols: list[str] = []
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer_size)
        self._seen_keys: deque[str] = deque(maxlen=max_buffer_size)
        self._running = False
        self._connected = False
        self._entitlement_available: bool | None = None
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._last_error: str | None = None
        self._last_message_at: datetime | None = None
        self._dropped_duplicates = 0

    def set_watchlist(self, symbols: list[str]) -> None:
        unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
        if len(unique) > self.max_symbols:
            raise ValueError(
                f"Twelve Data watchlist ({len(unique)}) exceeds configured max ({self.max_symbols})."
            )
        self._symbols = unique

    async def start(self) -> None:
        if not self._api_key:
            raise ValueError("TWELVE_DATA_API_KEY is required for WebSocket streaming.")
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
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

    async def handle_raw_message(self, raw_text: str) -> bool:
        data = json.loads(raw_text)
        event = data.get("event")
        if event == "subscribe-status":
            if data.get("status") == "error":
                self._entitlement_available = False
                self._last_error = str(data.get("message") or "Subscription rejected")
                return False
            self._entitlement_available = True
            return True

        if event == "price":
            sym = data.get("symbol")
            ts = data.get("timestamp")
            key = f"td:{sym}:{ts}"
            if key in self._seen_keys:
                self._dropped_duplicates += 1
                return False
            self._seen_keys.append(key)
            self._last_message_at = datetime.now(timezone.utc)
            self._buffer.append(data)
            return True
        return False

    async def _run_loop(self) -> None:
        attempt = 0
        url = f"{self.ws_url}/v1/quotes/price?apikey={self._api_key}"
        while not self._stop_event.is_set():
            if not self.circuit_breaker.allow_request():
                await asyncio.sleep(1.0)
                continue
            try:
                async with self._connect_fn(url, open_timeout=10) as ws:
                    self._connected = True
                    self.circuit_breaker.record_success()
                    attempt = 0
                    if self._symbols:
                        await ws.send(
                            json.dumps(
                                {
                                    "action": "subscribe",
                                    "params": {"symbols": ",".join(self._symbols)},
                                }
                            )
                        )
                    while not self._stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                            await self.handle_raw_message(raw)
                        except asyncio.TimeoutError:
                            continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._connected = False
                self._last_error = str(exc).replace(self._api_key or "", "***REDACTED***")
                self.circuit_breaker.record_failure()
                attempt += 1
                if not self.backoff.can_retry(attempt):
                    self._running = False
                    break
                await asyncio.sleep(self.backoff.compute_delay(attempt))

    def status(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "connected": self._connected,
            "entitlement_available": self._entitlement_available,
            "subscribed_symbols": list(self._symbols),
            "buffered_messages": len(self._buffer),
            "dropped_duplicates": self._dropped_duplicates,
            "last_message_at": self._last_message_at.isoformat() if self._last_message_at else None,
            "last_error": self._last_error,
        }
