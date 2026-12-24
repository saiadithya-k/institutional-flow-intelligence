"""Deterministic WindowLifecycleManager with idempotent finalization & rebuild tracking."""

from collections import deque
from datetime import datetime, timedelta, timezone

from app.core.bounded import put_bounded
from app.entitlements.enums import DataAccessScope, DataClassification
from app.market_data.scheduler.calendars import MarketCalendarResolver
from app.market_data.scheduler.enums import LateEventClassification, WindowState
from app.market_data.scheduler.schemas import (
    EventAssignmentResult,
    ProcessingWindowRecord,
    SchedulerConfig,
    SchedulerJobRecord,
    SchedulerMetrics,
    WindowCheckpoint,
    WindowRebuildRecord,
)
from app.market_data.scheduler.watermark import WatermarkTracker

MAX_WINDOWS = 20_000
MAX_JOBS = 50_000
MAX_REBUILDS = 1_000


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def compute_deterministic_window_id(
    *,
    provider_code: str,
    market: str,
    scope_key: str,
    timeframe: str,
    window_start: datetime,
) -> str:
    return (
        f"{provider_code.strip().upper()}:{market.strip().upper()}:"
        f"{scope_key.strip()}:{timeframe.strip().lower()}:{_to_utc(window_start).isoformat()}"
    )


