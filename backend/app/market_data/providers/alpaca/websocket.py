"""Asynchronous WebSocket manager for Alpaca IEX stock stream (Basic 30-symbol cap)."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import json
import logging
from typing import Any

import websockets

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.market_data.providers.alpaca.constants import ALPACA_BASIC_MAX_WS_SYMBOLS
from app.market_data.providers.alpaca.validators import AlpacaValidationError

logger = logging.getLogger(__name__)


class AlpacaWebSocketManager:
    """Manages wss://stream.data.alpaca.markets/v2/iex with Basic plan limits."""

    def __init__(
        self,
        *,
        ws_url: str = "wss://stream.data.alpaca.markets/v2/iex",
        api_key: str | None = None,
        api_secret: str | None = None,
        max_symbols: int = ALPACA_BASIC_MAX_WS_SYMBOLS,
        max_retries: int = 3,
        max_buffer_size: int = 1000,
        connect_fn: Callable[..., Any] | None = None,
        on_message: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        if "/sip" in ws_url.lower():
            raise AlpacaValidationError("SIP WebSocket stream is not permitted on Basic plan; use /v2/iex.")
        self.ws_url = ws_url
        self._api_key = api_key.strip() if api_key else None
        self._api_secret = api_secret.strip() if api_secret else None
        self.max_symbols = min(max_symbols, ALPACA_BASIC_MAX_WS_SYMBOLS)
        self._connect_fn = connect_fn or websockets.connect
        self.on_message = on_message

        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(initial_delay_seconds=1.0, max_delay_seconds=60.0, multiplier=2.0, max_retries=max_retries)
        )
        self.circuit_breaker = CircuitBreaker(
            "alpaca_iex_ws",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )
        self._trade_symbols: list[str] = []
        self._quote_symbols: list[str] = []
        self._bar_symbols: list[str] = []
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer_size)
        self._seen_keys: deque[str] = deque(maxlen=max_buffer_size)
        self._running = False
        self._connected = False
        self._authenticated = False
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._last_error: str | None = None
        self._last_message_at: datetime | None = None
        self._dropped_duplicates = 0

    def set_subscriptions(
        self,
        *,
        trades: list[str] | None = None,
        quotes: list[str] | None = None,
        bars: list[str] | None = None,
    ) -> None:
        t_list = list(dict.fromkeys(s.strip().upper() for s in (trades or []) if s.strip()))
        q_list = list(dict.fromkeys(s.strip().upper() for s in (quotes or []) if s.strip()))
        b_list = list(dict.fromkeys(s.strip().upper() for s in (bars or []) if s.strip()))
        combined_tq = set(t_list) | set(q_list)
        if len(combined_tq) > self.max_symbols:
            raise AlpacaValidationError(
                f"Alpaca Basic plan allows at most {self.max_symbols} trade/quote WebSocket symbols "
                f"(requested {len(combined_tq)})."
            )
        self._trade_symbols = t_list
        self._quote_symbols = q_list
        self._bar_symbols = b_list

    async def start(self) -> None:
        if not (self._api_key and self._api_secret):
            raise ValueError("ALPACA_API_KEY and ALPACA_API_SECRET are required for WebSocket.")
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
        self._authenticated = False

    async def handle_raw_message(self, raw_text: str) -> int:
        """Handle batched Alpaca WebSocket message array; returns count of newly buffered items."""
        items = json.loads(raw_text)
        if not isinstance(items, list):
            items = [items]
        accepted = 0
        for msg in items:
            t = msg.get("T")
            if t == "success":
                if msg.get("msg") == "authenticated":
                    self._authenticated = True
                continue
            if t == "error":
                self._last_error = str(msg.get("msg") or "Alpaca stream error")
                continue
            if t in ("t", "q", "b"):
                sym = msg.get("S")
                ts = msg.get("t")
                key = f"alpaca:{t}:{sym}:{ts}:{msg.get('x', '')}:{msg.get('i', '')}"
                if key in self._seen_keys:
                    self._dropped_duplicates += 1
                    continue
                self._seen_keys.append(key)
                self._last_message_at = datetime.now(timezone.utc)
                self._buffer.append(msg)
                accepted += 1
                if self.on_message is not None:
                    try:
                        await self.on_message(msg)
                    except (KeyError, TypeError, ValueError) as exc:
                        logger.warning("Skipped an unreadable Alpaca message: %r", exc)
        return accepted

    async def _run_loop(self) -> None:
        attempt = 0
        while not self._stop_event.is_set():
            if not self.circuit_breaker.allow_request():
                await asyncio.sleep(1.0)
                continue
            try:
                async with self._connect_fn(self.ws_url, open_timeout=10) as ws:
                    self._connected = True
                    self.circuit_breaker.record_success()
                    attempt = 0
                    await ws.send(
                        json.dumps(
                            {
                                "action": "auth",
                                "key": self._api_key,
                                "secret": self._api_secret,
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "action": "subscribe",
                                "trades": self._trade_symbols,
                                "quotes": self._quote_symbols,
                                "bars": self._bar_symbols,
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
                self._authenticated = False
                self._last_error = str(exc)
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
            "authenticated": self._authenticated,
            "feed": "iex",
            "subscriptions": {
                "trades": self._trade_symbols,
                "quotes": self._quote_symbols,
                "bars": self._bar_symbols,
            },
            "buffered_messages": len(self._buffer),
            "dropped_duplicates": self._dropped_duplicates,
            "last_message_at": self._last_message_at.isoformat() if self._last_message_at else None,
            "last_error": self._last_error,
        }
