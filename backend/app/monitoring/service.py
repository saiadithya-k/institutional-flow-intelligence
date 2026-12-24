"""PipelineMonitoringService aggregating M2.4.1-M2.4.4 telemetry, diagnostics, and alerts."""

from collections import deque
from datetime import datetime, timezone
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.entitlements.enums import DataClassification
from app.monitoring.enums import (
    AlertConditionType,
    AlertSeverity,
    DiagnosticFailureCategory,
    PipelineMonitorStatus,
)
from app.monitoring.models import PipelineDiagnosticAlert, PipelineDiagnosticRecord
from app.monitoring.schemas import (
    ConsumerHealthSnapshot,
    DiagnosticAlertRecord,
    DiagnosticRecord,
    EventBackboneMonitorSnapshot,
    MonitoringHealthSummary,
    MonitoringMetricsSnapshot,
    PipelineExecutionTelemetry,
    ProviderHealthSnapshot,
    ReplayMonitorSnapshot,
    RiskAndPaperExecutionSnapshot,
    SchedulerMonitorSnapshot,
    StageExecutionTelemetry,
)

_SECRET_PATTERN = re.compile(
    r"(?i)(api_key|secret|token|password|authorization|bearer)\s*[:=]\s*[^\s,;]+"
)


def sanitize_error_text(text: str) -> str:
    """Redact potential credentials from diagnostic descriptions."""
    return _SECRET_PATTERN.sub(r"\1=[REDACTED]", text)


