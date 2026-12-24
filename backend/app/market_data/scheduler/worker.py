"""Supervised background Redis Streams worker with single-owner guard & reconnect."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import logging
import time
from typing import Any

from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.scheduler.backpressure import BackpressureController
from app.market_data.scheduler.enums import WorkerState
from app.market_data.scheduler.schemas import SchedulerConfig, WorkerStatusRecord

logger = logging.getLogger(__name__)

TRIM_EVERY = 5_000


class SupervisedStreamWorker:
    """Runs a supervised, recoverable consumer loop isolated to either shared or personal streams."""

    def __init__(
        self,
        *,
        worker_id: str,
        stream_name: str,
        group_name: str,
        backbone: EventBackboneService,
        on_event: Any,
        config: SchedulerConfig,
        is_personal: bool = False,
        backpressure: BackpressureController | None = None,
        on_heartbeat: Any = None,
        heartbeat_interval_seconds: float = 15.0,
        save_batch: Callable[[], Awaitable[Any]] | None = None,
        on_idle: Callable[[], Awaitable[Any]] | None = None,
        trim_stream: bool = False,
    ) -> None:
        """
        `save_batch` writes results the handler held back; messages are acknowledged after it.
        `on_idle` runs about once a second, but only when every waiting message was processed.
        `trim_stream` deletes finished messages, for streams that only consumer groups read.
        """
        if is_personal and not stream_name.startswith("ifi:personal:"):
            raise ValueError("Personal worker must consume an 'ifi:personal:*' stream.")
        if not is_personal and stream_name.startswith("ifi:personal:"):
            raise ValueError("Shared worker cannot consume a personal stream.")

        self.worker_id = worker_id
        self.stream_name = stream_name
        self.group_name = group_name
        self.backbone = backbone
        self.on_event = on_event
        self.config = config
        self.is_personal = is_personal
        self.backpressure = backpressure or BackpressureController(config)
        self.on_heartbeat = on_heartbeat
        self.heartbeat_interval_seconds = max(1.0, heartbeat_interval_seconds)
        self.save_batch = save_batch
        self.on_idle = on_idle
        self.trim_stream = trim_stream
        self._processed_since_trim = 0
        self._last_idle_at = 0.0
        self._last_emitted_heartbeat_at: datetime | None = None

        self.status = WorkerStatusRecord(
            worker_id=worker_id,
            stream_name=stream_name,
            group_name=group_name,
            is_personal=is_personal,
            state=WorkerState.STOPPED,
        )
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self.status.state = WorkerState.STARTING
        self._task = asyncio.create_task(self._run_loop(), name=f"worker:{self.worker_id}")
        await asyncio.sleep(0)

    async def stop(self) -> None:
        if self._task is None:
            self.status.state = WorkerState.STOPPED
            return
        self.status.state = WorkerState.STOPPING
        self._stop_event.set()
        try:
            await asyncio.wait_for(self._task, timeout=5.0)
        except asyncio.TimeoutError:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self.status.state = WorkerState.STOPPED

    async def run_once(self) -> int:
        """Execute a single bounded poll + pending recovery cycle; returns processed count."""
        now_hb = datetime.now(timezone.utc)
        self.status.last_heartbeat_at = now_hb
        processed = 0

        async def _dispatch(env: StandardEventEnvelope) -> dict[str, Any]:
            async with self.backpressure.acquire():
                self.status.in_flight = self.backpressure.in_flight
                res = await self.on_event(env)
                self.status.in_flight = self.backpressure.in_flight
                return res

        # Results left over from a failed save go first, before their messages are read again.
        if self.save_batch is not None:
            await self.save_batch()

        # 1. Process new messages
        recs = await self.backbone.consume_and_process(
            stream_name=self.stream_name,
            group_name=self.group_name,
            consumer_name=self.worker_id,
            handler=_dispatch,
            count=self.config.batch_size,
            block_ms=50,
            save_batch=self.save_batch,
        )
        processed += len(recs)

        # 2. Recover any abandoned pending messages
        recovered = await self.backbone.recover_pending(
            stream_name=self.stream_name,
            group_name=self.group_name,
            consumer_name=self.worker_id,
            handler=_dispatch,
            min_idle_ms=self.config.pending_claim_idle_ms,
            count=self.config.batch_size,
            save_batch=self.save_batch,
        )
        processed += len(recovered)

        if processed > 0:
            self.status.processed_count += processed
            self.status.last_successful_processing_at = datetime.now(timezone.utc)
            self._processed_since_trim += processed
        elif self.on_idle is not None and time.monotonic() - self._last_idle_at >= 1.0:
            self._last_idle_at = time.monotonic()
            await self.on_idle()
        if self.trim_stream and self._processed_since_trim >= TRIM_EVERY:
            self._processed_since_trim = 0
            await self.backbone.consumer_manager.trim_acknowledged(stream_name=self.stream_name)

        self.status.state = (
            WorkerState.DEGRADED if self.backpressure.is_degraded else WorkerState.RUNNING
        )
        if self.on_heartbeat is not None and (
            processed > 0
            or self._last_emitted_heartbeat_at is None
            or (now_hb - self._last_emitted_heartbeat_at).total_seconds() >= self.heartbeat_interval_seconds
        ):
            self._last_emitted_heartbeat_at = now_hb
            try:
                maybe_coro = self.on_heartbeat(self.status)
                if asyncio.iscoroutine(maybe_coro):
                    await maybe_coro
            except Exception as exc:
                logger.debug("Worker %s heartbeat callback error: %s", self.worker_id, exc)
        return processed

    async def _run_loop(self) -> None:
        self.status.state = WorkerState.RUNNING
        while not self._stop_event.is_set():
            try:
                if await self.run_once():
                    await asyncio.sleep(0)
                    continue  # More may be waiting, so do not pause.
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status.error_count += 1
                self.status.reconnect_count += 1
                self.status.last_error = str(exc)
                self.status.state = WorkerState.DEGRADED
                logger.warning("Worker %s transient error (reconnecting): %s", self.worker_id, exc)
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.config.poll_interval_seconds,
                )
            except asyncio.TimeoutError:
                continue
