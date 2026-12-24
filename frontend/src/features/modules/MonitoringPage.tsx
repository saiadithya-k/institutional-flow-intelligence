import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Clock, Gauge } from "lucide-react";
import { ObsidianBarChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { formatLatencyMs, formatNumber, formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import {
  EventConsumerItem,
  EventHealthResponse,
  MonitoringConsumerItem,
  MonitoringHealthResponse,
  SchedulerSnapshot,
  StreamMetricItem,
} from "@/types/api";

export const MonitoringPage: React.FC = () => {
  const [tab, setTab] = useState("warnings");
  const [drawerConsumer, setDrawerConsumer] = useState<MonitoringConsumerItem | null>(null);

  const monHealthQ = useQuery({
    queryKey: ["monitoring-health"],
    queryFn: ({ signal }) => apiRequest<MonitoringHealthResponse>("/monitoring/health", { signal }),
    refetchInterval: 15_000,
  });

  const consumersQ = useQuery({
    queryKey: ["monitoring-consumers"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: MonitoringConsumerItem[]; total: number }>("/monitoring/consumers", { signal }),
    refetchInterval: 15_000,
  });

  const eventConsumersQ = useQuery({
    queryKey: ["system-event-consumers"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: EventConsumerItem[]; total: number }>("/system/events/consumers", { signal }),
  });

  const eventHealthQ = useQuery({
    queryKey: ["system-events-health"],
    queryFn: ({ signal }) => apiRequest<EventHealthResponse>("/system/events/health", { signal }),
  });

  const schedulerQ = useQuery({
    queryKey: ["monitoring-scheduler"],
    queryFn: ({ signal }) => apiRequest<SchedulerSnapshot>("/monitoring/scheduler", { signal }),
    refetchInterval: 15_000,
  });

  const streamsQ = useQuery({
    queryKey: ["system-event-streams"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: StreamMetricItem[]; total: number }>("/system/events/streams", { signal }),
  });

  const dlqQ = useQuery({
    queryKey: ["system-event-dlq"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total?: number }>("/system/events/dead-letters", { signal }),
  });

  const pipelinesQ = useQuery({
    queryKey: ["monitoring-pipelines"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total: number }>("/monitoring/pipelines", { signal }),
  });

  const replayQ = useQuery({
    queryKey: ["monitoring-replay"],
    queryFn: ({ signal }) => apiRequest<Record<string, unknown>>("/monitoring/replay", { signal }),
  });

  const streamBars = (streamsQ.data?.items ?? []).map((s) => ({
    label: s.stream_name.replace("ifi:stream:", ""),
    value: s.length,
    highlight: s.length > 0,
  }));

  const consumerCols: ColumnDef<MonitoringConsumerItem>[] = [
    { key: "name", header: "Consumer", render: (r) => <span className="font-mono font-semibold text-[#f19b65]">{r.consumer_name}</span> },
    { key: "stream", header: "Stream / Group", render: (r) => <span className="font-mono text-[#2dd4bf]">{r.stream_name} ({r.group_name})</span> },
    { key: "last", header: "Last Activity", render: (r) => <span>{formatTimestamp(r.last_activity_at)}</span> },
    { key: "inact", header: "Idle Seconds", align: "right", render: (r) => <span>{formatNumber(Math.round(r.inactivity_seconds))}s</span> },
    { key: "pend", header: "Pending", align: "right", render: (r) => <span>{r.pending_messages}</span> },
    {
      key: "warn",
      header: "Severity",
      align: "right",
      render: (r) => (
        <Badge tone={r.inactive_warning ? "warning" : "positive"}>
          {r.inactive_warning ? "INACTIVE WARNING" : "ACTIVE"}
        </Badge>
      ),
    },
  ];

  const streamCols: ColumnDef<StreamMetricItem>[] = [
    { key: "name", header: "Redis Stream", render: (r) => <span className="font-mono text-[#2dd4bf]">{r.stream_name}</span> },
    { key: "len", header: "Messages", align: "right", render: (r) => <span>{formatNumber(r.length)}</span> },
    { key: "pend", header: "Pending Unacked", align: "right", render: (r) => <Badge tone={r.pending_count > 0 ? "warning" : "positive"}>{r.pending_count}</Badge> },
  ];

  const warnings = monHealthQ.data?.warnings ?? [];
  const inactiveConsumers = (consumersQ.data?.items ?? []).filter((c) => c.inactive_warning);

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Pipeline Monitoring & Actionable Diagnostics"
        subtitle="Scheduler timeline, worker heartbeats, Redis Streams backlog, consumer lag & degraded-state diagnostics"
        action={
          <Badge tone={monHealthQ.data?.processing_status === "degraded" ? "warning" : "positive"}>
            Processing: {(monHealthQ.data?.processing_status ?? "checking").toUpperCase()}
          </Badge>
        }
      />

      {monHealthQ.isError && <ErrorState message="Unable to reach /monitoring/health." />}

      {/* Actionable Warning Banner */}
      {warnings.length > 0 && (
        <div className="rounded-xl border border-[#fbbf24]/35 bg-[#fbbf24]/10 p-4 space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[#fde68a]">
            <span className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="w-4 h-4 text-[#fbbf24]" />
              <span>Degraded Processing Warning: {warnings.join(", ")}</span>
            </span>
            <span className="font-mono text-[11px] text-[#fcd34d]">
              Checked: {formatTimestamp(monHealthQ.data?.checked_at)} · Severity: WARNING
            </span>
          </div>
          {inactiveConsumers.map((c) => (
            <div
              key={c.consumer_name}
              className="rounded-lg bg-[#0d0c0a]/80 border border-[#fbbf24]/20 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[#e6dfd7]"
            >
              <span>
                Consumer{" "}<code className="font-mono text-[#f19b65]">{c.consumer_name}</code> on{" "}
                <code className="font-mono text-[#2dd4bf]">{c.stream_name}</code> has been idle for{" "}
                <strong>{formatNumber(Math.round(c.inactivity_seconds))}s</strong> because 0 market.raw messages were ingested into this stream.
              </span>
              <button
                type="button"
                onClick={() => setDrawerConsumer(c)}
                className="text-[11px] font-semibold text-[#fbbf24] hover:underline"
              >
                Inspect Consumer →
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard
          label="Scheduled Jobs"
          value={`${schedulerQ.data?.enabled_jobs ?? 0}/${schedulerQ.data?.registered_jobs ?? 0}`}
          subtext={`Avg run ${formatLatencyMs(schedulerQ.data?.avg_execution_duration_ms)}`}
          tone="accent"
          icon={<Gauge className="w-4 h-4" />}
          loading={schedulerQ.isLoading}
        />
        <MetricCard
          label="Published / Processed"
          value={`${formatNumber(eventHealthQ.data?.metrics.messages_published ?? 0)} / ${formatNumber(eventHealthQ.data?.metrics.messages_processed ?? 0)}`}
          subtext={`Event Backbone v${eventHealthQ.data?.processing_version ?? "2.4.2"}`}
          tone="cyan"
          loading={eventHealthQ.isLoading}
        />
        <MetricCard
          label="Redis Streams"
          value={streamsQ.data?.total ?? 0}
          subtext={`${streamsQ.data?.items.reduce((a, s) => a + s.length, 0) ?? 0} queued messages`}
          loading={streamsQ.isLoading}
        />
        <MetricCard
          label="Dead-Letter Queue"
          value={dlqQ.data?.items.length ?? 0}
          subtext={`Retries scheduled: ${eventHealthQ.data?.metrics.retry_scheduled_count ?? 0}`}
          tone={(dlqQ.data?.items.length ?? 0) > 0 ? "negative" : "positive"}
          loading={dlqQ.isLoading}
        />
      </div>

      <Tabs
        activeTab={tab}
        onChange={setTab}
        tabs={[
          { id: "warnings", label: "Consumers & Warnings", count: consumersQ.data?.total ?? 0 },
          { id: "scheduler", label: "Scheduler Timeline" },
          { id: "streams", label: "Streams & DLQ", count: streamsQ.data?.total ?? 0 },
          { id: "pipelines", label: "Pipelines & Replay", count: pipelinesQ.data?.total ?? 0 },
        ]}
      />

      {tab === "warnings" && (
        <div className="space-y-4">
          <DataTable
            columns={consumerCols}
            rows={consumersQ.data?.items ?? []}
            rowKey={(r) => r.consumer_name}
            loading={consumersQ.isLoading}
            onRowClick={setDrawerConsumer}
          />
          <DataTable
            columns={[
              { key: "c", header: "Stream Consumer", render: (r) => <span className="font-mono text-[#f19b65]">{r.consumer_name}</span> },
              { key: "s", header: "Stream", render: (r) => <span className="font-mono text-[#2dd4bf]">{r.stream_name}</span> },
              { key: "proc", header: "Processed", align: "right", render: (r) => <span>{r.processed_count}</span> },
              { key: "ack", header: "Acked", align: "right", render: (r) => <span>{r.acknowledged_count}</span> },
              { key: "lag", header: "Consumer Lag", align: "right", render: (r) => <span>{r.lag}</span> },
              { key: "act", header: "Last Heartbeat", align: "right", render: (r) => <span>{formatTimestamp(r.last_active_at)}</span> },
            ]}
            rows={eventConsumersQ.data?.items ?? []}
            rowKey={(r) => `${r.stream_name}-${r.consumer_name}`}
            loading={eventConsumersQ.isLoading}
          />
        </div>
      )}

      {tab === "scheduler" && (
        <div className="terminal-panel p-5 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4 text-xs">
            <div className="terminal-surface-elevated p-3.5">
              <p className="text-[#8c857e] flex items-center gap-1.5"><Clock className="w-3.5 h-3.5" /> Last Cycle</p>
              <p className="font-mono text-[#f5f2ef] mt-1">{formatTimestamp(schedulerQ.data?.last_execution_at)}</p>
            </div>
            <div className="terminal-surface-elevated p-3.5">
              <p className="text-[#8c857e]">Next Scheduled Tick</p>
              <p className="font-mono text-[#2dd4bf] mt-1">{formatTimestamp(schedulerQ.data?.next_scheduled_execution_at)}</p>
            </div>
            <div className="terminal-surface-elevated p-3.5">
              <p className="text-[#8c857e]">Missed / Failed Cycles</p>
              <p className="font-mono text-[#3ee08f] mt-1">{schedulerQ.data?.missed_schedules ?? 0} / {schedulerQ.data?.failed_schedules ?? 0}</p>
            </div>
            <div className="terminal-surface-elevated p-3.5">
              <p className="text-[#8c857e]">Registered Workers</p>
              <p className="font-mono text-[#f5f2ef] mt-1">{schedulerQ.data?.workers_running ?? 0} running / {schedulerQ.data?.workers_registered ?? 0}</p>
            </div>
          </div>
        </div>
      )}

      {tab === "streams" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 space-y-4">
            <DataTable columns={streamCols} rows={streamsQ.data?.items ?? []} rowKey={(r) => r.stream_name} loading={streamsQ.isLoading} />
            <DataTable
              columns={[
                { key: "id", header: "DLQ ID", render: (r) => <span className="font-mono">{String(r.dlq_id ?? r.event_id ?? "—")}</span> },
                { key: "err", header: "Error", render: (r) => <span>{String(r.error_message ?? "—")}</span> },
              ]}
              rows={dlqQ.data?.items ?? []}
              rowKey={(r) => String(r.dlq_id ?? Math.random())}
              loading={dlqQ.isLoading}
              emptyKind="zero"
              emptyTitle="Dead-Letter Queue Empty (0)"
              emptyDescription="No permanent event delivery failures are queued for DLQ replay."
            />
          </div>
          <div className="lg:col-span-5 terminal-panel p-5 space-y-3">
            <p className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
              Stream Backlog Depth
            </p>
            <ObsidianBarChart bars={streamBars} emptyMessage="No stream queue telemetry available." />
          </div>
        </div>
      )}

      {tab === "pipelines" && (
        <div className="space-y-4">
          <DataTable
            columns={[
              { key: "id", header: "Execution ID", render: (r) => <span className="font-mono">{String(r.execution_id ?? "—")}</span> },
              { key: "st", header: "Status", render: (r) => <span>{String(r.status ?? "—")}</span> },
            ]}
            rows={pipelinesQ.data?.items ?? []}
            rowKey={(r) => String(r.execution_id ?? Math.random())}
            loading={pipelinesQ.isLoading}
            emptyKind="zero"
            emptyTitle="0 Triggered Market-Data Pipeline Runs"
            emptyDescription="Event-driven M2.4 pipeline runs remain at 0 until market.raw feed events enter the orchestrator."
          />
          <div className="terminal-panel p-4 text-xs">
            <p className="text-[#8c857e] font-semibold uppercase tracking-wider mb-2">Historical Replay Status</p>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 font-mono">
              <div>Total Jobs: <span className="text-white">{String(replayQ.data?.total_jobs ?? 0)}</span></div>
              <div>Running: <span className="text-[#2dd4bf]">{String(replayQ.data?.running_jobs ?? 0)}</span></div>
              <div>Completed: <span className="text-[#3ee08f]">{String(replayQ.data?.completed_jobs ?? 0)}</span></div>
              <div>Failed: <span className="text-[#f26b6b]">{String(replayQ.data?.failed_jobs ?? 0)}</span></div>
            </div>
          </div>
        </div>
      )}

      <DrawerPanel
        open={Boolean(drawerConsumer)}
        title={drawerConsumer?.consumer_name ?? ""}
        subtitle={`${drawerConsumer?.stream_name ?? ""} (${drawerConsumer?.group_name ?? ""})`}
        onClose={() => setDrawerConsumer(null)}
      >
        {drawerConsumer && (
          <div className="space-y-3 text-xs">
            <div className="terminal-surface-elevated p-4 space-y-2">
              <div className="flex justify-between"><span className="text-[#8c857e]">Active</span><Badge tone={drawerConsumer.is_active ? "positive" : "warning"}>{drawerConsumer.is_active ? "YES" : "NO"}</Badge></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Inactive Warning</span><Badge tone={drawerConsumer.inactive_warning ? "warning" : "positive"}>{drawerConsumer.inactive_warning ? "TRIGGERED" : "NONE"}</Badge></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Inactivity Seconds</span><span className="font-mono">{drawerConsumer.inactivity_seconds}s</span></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Last Activity</span><span className="font-mono">{formatTimestamp(drawerConsumer.last_activity_at)}</span></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Pending Messages</span><span>{drawerConsumer.pending_messages}</span></div>
            </div>
          </div>
        )}
      </DrawerPanel>
    </div>
  );
};