class WindowLifecycleManager:
    """Manages window creation, incremental updates, finalization, rebuilds, and checkpoints."""

    def __init__(
        self,
        *,
        config: SchedulerConfig | None = None,
        calendar: MarketCalendarResolver | None = None,
    ) -> None:
        self.config = config or SchedulerConfig()
        self.calendar = calendar or MarketCalendarResolver()
        self.watermark_tracker = WatermarkTracker(self.config)
        self._windows: dict[str, ProcessingWindowRecord] = {}
        self._checkpoints: dict[str, WindowCheckpoint] = {}
        self._rebuilds: deque[WindowRebuildRecord] = deque(maxlen=MAX_REBUILDS)
        self._jobs: dict[str, SchedulerJobRecord] = {}
        self.metrics = SchedulerMetrics()

    def assign_event(
        self,
        *,
        event_id: str,
        provider_code: str,
        market: str,
        exchange: str,
        scope_key: str,
        timeframe: str,
        event_timestamp: datetime | None,
        ingestion_timestamp: datetime,
        processing_timestamp: datetime,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        access_scope: DataAccessScope = DataAccessScope.TEAM,
    ) -> EventAssignmentResult:
        proc_utc = _to_utc(processing_timestamp)
        ing_utc = _to_utc(ingestion_timestamp)

        # Never substitute processing time for missing source event time
        if event_timestamp is None:
            self.metrics.events_future_rejected += 1
            dummy = ProcessingWindowRecord(
                window_id="INVALID_MISSING_EVENT_TIME",
                provider_code=provider_code,
                market=market,
                exchange=exchange,
                scope_key=scope_key,
                timeframe=timeframe,
                window_start=proc_utc,
                window_end=proc_utc,
                state=WindowState.INVALIDATED,
                data_classification=data_classification,
                access_scope=access_scope,
            )
            return EventAssignmentResult(
                window=dummy,
                lateness=LateEventClassification.FUTURE_REJECTED,
                event_timestamp=proc_utc,
                ingestion_timestamp=ing_utc,
                processing_timestamp=proc_utc,
                rejected=True,
                rejection_reason="Missing source event_timestamp; refusing to substitute processing time.",
            )

        ev_utc = _to_utc(event_timestamp)
        w_start, w_end = self.calendar.get_window_bounds(
            event_timestamp_utc=ev_utc,
            timeframe=timeframe,
            market=market,
        )
        wid = compute_deterministic_window_id(
            provider_code=provider_code,
            market=market,
            scope_key=scope_key,
            timeframe=timeframe,
            window_start=w_start,
        )

        win = self._windows.get(wid)
        if win is None:
            win = ProcessingWindowRecord(
                window_id=wid,
                provider_code=provider_code.upper(),
                market=market.upper(),
                exchange=exchange.upper(),
                scope_key=scope_key,
                timeframe=timeframe.lower(),
                window_start=w_start,
                window_end=w_end,
                state=WindowState.OPEN,
                data_classification=data_classification,
                access_scope=access_scope,
            )
            put_bounded(self._windows, wid, win, MAX_WINDOWS)
            self.metrics.windows_opened += 1

        lateness = self.watermark_tracker.classify_event(
            event_timestamp=ev_utc,
            processing_timestamp=proc_utc,
            window=win,
        )
        if lateness == LateEventClassification.FUTURE_REJECTED:
            self.metrics.events_future_rejected += 1
            return EventAssignmentResult(
                window=win,
                lateness=lateness,
                event_timestamp=ev_utc,
                ingestion_timestamp=ing_utc,
                processing_timestamp=proc_utc,
                rejected=True,
                rejection_reason=f"Future event_timestamp {ev_utc.isoformat()} rejected.",
            )

        wm = self.watermark_tracker.advance(
            provider_code=provider_code,
            market=market,
            timeframe=timeframe,
            event_timestamp=ev_utc,
        )

        requires_rebuild = False
        late_inc = 0
        new_state = win.state
        new_reb_cnt = win.rebuild_count
        new_prov = win.is_provisional

        if lateness == LateEventClassification.ON_TIME:
            self.metrics.events_on_time += 1
        elif lateness == LateEventClassification.LATE_WITHIN_TOLERANCE:
            self.metrics.events_late_within_tolerance += 1
            late_inc = 1
        elif lateness == LateEventClassification.LATE_REQUIRES_REBUILD:
            self.metrics.events_late_rebuild += 1
            late_inc = 1
            requires_rebuild = True
            new_state = WindowState.REBUILDING
            new_reb_cnt += 1
            new_prov = True
            self._rebuilds.append(
                WindowRebuildRecord(
                    window_id=wid,
                    trigger_event_id=event_id,
                    previous_version=win.rebuild_count + 1,
                    new_version=new_reb_cnt + 1,
                    reason="Late event arrived within rebuild grace period after finalization.",
                    completed_at=proc_utc,
                    data_classification=data_classification,
                )
            )
            self.metrics.windows_rebuilt += 1
        elif lateness == LateEventClassification.TOO_LATE:
            self.metrics.events_too_late += 1
            late_inc = 1
            return EventAssignmentResult(
                window=win,
                lateness=lateness,
                event_timestamp=ev_utc,
                ingestion_timestamp=ing_utc,
                processing_timestamp=proc_utc,
                rejected=True,
                rejection_reason="Event exceeded rebuild_grace_seconds (TOO_LATE).",
            )

        updated = win.model_copy(
            update={
                "state": new_state,
                "current_watermark": wm,
                "received_event_count": win.received_event_count + 1,
                "late_event_count": win.late_event_count + late_inc,
                "rebuild_count": new_reb_cnt,
                "is_provisional": new_prov,
                "last_event_at": ev_utc,
                "completeness_pct": min(100.0, round((win.received_event_count + 1) * 10.0, 2)),
            }
        )
        self._windows[wid] = updated
        self.metrics.incremental_updates += 1

        checkpoint = WindowCheckpoint(
            window_id=wid,
            provider_code=updated.provider_code,
            market=updated.market,
            timeframe=updated.timeframe,
            last_event_id=event_id,
            last_event_timestamp=ev_utc,
            watermark=wm,
            data_classification=data_classification,
        )
        put_bounded(self._checkpoints, wid, checkpoint, MAX_WINDOWS)

        return EventAssignmentResult(
            window=updated,
            lateness=lateness,
            event_timestamp=ev_utc,
            ingestion_timestamp=ing_utc,
            processing_timestamp=proc_utc,
            requires_rebuild=requires_rebuild,
        )

    def try_finalize_window(
        self,
        *,
        window_id: str,
        current_time_utc: datetime,
    ) -> tuple[ProcessingWindowRecord, bool]:
        """Finalize window if watermark/lateness satisfied. Returns (window, newly_finalized)."""
        win = self._windows.get(window_id)
        if win is None:
            raise KeyError(f"Window {window_id} not found")
        if win.state == WindowState.FINALIZED:
            self.metrics.duplicate_finalizations_prevented += 1
            return win, False

        now_utc = _to_utc(current_time_utc)
        ready_at = _to_utc(win.window_end) + timedelta(seconds=self.config.allowed_lateness_seconds)
        if now_utc < ready_at:
            closing = win.model_copy(
                update={"state": WindowState.CLOSING if now_utc >= _to_utc(win.window_end) else win.state}
            )
            self._windows[window_id] = closing
            return closing, False

        finalized = win.model_copy(
            update={
                "state": WindowState.FINALIZED,
                "is_provisional": False,
                "closed_at": win.closed_at or _to_utc(win.window_end),
                "finalized_at": now_utc,
                "completeness_pct": 100.0 if win.received_event_count > 0 else 0.0,
            }
        )
        self._windows[window_id] = finalized
        self.metrics.windows_finalized += 1
        return finalized, True

    def register_job_idempotent(self, job: SchedulerJobRecord) -> tuple[SchedulerJobRecord, bool]:
        """Register a scheduler job idempotently by job_id."""
        existing = self._jobs.get(job.job_id)
        if existing is not None:
            return existing, False
        put_bounded(self._jobs, job.job_id, job, MAX_JOBS)
        return job, True

    def get_window(self, window_id: str) -> ProcessingWindowRecord | None:
        return self._windows.get(window_id)

    def list_windows(self) -> list[ProcessingWindowRecord]:
        return sorted(self._windows.values(), key=lambda w: w.window_start, reverse=True)

    def list_checkpoints(self) -> list[WindowCheckpoint]:
        return list(self._checkpoints.values())

    def list_rebuilds(self) -> list[WindowRebuildRecord]:
        return list(self._rebuilds)
