"""Bounded concurrency & backpressure controller for M2.4.3."""

import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from app.market_data.scheduler.schemas import SchedulerConfig


class BackpressureController:
    """Bounds in-flight work and detects queue-lag or worker saturation without dropping events."""

    def __init__(self, config: SchedulerConfig) -> None:
        self.config = config
        self._semaphore = asyncio.Semaphore(config.max_in_flight)
        self.in_flight: int = 0
        self.max_observed_in_flight: int = 0
        self.current_lag: int = 0
        self.degraded_events: int = 0

    @property
    def is_saturated(self) -> bool:
        return self.in_flight >= max(1, int(self.config.max_in_flight * 0.85))

    @property
    def is_degraded(self) -> bool:
        return self.is_saturated or self.current_lag >= self.config.lag_degraded_threshold

    def update_lag(self, lag: int) -> bool:
        self.current_lag = max(0, lag)
        if self.is_degraded:
            self.degraded_events += 1
        return self.is_degraded

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[None]:
        await self._semaphore.acquire()
        self.in_flight += 1
        if self.in_flight > self.max_observed_in_flight:
            self.max_observed_in_flight = self.in_flight
        try:
            yield
        finally:
            self.in_flight = max(0, self.in_flight - 1)
            self._semaphore.release()
