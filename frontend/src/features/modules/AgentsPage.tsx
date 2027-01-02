import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, GitBranch } from "lucide-react";
import { ObsidianBarChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { formatLatencyMs, formatNumber, formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import { AgentTelemetryItem, BacktestCoverageResponse } from "@/types/api";

interface TopologyNodeMeta {
  agentId: string;
  className: string;
  schedulerJob: string | null;
  emitsTo: string;
  roleSummary: string;
}

/**
 * Exact runtime wiring verified in backend/app/agents/bootstrap.py and operational.py.
 */
const AGENT_TOPOLOGY_META: Record<string, TopologyNodeMeta> = {
  "ifi-market-data-agent": {
    agentId: "ifi-market-data-agent",
    className: "MarketDataAgent",
    schedulerJob: "ifi_cross_timeframe_aggregation",
    emitsTo: "ifi:stream:agent.events",
    roleSummary: "Reads provider_registry capabilities & monitors ingestion readiness.",
  },
  "ifi-data-quality-agent": {
    agentId: "ifi-data-quality-agent",
    className: "DataQualityAgent",
    schedulerJob: "ifi_market_data_quality_check",
    emitsTo: "ifi:stream:agent.events",
    roleSummary: "Validates staleness thresholds & emits quality warnings.",
  },
  "ifi-provider-health-agent": {
    agentId: "ifi-provider-health-agent",
    className: "ProviderHealthAgent",
    schedulerJob: "ifi_provider_health_check",
    emitsTo: "ifi:stream:agent.events",
    roleSummary: "Evaluates registered provider availability within entitlement boundaries.",
  },
  "ifi-institutional-flow-agent": {
    agentId: "ifi-institutional-flow-agent",
    className: "InstitutionalFlowAgent",
    schedulerJob: "ifi_institutional_flow_analysis",
    emitsTo: "ifi:stream:market_flow.events",
    roleSummary: "Coordinates M2.3 scoring, confirmation, aggregation & leaderboard services.",
  },
  "ifi-recovery-diagnostics-agent": {
    agentId: "ifi-recovery-diagnostics-agent",
    className: "RecoveryDiagnosticsAgent",
    schedulerJob: null,
    emitsTo: "On-demand / Monitoring",
    roleSummary: "Evaluates PipelineMonitoringService alerts on explicit invocation (not in 30s scheduler loop).",
  },
  "ifi-supervisor-agent": {
    agentId: "ifi-supervisor-agent",
    className: "SupervisorAgent",
    schedulerJob: "ifi_agent_health_and_diagnostics",
    emitsTo: "ifi:stream:agent.events",
    roleSummary: "Aggregates AgentRegistry readiness across all 6 operational agents.",
  },
};

const SHORT_LABEL: Record<string, string> = {
  market_data: "Market",
  data_quality: "Quality",
  provider_health: "Health",
  institutional_flow: "Flow",
  recovery_diagnostics: "Recovery",
  supervisor: "Superv",
};

/** Simple values as they are, lists and groups as a count. */
function resultRows(output?: Record<string, unknown>): Array<[string, string]> {
  return Object.entries(output ?? {}).map(([key, value]) => {
    const words = key.replace(/_/g, " ");
    const text =
      value === null || value === undefined
        ? "None"
        : Array.isArray(value)
          ? String(value.length)
          : typeof value === "object"
            ? `${Object.keys(value).length} entries`
            : typeof value === "boolean"
              ? value ? "Yes" : "No"
              : String(value);
    return [words.charAt(0).toUpperCase() + words.slice(1), text];
  });
}

export const AgentsPage: React.FC = () => {
  const [healthFilter, setHealthFilter] = useState<string>("ALL");
  const [sortKey, setSortKey] = useState<string>("execution_count");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [selectedAgent, setSelectedAgent] = useState<AgentTelemetryItem | null>(null);

  const agentsQ = useQuery({
    queryKey: ["monitoring-agents"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: AgentTelemetryItem[]; total: number }>("/monitoring/agents", { signal }),
    refetchInterval: 15_000,
  });

  const coverageQ = useQuery({
    queryKey: ["backtesting-coverage"],
    queryFn: ({ signal }) => apiRequest<BacktestCoverageResponse>("/backtesting/instruments/coverage", { signal }),
  });

  const items = agentsQ.data?.items ?? [];
  const totalExecs = items.reduce((acc, a) => acc + a.execution_count, 0);
  const totalFailures = items.reduce((acc, a) => acc + a.failure_count, 0);
  const runningCount = items.filter((a) => a.state === "running").length;
  const processingEventsCount = items.filter((a) => a.execution_count > 0).length;
  const verifiedMarketData = Boolean(coverageQ.data?.genuine_historical_data_available);

  const filtered = useMemo(() => {
    const base = healthFilter === "ALL" ? items : items.filter((i) => i.health_status === healthFilter);
    return [...base].sort((a, b) => {
      const av = sortKey === "last_duration_ms" ? a.last_duration_ms : sortKey === "role" ? a.role : a.execution_count;
      const bv = sortKey === "last_duration_ms" ? b.last_duration_ms : sortKey === "role" ? b.role : b.execution_count;
      if (typeof av === "string" && typeof bv === "string") {
        return sortDir === "asc" ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return sortDir === "asc" ? Number(av) - Number(bv) : Number(bv) - Number(av);
    });
  }, [items, healthFilter, sortKey, sortDir]);

  const bars = useMemo(() => {
    const maxD = Math.max(...items.map((a) => a.last_duration_ms), 0);
    return items.map((a) => ({
      label: SHORT_LABEL[a.role] ?? a.role.split("_")[0],
      value: Number(a.last_duration_ms.toFixed(2)),
      highlight: maxD > 0 && a.last_duration_ms === maxD,
    }));
  }, [items]);

  const agentById = useMemo(() => {
    const map = new Map<string, AgentTelemetryItem>();
    for (const a of items) map.set(a.agent_id, a);
    return map;
  }, [items]);

  const cols: ColumnDef<AgentTelemetryItem>[] = [
    {
      key: "role",
      header: "Agent Class",
      sortable: true,
      render: (r) => (
        <span className="font-mono font-semibold text-[#f19b65]">
          {AGENT_TOPOLOGY_META[r.agent_id]?.className ?? r.role}
        </span>
      ),
    },
    {
      key: "state",
      header: "Running",
      render: (r) => <Badge tone={r.state === "running" ? "positive" : "warning"}>{r.state}</Badge>,
    },
    {
      key: "health",
      header: "Healthy",
      render: (r) => <Badge tone={r.health_status === "healthy" ? "positive" : "negative"}>{r.health_status}</Badge>,
    },
    {
      key: "processing",
      header: "Processing Events",
      render: (r) => (
        <Badge tone={r.execution_count > 0 ? "cyan" : "neutral"}>
          {r.execution_count > 0 ? "Scheduled" : "Idle / On-Demand"}
        </Badge>
      ),
    },
    {
      key: "execution_count",
      header: "Executions",
      align: "right",
      sortable: true,
      render: (r) => <span>{formatNumber(r.execution_count)}</span>,
    },
    {
      key: "last_duration_ms",
      header: "Latency",
      align: "right",
      sortable: true,
      render: (r) => <span>{formatLatencyMs(r.last_duration_ms)}</span>,
    },
  ];

  const handleSort = (key: string) => {
    if (sortKey === key) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setSortKey(key);
      setSortDir("desc");
    }
  };

  const renderNode = (id: string) => {
    const ag = agentById.get(id);
    const meta = AGENT_TOPOLOGY_META[id];
    const isSel = selectedAgent?.agent_id === id;
    const isActive = (ag?.execution_count ?? 0) > 0;
    return (
      <button
        key={id}
        type="button"
        onClick={() => ag && setSelectedAgent(ag)}
        className={`w-full text-left p-3 rounded-xl border transition-all ${
          isSel
            ? "bg-[#e07b42]/15 border-[#e07b42]/60"
            : "bg-[#110f0d] border-white/[0.08] hover:border-white/[0.2]"
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-mono font-semibold text-[#f19b65]">{meta.className}</span>
          <span className={`h-2 w-2 rounded-full ${ag?.state === "running" ? "bg-[#3ee08f]" : "bg-[#857e76]"}`} />
        </div>
        <p className="text-[10px] font-mono text-[#8c857e] mt-1 truncate">
          {meta.schedulerJob ? `Job: ${meta.schedulerJob}` : "On-demand diagnostics"}
        </p>
        <div className="mt-2 flex items-center justify-between text-[10px] tabular-nums">
          <span className={isActive ? "text-[#2dd4bf]" : "text-[#7d766f]"}>
            {ag?.execution_count ?? 0} runs · {formatLatencyMs(ag?.last_duration_ms)}
          </span>
          <span className="text-[#9c948c]">{meta.emitsTo}</span>
        </div>
      </button>
    );
  };

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Agents"
        subtitle="What each background agent does, whether it is healthy, and what it last found"
        action={<Badge tone="accent">{runningCount}/{items.length} Running</Badge>}
      />

      {agentsQ.isError && <ErrorState message="Failed to query /api/v1/monitoring/agents." />}

      {/* 4 Explicit Status Categories */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="1 · Running State" value={`${runningCount}/${items.length}`} numericValue={runningCount} subtext="Lifecycle = RUNNING" tone="positive" icon={<Bot className="w-4 h-4" />} loading={agentsQ.isLoading} />
        <MetricCard label="2 · Health Checks" value={`${items.filter((a) => a.health_status === "healthy").length}/${items.length}`} subtext={`Failures: ${totalFailures}`} tone="positive" loading={agentsQ.isLoading} />
        <MetricCard label="3 · Processing Events" value={`${processingEventsCount}/${items.length}`} numericValue={totalExecs} subtext={`${formatNumber(totalExecs)} total scheduler runs`} tone="cyan" loading={agentsQ.isLoading} />
        <MetricCard label="4 · Verified Market Data" value={verifiedMarketData ? "YES" : "NO (0 BARS)"} subtext={verifiedMarketData ? "Live market history ingested" : "Scheduler cycles metadata only"} tone={verifiedMarketData ? "positive" : "warning"} loading={coverageQ.isLoading} />
      </div>

      {/* Verified Interactive Topology Diagram */}
      <section className="terminal-panel p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#f5f2ef]">
            <GitBranch className="w-4 h-4 text-[#e07b42]" />
            <span>Runtime Orchestration & Event Streams Topology (Click any agent to inspect)</span>
          </div>
          <span className="text-[11px] font-mono text-[#8c857e]">
            Lock: ifi:lock:scheduler_cycle (30s tick)
          </span>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-stretch">
          {/* Column 1: Schedulers & Workers */}
          <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-4 space-y-3 flex flex-col justify-between">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#2dd4bf] mb-2">
                Triggers & Coordinators
              </p>
              <div className="space-y-2 text-xs">
                <div className="p-3 rounded-lg bg-[#141210] border border-white/[0.08]">
                  <p className="font-mono font-semibold text-white">WindowSchedulerService</p>
                  <p className="text-[11px] text-[#8c857e] mt-0.5">Executes 5 scheduled agent jobs under distributed Redis lock.</p>
                </div>
                <div className="p-3 rounded-lg bg-[#141210] border border-[#fbbf24]/25">
                  <p className="font-mono font-semibold text-[#fde68a]">SupervisedStreamWorker</p>
                  <p className="text-[11px] text-[#9c948c] mt-0.5">
                    Consumer{" "}<code className="font-mono text-[#e6dfd7]">ifi-market-raw-worker</code> listens on <code className="font-mono">ifi:stream:market.raw</code>.
                  </p>
                </div>
              </div>
            </div>
            {renderNode("ifi-supervisor-agent")}
          </div>

          {/* Column 2: Scheduled Pipeline Agents */}
          <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-4 space-y-2.5">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#f19b65] mb-1">
              Scheduled Operational Agents (30s Tick)
            </p>
            {renderNode("ifi-market-data-agent")}
            {renderNode("ifi-data-quality-agent")}
            {renderNode("ifi-provider-health-agent")}
            {renderNode("ifi-institutional-flow-agent")}
          </div>

          {/* Column 3: Event Streams & Diagnostics */}
          <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-4 space-y-3 flex flex-col justify-between">
            <div className="space-y-2">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#3ee08f] mb-1">
                Redis Event Streams & Monitoring
              </p>
              <div className="p-3 rounded-lg bg-[#141210] border border-white/[0.08] text-xs space-y-1">
                <p className="font-mono text-[#2dd4bf]">ifi:stream:agent.events</p>
                <p className="text-[11px] text-[#8c857e]">Lifecycle start / complete / fail + staleness warnings.</p>
              </div>
              <div className="p-3 rounded-lg bg-[#141210] border border-white/[0.08] text-xs space-y-1">
                <p className="font-mono text-[#f19b65]">ifi:stream:market_flow.events</p>
                <p className="text-[11px] text-[#8c857e]">Institutional flow updates emitted by InstitutionalFlowAgent.</p>
              </div>
            </div>
            {renderNode("ifi-recovery-diagnostics-agent")}
          </div>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-8 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex gap-1.5">
              {["ALL", "healthy", "degraded", "unhealthy"].map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setHealthFilter(st)}
                  className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
                    healthFilter === st ? "bg-[#e07b42] text-white" : "bg-white/[0.04] text-[#9c948c] hover:text-white"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
            <span className="text-[11px] text-[#857e76]">Click row for execution history</span>
          </div>

          <DataTable
            columns={cols}
            rows={filtered}
            rowKey={(r) => r.agent_id}
            loading={agentsQ.isLoading}
            sortKey={sortKey}
            sortDir={sortDir}
            onSort={handleSort}
            onRowClick={setSelectedAgent}
            selectedKey={selectedAgent?.agent_id}
          />
        </div>

        <div className="lg:col-span-4 terminal-panel p-5 space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
            Last Execution Duration (ms)
          </p>
          <ObsidianBarChart bars={bars} emptyMessage="No agent latency observations." />
        </div>
      </div>

      <DrawerPanel
        open={Boolean(selectedAgent)}
        title={selectedAgent ? AGENT_TOPOLOGY_META[selectedAgent.agent_id]?.className ?? selectedAgent.agent_id : ""}
        subtitle={selectedAgent ? `${selectedAgent.agent_id} · Role: ${selectedAgent.role}` : ""}
        onClose={() => setSelectedAgent(null)}
      >
        {selectedAgent && (
          <div className="space-y-4 text-xs">
            <div className="terminal-surface-elevated p-4 space-y-2">
              <p className="text-[#b5ada5] leading-relaxed">
                {AGENT_TOPOLOGY_META[selectedAgent.agent_id]?.roleSummary ?? "Operational IFI Agent"}
              </p>
              <div className="pt-2 border-t border-white/[0.06] space-y-1.5">
                <div className="flex justify-between"><span className="text-[#8c857e]">Scheduler Job</span><span className="font-mono text-[#f19b65]">{AGENT_TOPOLOGY_META[selectedAgent.agent_id]?.schedulerJob ?? "On-demand only"}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Target Stream</span><span className="font-mono text-[#2dd4bf]">{AGENT_TOPOLOGY_META[selectedAgent.agent_id]?.emitsTo ?? "—"}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Lifecycle / Health</span><span>{selectedAgent.state} / {selectedAgent.health_status}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Executions / Retries / Failures</span><span className="tabular-nums">{selectedAgent.execution_count} / {selectedAgent.retry_count} / {selectedAgent.failure_count}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Last Success</span><span className="tabular-nums">{formatTimestamp(selectedAgent.last_successful_execution_at)}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Last Execution ID</span><span className="font-mono text-[11px]">{selectedAgent.last_execution_id ?? "—"}</span></div>
                <div className="flex justify-between"><span className="text-[#8c857e]">Last Error</span><span className="text-[#f26b6b]">{selectedAgent.last_error ?? "None"}</span></div>
              </div>
            </div>
            <section className="terminal-surface-elevated p-4 space-y-2" aria-label="Last result">
              <h4 className="font-semibold text-[#f5f2ef]">Last result</h4>
              {resultRows(selectedAgent.last_output).length === 0 ? (
                <p className="text-[#9c948c]">This agent has not reported a result yet.</p>
              ) : (
                resultRows(selectedAgent.last_output).map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-4">
                    <span className="text-[#8c857e]">{label}</span>
                    <span className="tabular-nums text-right break-words min-w-0">{value}</span>
                  </div>
                ))
              )}
              {(selectedAgent.last_warnings ?? []).map((w) => (
                <p key={w} className="pt-2 border-t border-white/[0.06] text-[#fbbf24]">{w}</p>
              ))}
            </section>
          </div>
        )}
      </DrawerPanel>
    </div>
  );
};
