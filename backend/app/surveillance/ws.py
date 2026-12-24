"""Additive in-app WebSocket broadcast hub for Institutional Surveillance."""

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class SurveillanceWebSocketHub:
    """Manages authenticated user-scoped WebSocket connections with sequence numbers."""

    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._sequence: int = 0
        self._lock = asyncio.Lock()

    async def connect(self, *, user_id: UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[user_id].add(websocket)

    async def disconnect(self, *, user_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            sockets = self._connections.get(user_id)
            if sockets and websocket in sockets:
                sockets.discard(websocket)
                if not sockets:
                    self._connections.pop(user_id, None)

    @property
    def active_connection_count(self) -> int:
        return sum(len(sockets) for sockets in self._connections.values())

    async def broadcast_to_user(
        self,
        *,
        owner_user_id: UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> int:
        async with self._lock:
            self._sequence += 1
            seq = self._sequence
            targets = list(self._connections.get(owner_user_id, set()))

        if not targets:
            return 0

        message = {
            "event_type": event_type,
            "seq": seq,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        delivered = 0
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
                delivered += 1
            except Exception as exc:
                logger.debug("Closing dead surveillance WebSocket: %s", exc)
                dead.append(ws)
        if dead:
            async with self._lock:
                sockets = self._connections.get(owner_user_id)
                if sockets:
                    for ws in dead:
                        sockets.discard(ws)
                    if not sockets:
                        self._connections.pop(owner_user_id, None)
        return delivered
