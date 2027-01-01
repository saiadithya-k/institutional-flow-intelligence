import { sentence } from "@/lib/labels";
import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BarChart3 } from "lucide-react";
import { ObsidianBarChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { apiRequest } from "@/services/apiClient";

interface SignalRuleItem {
  rule_id: string;
  version: string;
  category: string;
  entity_type: string;
  description: string;
  enabled: boolean;
  metric_threshold: number;
  min_evidence_confidence: number;
  min_data_coverage: number;
  min_eligible_timeframes: number;
}

interface ProviderCapItem {
  provider_code: string;
  trade_level_supported: boolean;
  has_explicit_aggressor_field: boolean;
  notes: string;
}

export const MultiTimeframePage: React.FC = () => {
  const [tab, setTab] = useState("confirmation");

  const confirmQ = useQuery({
    queryKey: ["flow-confirmation-list"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total?: number }>("/market-flow/confirmation", { signal }),
  });

  const strengthQ = useQuery({
    queryKey: ["flow-strength-list"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total?: number }>("/market-flow/strength", { signal }),
  });

  const activeSignalsQ = useQuery({
    queryKey: ["flow-active-signals"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total?: number }>("/market-flow/signals/active", { signal }),
  });

  const rulesQ = useQuery({
    queryKey: ["flow-signal-rules"],
    queryFn: ({ signal }) => apiRequest<{ items: SignalRuleItem[] }>("/market-flow/signals/rules", { signal }),
  });

  const capsQ = useQuery({
    queryKey: ["flow-provider-caps"],
    queryFn: ({ signal }) => apiRequest<{ providers: ProviderCapItem[] }>("/market-flow/providers/capabilities", { signal }),
  });

  const rules = rulesQ.data?.items ?? [];
  const ruleThresholdBars = rules.slice(0, 7).map((r) => ({
    label: r.rule_id.replace("RULE_", "").replace("CO_", "").slice(0, 14),
    value: r.metric_threshold,
    highlight: r.min_eligible_timeframes >= 2,
  }));

  const ruleCols: ColumnDef<SignalRuleItem>[] = [
    { key: "id", header: "Rule ID", render: (r) => <span className="font-mono text-[#f19b65]">{r.rule_id}</span> },
    { key: "entity", header: "Entity", render: (r) => <Badge tone="neutral">{r.entity_type}</Badge> },
    { key: "cat", header: "Category", render: (r) => <span>{r.category}</span> },
    { key: "thresh", header: "Threshold", align: "right", render: (r) => <span>{r.metric_threshold}</span> },
    { key: "conf", header: "Min Conf%", align: "right", render: (r) => <span>{r.min_evidence_confidence}%</span> },
    { key: "tf", header: "Min TFs", align: "right", render: (r) => <span>{r.min_eligible_timeframes}</span> },
    {
      key: "enabled",
      header: "State",
      align: "right",
      render: (r) => <Badge tone={r.enabled ? "positive" : "neutral"}>{r.enabled ? "Enabled" : "Off"}</Badge>,
    },
  ];

  const capCols: ColumnDef<ProviderCapItem>[] = [
    { key: "code", header: "Provider", render: (r) => <span className="font-mono font-semibold text-[#f19b65]">{r.provider_code}</span> },
    {
      key: "trades",
      header: "Trade-Level Flow",
      render: (r) => <Badge tone={r.trade_level_supported ? "positive" : "warning"}>{r.trade_level_supported ? "Supported" : "Quote/LTP Only"}</Badge>,
    },
    {
      key: "agg",
      header: "Explicit Aggressor",
      render: (r) => <Badge tone={r.has_explicit_aggressor_field ? "positive" : "neutral"}>{r.has_explicit_aggressor_field ? "Explicit" : "Inferred / N/A"}</Badge>,
    },
    { key: "notes", header: "Operational Notes", render: (r) => <span className="text-[#9c948c] whitespace-normal">{r.notes}</span> },
  ];

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Multi-Timeframe & Signal Analysis"
        subtitle="Timeframe alignment horizons (1m–1d), rule thresholds, active signal feed & provider eligibility"
        action={<Badge tone="accent">{rules.length} Rules Configured</Badge>}
      />

      {(confirmQ.isError || strengthQ.isError || rulesQ.isError) && (
        <ErrorState message="Unable to load one or more multi-timeframe endpoints." />
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard
          label="Confirmations Persisted"
          value={confirmQ.data?.items.length ?? 0}
          subtext="Short / Medium / Long agreement"
          tone={confirmQ.data?.items.length ? "positive" : "warning"}
          loading={confirmQ.isLoading}
        />
        <MetricCard
          label="Strength Scores"
          value={strengthQ.data?.items.length ?? 0}
          subtext="Validated directional strength rows"
          tone={strengthQ.data?.items.length ? "cyan" : "warning"}
          loading={strengthQ.isLoading}
        />
        <MetricCard
          label="Active Signals"
          value={activeSignalsQ.data?.items.length ?? 0}
          subtext="Currently triggered alerts"
          tone={activeSignalsQ.data?.items.length ? "accent" : "default"}
          loading={activeSignalsQ.isLoading}
        />
        <MetricCard
          label="Signal Rules"
          value={rules.length}
          subtext={`${capsQ.data?.providers.length ?? 0} provider capability profiles`}
          icon={<BarChart3 className="w-4 h-4" />}
          loading={rulesQ.isLoading}
        />
      </div>

      <Tabs
        activeTab={tab}
        onChange={setTab}
        tabs={[
          { id: "confirmation", label: "Confirmation & Strength", count: confirmQ.data?.items.length ?? 0 },
          { id: "signals", label: "Active Signals", count: activeSignalsQ.data?.items.length ?? 0 },
          { id: "rules", label: "Rule Thresholds", count: rules.length },
          { id: "capabilities", label: "Flow Capabilities", count: capsQ.data?.providers.length ?? 0 },
        ]}
      />

      {tab === "confirmation" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7">
            <DataTable
              columns={[
                { key: "k", header: "Instrument", render: (r) => <span className="font-mono">{String(r.symbol ?? r.provider_instrument_key ?? r.instrument_key ?? "—")}</span> },
                { key: "b", header: "Bias", render: (r) => <span>{sentence(String(r.overall_direction ?? "")) || "—"}</span> },
                { key: "s", header: "Alignment", render: (r) => <span>{sentence(String(r.confirmation_category ?? "")) || "—"} ({String(r.buy_timeframe_count ?? 0)} buying, {String(r.sell_timeframe_count ?? 0)} selling)</span> },
              ]}
              rows={confirmQ.data?.items ?? []}
              rowKey={(r, ) => String(r.confirmation_id ?? r.score_id ?? r.instrument_key ?? Math.random())}
              loading={confirmQ.isLoading}
              emptyKind="zero"
              emptyTitle="No Multi-Timeframe Confirmations Computed Yet"
              emptyDescription="0 eligible trade-flow scores exist across 1m/5m/15m/1h/4h/1d horizons until live trade ingestion & scoring pipelines run."
            />
          </div>
          <div className="lg:col-span-5 terminal-panel p-5 space-y-3">
            <p className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
              Rule Metric Threshold Distribution
            </p>
            <ObsidianBarChart bars={ruleThresholdBars} emptyMessage="No signal rule definitions loaded." />
          </div>
        </div>
      )}

      {tab === "signals" && (
        <DataTable
          columns={[
            { key: "id", header: "Signal", render: (r) => <span className="font-mono">{String(r.signal_id ?? "—")}</span> },
            { key: "cat", header: "Category", render: (r) => <span>{String(r.category ?? "—")}</span> },
            { key: "st", header: "Status", render: (r) => <Badge tone="neutral">{String(r.status ?? "—")}</Badge> },
          ]}
          rows={activeSignalsQ.data?.items ?? []}
          rowKey={(r) => String(r.signal_id ?? Math.random())}
          loading={activeSignalsQ.isLoading}
          emptyKind="zero"
          emptyTitle="0 Active Multi-Timeframe Signals"
          emptyDescription="Signal evaluation is armed across all enabled rules but zero active triggers are currently raised."
        />
      )}

      {tab === "rules" && (
        <DataTable
          columns={ruleCols}
          rows={rules}
          rowKey={(r, idx) => `${r.rule_id}-${idx}`}
          loading={rulesQ.isLoading}
        />
      )}

      {tab === "capabilities" && (
        <DataTable
          columns={capCols}
          rows={capsQ.data?.providers ?? []}
          rowKey={(r, idx) => `${r.provider_code}-${idx}`}
          loading={capsQ.isLoading}
        />
      )}
    </div>
  );
};
