"""Rate, concurrency, per-market, and live-priority resource controls for replay."""

import asyncio
from datetime import datetime, timezone
from uuid import UUID

from app.market_data.replay.schemas import ReplayResourceLimits
from app.market_data.scheduler.backpressure import BackpressureController


class ReplayResourceController:
    """Enforces bounded concurrency, per-market caps, duration guards, and live priority."""

    def __init__(
        self,
        *,
        live_backpressure: BackpressureController | None = None,
    ) -> None:
        self._live_backpressure = live_backpressure
        self._active_per_market: dict[str, set[UUID]] = {}
        self.live_priority_yields: int = 0
        self.throttle_sleeps: int = 0

    def acquire_market_slot(self, market: str, replay_id: UUID, limits: ReplayResourceLimits) -> None:
        key = market.upper()
        active = self._active_per_market.setdefault(key, set())
        if replay_id not in active and len(active) >= limits.max_per_market_jobs:
            raise RuntimeError(
                f"Per-market replay limit ({limits.max_per_market_jobs}) reached for {key}."
            )
        active.add(replay_id)

    def release_market_slot(self, market: str, replay_id: UUID) -> None:
        key = market.upper()
        active = self._active_per_market.get(key)
        if active is not None:
            active.discard(replay_id)

    def active_jobs_for_market(self, market: str) -> int:
        return len(self._active_per_market.get(market.upper(), set()))

    def check_duration(self, started_at: datetime, limits: ReplayResourceLimits) -> None:
        elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
        if elapsed > limits.max_duration_seconds:
            raise TimeoutError(
                f"Replay exceeded max_duration_seconds ({limits.max_duration_seconds}s)."
            )

    async def apply_throttling_and_live_priority(self, limits: ReplayResourceLimits) -> None:
        """Yield to live processing when backpressure is elevated and apply configured throttling."""
        if (
            limits.yield_on_live_backpressure
            and self._live_backpressure is not None
            and (self._live_backpressure.is_saturated or self._live_backpressure.is_degraded)
        ):
            self.live_priority_yields += 1
            await asyncio.sleep(0.05)

        if limits.throttle_delay_ms > 0:
            self.throttle_sleeps += 1
            await asyncio.sleep(limits.throttle_delay_ms / 1000.0)