class PipelineMonitoringService:
    """Non-intrusive observability, diagnostics, and alert-deduplication service."""

    def __init__(
        self,
        *,
        orchestration_service: Any = None,
        event_backbone_service: Any = None,
        scheduler_service: Any = None,
        replay_service: Any = None,
        provider_registry: Any = None,
        db_engine: Any = None,
        redis_client: Any = None,
        session: AsyncSession | None = None,
        consumer_inactivity_threshold_seconds: float = 120.0,
        stale_data_threshold_seconds: float = 900.0,
        high_latency_threshold_ms: float = 5000.0,
        dlq_growth_threshold: int = 5,
        backlog_threshold: int = 100,
    ) -> None:
        self.orchestration = orchestration_service
        self.event_backbone = event_backbone_service
        self.scheduler = scheduler_service
        self.replay = replay_service
        self.provider_registry = provider_registry
        self.db_engine = db_engine
        self.redis = redis_client
        self.session = session

        self.consumer_inactivity_threshold_seconds = consumer_inactivity_threshold_seconds
        self.stale_data_threshold_seconds = stale_data_threshold_seconds
        self.high_latency_threshold_ms = high_latency_threshold_ms
        self.dlq_growth_threshold = dlq_growth_threshold
        self.backlog_threshold = backlog_threshold

        self._diagnostics: deque[DiagnosticRecord] = deque(maxlen=1_000)
        self._alerts: dict[str, DiagnosticAlertRecord] = {}
        self._consumers: dict[str, ConsumerHealthSnapshot] = {}
        self._scheduler_jobs: dict[str, dict[str, Any]] = {}
        self._provider_stats: dict[str, ProviderHealthSnapshot] = {}
        self._risk_paper_stats = RiskAndPaperExecutionSnapshot()
        self._execution_latencies_ms: list[float] = []

    def register_consumer_heartbeat(self, snap: ConsumerHealthSnapshot) -> None:
        self._consumers[f"{snap.stream_name}:{snap.group_name}:{snap.consumer_name}"] = snap

    def register_scheduler_job_status(
        self,
        *,
        job_id: str,
        enabled: bool = True,
        last_execution_at: datetime | None = None,
        next_scheduled_execution_at: datetime | None = None,
        duration_ms: float = 0.0,
        missed: bool = False,
        failed: bool = False,
        consecutive_failures: int = 0,
    ) -> None:
        self._scheduler_jobs[job_id] = {
            "job_id": job_id,
            "enabled": enabled,
            "last_execution_at": last_execution_at,
            "next_scheduled_execution_at": next_scheduled_execution_at,
            "duration_ms": duration_ms,
            "missed": missed,
            "failed": failed,
            "consecutive_failures": consecutive_failures,
        }

    def record_provider_telemetry(self, snap: ProviderHealthSnapshot) -> None:
        if snap.provider_code.upper() == "UPSTOX":
            # Never expose personal-restricted telemetry on unauthenticated shared routes
            return
        self._provider_stats[snap.provider_code.upper()] = snap

    def list_pipelines(self) -> list[PipelineExecutionTelemetry]:
        if self.orchestration is None:
            return []
        orch = getattr(self.orchestration, "orchestrator", None)
        runs = getattr(orch, "_runs", {}) if orch is not None else {}
        out: list[PipelineExecutionTelemetry] = []
        for run in runs.values():
            ctx = run.context
            if ctx.data_classification == DataClassification.PERSONAL_RESTRICTED:
                continue
            status = PipelineMonitorStatus(run.state.value) if run.state.value in PipelineMonitorStatus.__members__ else PipelineMonitorStatus.COMPLETED
            stages = [
                StageExecutionTelemetry(
                    stage_name=s.stage_name.value,
                    status=s.state.value,
                    duration_ms=float(getattr(s, "duration_ms", 0.0) or 0.0),
                    error_message=getattr(s, "error_message", None),
                )
                for s in getattr(run, "stages", [])
            ]
            out.append(
                PipelineExecutionTelemetry(
                    execution_id=run.pipeline_run_id,
                    pipeline_version=getattr(run, "pipeline_version", "2.4.1"),
                    status=status,
                    correlation_id=ctx.correlation_id,
                    provider_code=ctx.provider_code,
                    market=ctx.market,
                    instrument_id=ctx.instrument_id,
                    started_at=run.started_at,
                    completed_at=getattr(run, "ended_at", None),
                    duration_ms=run.duration_ms,
                    processed_records=1 if status == PipelineMonitorStatus.COMPLETED else 0,
                    failed_records=1 if status == PipelineMonitorStatus.FAILED else 0,
                    stages=stages,
                )
            )
        return out

    def get_pipeline(self, execution_id: UUID) -> PipelineExecutionTelemetry | None:
        for p in self.list_pipelines():
            if p.execution_id == execution_id:
                return p
        return None

    def list_consumers(self) -> list[ConsumerHealthSnapshot]:
        now = datetime.now(timezone.utc)
        out: list[ConsumerHealthSnapshot] = []
        for c in self._consumers.values():
            if c.stream_name.startswith("ifi:personal:"):
                continue
            inactivity = (
                (now - c.last_activity_at).total_seconds()
                if c.last_activity_at is not None
                else 0.0
            )
            warn = (not c.is_active) or (inactivity > self.consumer_inactivity_threshold_seconds)
            out.append(
                c.model_copy(
                    update={"inactivity_seconds": round(inactivity, 2), "inactive_warning": warn}
                )
            )
        return out

    def get_event_backbone_snapshot(self) -> EventBackboneMonitorSnapshot:
        if self.event_backbone is None:
            return EventBackboneMonitorSnapshot()
        proc = getattr(self.event_backbone, "processor", None)
        metrics = getattr(proc, "metrics", None)
        dlq_records = [
            d
            for d in getattr(proc, "dlq_records", [])
            if getattr(d, "data_classification", None) != DataClassification.PERSONAL_RESTRICTED
        ]
        consumers = self.list_consumers()
        inactive = [c.consumer_name for c in consumers if c.inactive_warning]
        return EventBackboneMonitorSnapshot(
            streams_known=len(getattr(self.event_backbone, "known_streams", set())),
            messages_published=getattr(metrics, "messages_published", 0),
            messages_processed=getattr(metrics, "messages_processed", 0),
            messages_failed=getattr(metrics, "messages_failed", 0),
            retry_attempts=getattr(metrics, "retry_attempts", 0),
            dlq_size=len(dlq_records),
            idempotency_conflicts=getattr(metrics, "idempotency_hits", 0),
            pending_messages_total=sum(c.pending_messages for c in consumers),
            consumers_registered=len(consumers),
            consumers_active=sum(1 for c in consumers if not c.inactive_warning),
            inactive_consumers=inactive,
        )

    def get_scheduler_snapshot(self) -> SchedulerMonitorSnapshot:
        workers = self.scheduler.list_workers() if self.scheduler is not None else []
        public_workers = [w for w in workers if not getattr(w, "is_personal", False)]
        running_workers = sum(1 for w in public_workers if str(w.state.value) == "RUNNING")

        jobs = list(self._scheduler_jobs.values())
        enabled = sum(1 for j in jobs if j["enabled"])
        disabled = len(jobs) - enabled
        missed = sum(1 for j in jobs if j["missed"])
        failed = sum(1 for j in jobs if j["failed"])
        repeated = [j["job_id"] for j in jobs if j["consecutive_failures"] >= 2]
        durations = [j["duration_ms"] for j in jobs if j["duration_ms"] > 0]
        last_execs = [j["last_execution_at"] for j in jobs if j["last_execution_at"] is not None]
        next_execs = [j["next_scheduled_execution_at"] for j in jobs if j["next_scheduled_execution_at"] is not None]

        worker_unavail = len(jobs) > 0 and running_workers == 0
        return SchedulerMonitorSnapshot(
            registered_jobs=len(jobs),
            enabled_jobs=enabled,
            disabled_jobs=disabled,
            workers_registered=len(public_workers),
            workers_running=running_workers,
            worker_unavailable_warning=worker_unavail,
            missed_schedules=missed,
            failed_schedules=failed,
            repeated_failure_jobs=repeated,
            last_execution_at=max(last_execs) if last_execs else None,
            next_scheduled_execution_at=min(next_execs) if next_execs else None,
            avg_execution_duration_ms=round(sum(durations) / len(durations), 2) if durations else 0.0,
        )

    def get_replay_snapshot(self) -> ReplayMonitorSnapshot:
        if self.replay is None:
            return ReplayMonitorSnapshot()
        from app.entitlements.enums import DataAccessScope

        jobs = self.replay.list_jobs(scope=DataAccessScope.TEAM)
        return ReplayMonitorSnapshot(
            total_jobs=len(jobs),
            running_jobs=sum(1 for j in jobs if j.state.value == "RUNNING"),
            completed_jobs=sum(1 for j in jobs if j.state.value in ("COMPLETED", "COMPLETED_WITH_ERRORS")),
            failed_jobs=sum(1 for j in jobs if j.state.value == "FAILED"),
            jobs=[
                {
                    "replay_id": str(j.replay_id),
                    "mode": j.mode.value,
                    "state": j.state.value,
                    "instrument_id": j.filters.instrument_id,
                    "timeframe": j.filters.timeframe,
                    "processed_count": j.processed_count,
                    "failed_count": j.failed_count,
                    "failure_reason": j.failure_reason,
                }
                for j in jobs
            ],
        )

    def list_providers(self) -> list[ProviderHealthSnapshot]:
        now = datetime.now(timezone.utc)
        out: list[ProviderHealthSnapshot] = []
        seen: set[str] = set()
        for code, snap in self._provider_stats.items():
            seen.add(code)
            freshness = (
                (now - snap.last_successful_fetch).total_seconds()
                if snap.last_successful_fetch is not None
                else snap.data_freshness_seconds
            )
            stale = freshness is not None and freshness > self.stale_data_threshold_seconds
            out.append(
                snap.model_copy(
                    update={"data_freshness_seconds": freshness, "is_stale": snap.is_stale or stale}
                )
            )
        if self.provider_registry is not None:
            for p in self.provider_registry.list_capabilities():
                code = p.provider_code.upper()
                if code == "UPSTOX" or code in seen:
                    continue
                out.append(ProviderHealthSnapshot(provider_code=code, available=p.is_enabled))
        return sorted(out, key=lambda x: x.provider_code)

    async def record_diagnostic(self, rec: DiagnosticRecord) -> DiagnosticRecord:
        sanitized = rec.model_copy(
            update={"error_description": sanitize_error_text(rec.error_description)}
        )
        self._diagnostics.append(sanitized)
        if self.session is not None:
            try:
                stmt = pg_insert(PipelineDiagnosticRecord).values(
                    id=uuid4(),
                    diagnostic_id=sanitized.diagnostic_id,
                    component=sanitized.component,
                    failure_category=sanitized.failure_category.value,
                    status=sanitized.status,
                    correlation_id=sanitized.correlation_id,
                    related_id=sanitized.related_id,
                    instrument_id=sanitized.instrument_id,
                    error_description=sanitized.error_description,
                    retry_status=sanitized.retry_status,
                    recovery_status=sanitized.recovery_status,
                    metadata_json=sanitized.metadata,
                )
                await self.session.execute(stmt)
                await self.session.commit()
            except Exception:
                await self.session.rollback()
        return sanitized

    def list_diagnostics(
        self,
        *,
        component: str | None = None,
        status: str | None = None,
        error_category: DiagnosticFailureCategory | None = None,
        instrument_id: int | None = None,
        execution_id: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[DiagnosticRecord]:
        items = list(self._diagnostics)
        if component:
            items = [d for d in items if d.component == component]
        if status:
            items = [d for d in items if d.status == status]
        if error_category:
            items = [d for d in items if d.failure_category == error_category]
        if instrument_id is not None:
            items = [d for d in items if d.instrument_id == instrument_id]
        if execution_id:
            items = [d for d in items if d.related_id == execution_id or d.correlation_id == execution_id]
        if start_time:
            items = [d for d in items if d.timestamp >= start_time]
        if end_time:
            items = [d for d in items if d.timestamp <= end_time]
        return items

    async def _raise_alert(
        self,
        *,
        condition: AlertConditionType,
        severity: AlertSeverity,
        component: str,
        target_id: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> DiagnosticAlertRecord:
        dedup_key = f"{condition.value}:{component}:{target_id}"
        now = datetime.now(timezone.utc)
        existing = self._alerts.get(dedup_key)
        if existing is not None:
            existing.occurrence_count += 1
            existing.last_seen_at = now
            existing.is_active = True
            alert = existing
        else:
            alert = DiagnosticAlertRecord(
                dedup_key=dedup_key,
                condition_type=condition,
                severity=severity,
                component=component,
                message=sanitize_error_text(message),
                first_seen_at=now,
                last_seen_at=now,
                details=details or {},
            )
            self._alerts[dedup_key] = alert

        if self.session is not None:
            try:
                stmt = (
                    pg_insert(PipelineDiagnosticAlert)
                    .values(
                        id=uuid4(),
                        alert_id=alert.alert_id,
                        dedup_key=alert.dedup_key,
                        condition_type=alert.condition_type.value,
                        severity=alert.severity.value,
                        component=alert.component,
                        message=alert.message,
                        occurrence_count=alert.occurrence_count,
                        is_active=alert.is_active,
                        first_seen_at=alert.first_seen_at,
                        last_seen_at=alert.last_seen_at,
                        details_json=alert.details,
                    )
                    .on_conflict_do_update(
                        index_elements=["dedup_key"],
                        set_={
                            "occurrence_count": alert.occurrence_count,
                            "last_seen_at": alert.last_seen_at,
                            "is_active": True,
                        },
                    )
                )
                await self.session.execute(stmt)
                await self.session.commit()
            except Exception:
                await self.session.rollback()
        return alert

    async def evaluate_alerts(self) -> list[DiagnosticAlertRecord]:
        """Inspect all subsystems and emit deduplicated internal diagnostic alerts."""
        for p in self.list_pipelines():
            if p.status == PipelineMonitorStatus.FAILED:
                await self._raise_alert(
                    condition=AlertConditionType.PIPELINE_FAILURE,
                    severity=AlertSeverity.HIGH,
                    component="orchestrator",
                    target_id=str(p.execution_id),
                    message=f"Pipeline execution {p.execution_id} failed for {p.provider_code}.",
                )
            if p.duration_ms > self.high_latency_threshold_ms:
                await self._raise_alert(
                    condition=AlertConditionType.EXCESSIVE_LATENCY,
                    severity=AlertSeverity.WARNING,
                    component="orchestrator",
                    target_id=str(p.execution_id),
                    message=f"Pipeline {p.execution_id} latency {p.duration_ms}ms exceeded threshold.",
                )

        ev = self.get_event_backbone_snapshot()
        active_inactive_keys = {
            f"{AlertConditionType.INACTIVE_CONSUMER.value}:event_backbone:{cname}"
            for cname in ev.inactive_consumers
        }
        for existing_key, existing_alert in self._alerts.items():
            if (
                existing_alert.condition_type == AlertConditionType.INACTIVE_CONSUMER
                and existing_alert.is_active
                and existing_key not in active_inactive_keys
            ):
                existing_alert.is_active = False

        for cname in ev.inactive_consumers:
            await self._raise_alert(
                condition=AlertConditionType.INACTIVE_CONSUMER,
                severity=AlertSeverity.WARNING,
                component="event_backbone",
                target_id=cname,
                message=f"Consumer '{cname}' is registered but inactive.",
            )
        if ev.pending_messages_total >= self.backlog_threshold:
            await self._raise_alert(
                condition=AlertConditionType.PENDING_BACKLOG,
                severity=AlertSeverity.HIGH,
                component="event_backbone",
                target_id="global_backlog",
                message=f"Pending event backlog ({ev.pending_messages_total}) exceeded threshold.",
            )
        if ev.dlq_size >= self.dlq_growth_threshold:
            await self._raise_alert(
                condition=AlertConditionType.DLQ_GROWTH,
                severity=AlertSeverity.HIGH,
                component="event_backbone",
                target_id="dlq",
                message=f"Dead-letter queue size ({ev.dlq_size}) exceeded threshold.",
            )

        sched = self.get_scheduler_snapshot()
        if sched.worker_unavailable_warning:
            await self._raise_alert(
                condition=AlertConditionType.SCHEDULER_WORKER_UNAVAILABLE,
                severity=AlertSeverity.HIGH,
                component="scheduler",
                target_id="workers",
                message="Scheduled jobs are registered but zero scheduler workers are running.",
            )
        for jid in sched.repeated_failure_jobs:
            await self._raise_alert(
                condition=AlertConditionType.REPEATED_JOB_FAILURE,
                severity=AlertSeverity.HIGH,
                component="scheduler",
                target_id=jid,
                message=f"Scheduled job '{jid}' experienced repeated failures.",
            )

        rep = self.get_replay_snapshot()
        if rep.failed_jobs > 0:
            await self._raise_alert(
                condition=AlertConditionType.REPLAY_FAILURE,
                severity=AlertSeverity.WARNING,
                component="replay",
                target_id="failed_jobs",
                message=f"{rep.failed_jobs} historical replay job(s) in FAILED state.",
            )

        for prov in self.list_providers():
            if prov.is_stale:
                await self._raise_alert(
                    condition=AlertConditionType.STALE_MARKET_DATA,
                    severity=AlertSeverity.WARNING,
                    component="provider",
                    target_id=prov.provider_code,
                    message=f"Provider {prov.provider_code} market data is stale.",
                )

        return list(self._alerts.values())

    def list_alerts(self, *, active_only: bool = True) -> list[DiagnosticAlertRecord]:
        items = list(self._alerts.values())
        if active_only:
            items = [a for a in items if a.is_active]
        return items

    def health_summary(
        self,
        *,
        database_healthy: bool = True,
        redis_healthy: bool = True,
    ) -> MonitoringHealthSummary:
        """Distinguish service health (API/DB/Redis) from processing health."""
        service_ok = database_healthy and redis_healthy
        warnings: list[str] = []

        sched = self.get_scheduler_snapshot()
        ev = self.get_event_backbone_snapshot()
        rep = self.get_replay_snapshot()
        if sched.worker_unavailable_warning:
            warnings.append("scheduler_jobs_registered_without_running_workers")
        if ev.inactive_consumers:
            warnings.append(f"inactive_consumers:{len(ev.inactive_consumers)}")
        if ev.dlq_size > 0:
            warnings.append(f"dlq_non_empty:{ev.dlq_size}")
        if rep.failed_jobs > 0:
            warnings.append(f"failed_replays:{rep.failed_jobs}")

        active_alerts = len(self.list_alerts(active_only=True))
        processing_status = "healthy" if (not warnings and active_alerts == 0) else "degraded"
        return MonitoringHealthSummary(
            service_status="healthy" if service_ok else "unhealthy",
            processing_status=processing_status,
            database_healthy=database_healthy,
            redis_healthy=redis_healthy,
            active_alerts=active_alerts,
            warnings=warnings,
        )

    def record_risk_evaluation(self, *, rejected: bool) -> None:
        self._risk_paper_stats.risk_evaluations += 1
        if rejected:
            self._risk_paper_stats.risk_rejections += 1

    def record_paper_order(
        self,
        *,
        filled: bool = False,
        failed: bool = False,
        stale_rejected: bool = False,
        duplicate_prevented: bool = False,
        latency_ms: float | None = None,
        ledger_integrity_ok: bool | None = None,
    ) -> None:
        if duplicate_prevented:
            self._risk_paper_stats.duplicate_order_preventions += 1
            return
        self._risk_paper_stats.paper_orders += 1
        if filled:
            self._risk_paper_stats.simulated_fills += 1
        if failed:
            self._risk_paper_stats.failed_executions += 1
        if stale_rejected:
            self._risk_paper_stats.stale_price_rejections += 1
        if ledger_integrity_ok is not None:
            self._risk_paper_stats.ledger_integrity_ok = (
                self._risk_paper_stats.ledger_integrity_ok and ledger_integrity_ok
            )
        if latency_ms is not None and latency_ms >= 0.0:
            self._execution_latencies_ms.append(float(latency_ms))
            if len(self._execution_latencies_ms) > 1000:
                self._execution_latencies_ms = self._execution_latencies_ms[-1000:]
            self._risk_paper_stats.avg_execution_latency_ms = round(
                sum(self._execution_latencies_ms) / len(self._execution_latencies_ms),
                3,
            )

    def get_risk_paper_snapshot(self) -> RiskAndPaperExecutionSnapshot:
        return self._risk_paper_stats.model_copy()

    def metrics_snapshot(self) -> MonitoringMetricsSnapshot:
        pipelines = self.list_pipelines()
        ev = self.get_event_backbone_snapshot()
        sched = self.get_scheduler_snapshot()
        rep = self.get_replay_snapshot()
        return MonitoringMetricsSnapshot(
            pipelines_total=len(pipelines),
            pipelines_failed=sum(1 for p in pipelines if p.status == PipelineMonitorStatus.FAILED),
            events_published=ev.messages_published,
            events_processed=ev.messages_processed,
            events_dlq=ev.dlq_size,
            scheduler_workers_running=sched.workers_running,
            replay_jobs_total=rep.total_jobs,
            active_alerts=len(self.list_alerts(active_only=True)),
            diagnostics_total=len(self._diagnostics),
            risk_evaluations=self._risk_paper_stats.risk_evaluations,
            risk_rejections=self._risk_paper_stats.risk_rejections,
            paper_orders=self._risk_paper_stats.paper_orders,
            simulated_fills=self._risk_paper_stats.simulated_fills,
        )
