"""Upstox Market Data Feed V3 WebSocket manager with protobuf decoding and subscription budgeting."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import json
import logging
from typing import Any
from uuid import uuid4

import websockets

from app.agent_framework.config import BackoffConfig
from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.market_data.providers.upstox.client import UpstoxClient
from app.market_data.providers.upstox.protobuf_decoder import decode_feed_response
from app.market_data.providers.upstox.schemas import UpstoxFeedMessage
from app.market_data.providers.upstox.validators import validate_subscription_budget

logger = logging.getLogger(__name__)


class UpstoxWebSocketManager:
    """Manages Upstox Market Data Feed V3 WebSocket lifecycle, decoding, and deduplication."""

    def __init__(
        self,
        *,
        client: UpstoxClient,
        max_reconnect_attempts: int = 5,
        reconnect_backoff_seconds: float = 2.0,
        heartbeat_timeout_seconds: float = 30.0,
        max_buffer_size: int = 2000,
        on_message: Callable[[UpstoxFeedMessage], Awaitable[None]] | None = None,
    ) -> None:
        self.client = client
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self.on_message = on_message
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=reconnect_backoff_seconds,
                max_delay_seconds=60.0,
                multiplier=2.0,
                max_retries=max_reconnect_attempts,
            )
        )
        self.subscriptions: dict[str, set[str]] = {}
        self.buffer: deque[UpstoxFeedMessage] = deque(maxlen=max_buffer_size)
        self._seen_keys: deque[tuple[str, str, str]] = deque(maxlen=10_000)
        self._seen_set: set[tuple[str, str, str]] = set()
        self.running = False
        self.connected = False
        self.last_heartbeat_at: datetime | None = None
        self.last_error: str | None = None
        self.reconnect_count = 0
        self.messages_received = 0
        self.duplicates_dropped = 0
        self._task: asyncio.Task[None] | None = None
        self._ws: Any = None

    def subscription_counts(self) -> dict[str, int]:
        """Return active subscription counts per feed mode."""
        return {mode: len(keys) for mode, keys in self.subscriptions.items()}

    def subscribe(self, instrument_keys: list[str], *, mode: str = "ltpc") -> None:
        """Validate and register instrument subscriptions against official V3 limits."""
        cleaned = [k.strip() for k in instrument_keys if k.strip()]
        existing = self.subscriptions.get(mode, set())
        new_keys = [k for k in cleaned if k not in existing]
        validate_subscription_budget(
            mode=mode,
            requested_keys=new_keys,
            existing_counts=self.subscription_counts(),
        )
        self.subscriptions.setdefault(mode, set()).update(new_keys)

    def unsubscribe(self, instrument_keys: list[str], *, mode: str | None = None) -> None:
        """Remove instrument subscriptions for a mode or across all modes."""
        targets = {k.strip() for k in instrument_keys if k.strip()}
        modes = [mode] if mode else list(self.subscriptions.keys())
        for m in modes:
            if m in self.subscriptions:
                self.subscriptions[m].difference_update(targets)

    @staticmethod
    def build_subscription_frame(*, method: str, mode: str, instrument_keys: list[str]) -> str:
        """Build an Upstox V3 JSON control frame ('sub' or 'unsub')."""
        return json.dumps(
            {
                "guid": str(uuid4()),
                "method": method,
                "data": {
                    "mode": mode,
                    "instrumentKeys": instrument_keys,
                },
            }
        )

    async def handle_binary_frame(self, payload: bytes) -> UpstoxFeedMessage | None:
        """Decode a binary protobuf frame, drop duplicate ticks, and buffer the message."""
        decoded = decode_feed_response(payload)
        self.last_heartbeat_at = datetime.now(timezone.utc)
        unique_ticks = []
        for tick in decoded.ticks:
            dedup_key = (
                tick.instrument_key,
                tick.source_timestamp_utc.isoformat(),
                tick.feed_mode,
            )
            if dedup_key in self._seen_set:
                self.duplicates_dropped += 1
                continue
            if len(self._seen_keys) == self._seen_keys.maxlen:
                oldest = self._seen_keys.popleft()
                self._seen_set.discard(oldest)
            self._seen_keys.append(dedup_key)
            self._seen_set.add(dedup_key)
            unique_ticks.append(tick)

        if not unique_ticks and decoded.ticks:
            return None

        clean_msg = decoded.model_copy(update={"ticks": unique_ticks})
        self.messages_received += 1
        self.buffer.append(clean_msg)
        if self.on_message is not None:
            await self.on_message(clean_msg)
        return clean_msg

    async def start(self) -> None:
        """Start the background WebSocket connection loop if not already running."""
        if self.running:
            return
        self.running = True
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Gracefully stop the WebSocket manager and close any open socket."""
        self.running = False
        self.connected = False
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run_loop(self) -> None:
        attempt = 0
        while self.running:
            attempt += 1
            try:
                ws_uri = await self.client.get_market_feed_authorized_uri()
                async with websockets.connect(
                    ws_uri,
                    ping_interval=self.heartbeat_timeout_seconds,
                    ping_timeout=self.heartbeat_timeout_seconds,
                ) as ws:
                    self._ws = ws
                    self.connected = True
                    self.last_heartbeat_at = datetime.now(timezone.utc)
                    attempt = 0
                    for mode, keys in self.subscriptions.items():
                        if keys:
                            await ws.send(
                                self.build_subscription_frame(
                                    method="sub",
                                    mode=mode,
                                    instrument_keys=sorted(keys),
                                )
                            )
                    async for raw in ws:
                        if not self.running:
                            break
                        if isinstance(raw, (bytes, bytearray)):
                            await self.handle_binary_frame(bytes(raw))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.connected = False
                self.last_error = str(exc)
                self.reconnect_count += 1
                if not self.running or not self.backoff.can_retry(attempt):
                    self.running = False
                    break
                await asyncio.sleep(self.backoff.compute_delay(attempt))
        self.connected = False

    def status(self) -> dict[str, Any]:
        """Return connection health and subscription diagnostics."""
        return {
            "running": self.running,
            "connected": self.connected,
            "subscriptions": self.subscription_counts(),
            "messages_received": self.messages_received,
            "duplicates_dropped": self.duplicates_dropped,
            "reconnect_count": self.reconnect_count,
            "last_heartbeat_at": (
                self.last_heartbeat_at.isoformat() if self.last_heartbeat_at else None
            ),
            "last_error": self.last_error,
        }
