import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Compass } from "lucide-react";
import { ObsidianBarChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import { BacktestRunItem, RegimeObservationItem } from "@/types/api";

export const MarketRegimesPage: React.FC = () => {
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [selectedObs, setSelectedObs] = useState<RegimeObservationItem | null>(null);

  const runsQ = useQuery({
    queryKey: ["backtesting-runs-all"],
    queryFn: ({ signal }) => apiRequest<{ items: BacktestRunItem[] }>("/backtesting/runs", { signal }),
  });

  const runs = runsQ.data?.items ?? [];
  const activeRunId = selectedRunId || runs[0]?.run_id || "";

  const regimesQ = useQuery({
    queryKey: ["bt-regimes", activeRunId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: RegimeObservationItem[] }>(`/backtesting/runs/${activeRunId}/regimes`, { signal }),
    enabled: Boolean(activeRunId),
  });

  const observations = regimesQ.data?.items ?? [];

  const distributionBars = useMemo(() => {
    const counts = new Map<string, number>();
    for (const o of observations) {
      counts.set(o.regime, (counts.get(o.regime) ?? 0) + 1);
    }
    const entries = Array.from(counts.entries());
    const maxV = Math.max(...entries.map((e) => e[1]), 0);
    return entries.map(([regime, count]) => ({
      label: regime.replace(/_/g, " ").slice(0, 12),
      value: count,
      highlight: maxV > 0 && count === maxV,
    }));
  }, [observations]);

  const insufficientCount = observations.filter((o) => o.regime === "INSUFFICIENT_DATA").length;

  const cols: ColumnDef<RegimeObservationItem>[] = [
    { key: "sym", header: "Symbol", render: (r) => <span className="font-mono text-[#f19b65]">{r.symbol}</span> },
    {
      key: "reg",
      header: "Classification",
      render: (r) => (
        <Badge tone={r.regime === "INSUFFICIENT_DATA" ? "warning" : "cyan"}>{r.regime}</Badge>
      ),
    },
    { key: "ver", header: "Version", render: (r) => <span className="font-mono">{r.config_version}</span> },
    { key: "ts", header: "Bar Timestamp", render: (r) => <span className="text-[#9c948c]">{formatTimestamp(r.timestamp)}</span> },
    { key: "exp", header: "Explanation", render: (r) => <span className="text-[#d6cfc7] whitespace-normal">{r.explanation}</span> },
  ];

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Market Regime Intelligence"
        subtitle="Deterministic regime distribution, bar-by-bar classification log & minimum-history guardrails"
        action={
          runs.length > 0 ? (
            <select
              value={activeRunId}
              onChange={(e) => setSelectedRunId(e.target.value)}
              aria-label="Select run for regime inspection"
              className="h-8 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
            >
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.idempotency_key} ({r.market})
                </option>
              ))}
            </select>
          ) : undefined
        }
      />

      {regimesQ.isError && <ErrorState message="Unable to load regime observations." />}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Evaluated Bars" value={observations.length} numericValue={observations.length} icon={<Compass className="w-4 h-4" />} />
        <MetricCard label="Distinct Regimes" value={distributionBars.length} tone="cyan" />
        <MetricCard label="Insufficient Data Bars" value={insufficientCount} tone={insufficientCount > 0 ? "warning" : "positive"} />
        <MetricCard label="Engine Version" value={observations[0]?.config_version ?? "3.7.0"} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-4 terminal-panel p-5 space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
            Regime Bar Frequency
          </p>
          <ObsidianBarChart bars={distributionBars} emptyMessage="No regime classifications recorded." />
        </div>
        <div className="lg:col-span-8">
          <DataTable
            columns={cols}
            rows={observations}
            rowKey={(r) => `${r.symbol}-${r.timestamp}`}
            loading={regimesQ.isLoading}
            onRowClick={setSelectedObs}
            emptyKind="zero"
            emptyTitle="0 Regime Observations"
            emptyDescription="Run a backtest over at least 15 bars to inspect market regime classifications."
          />
        </div>
      </div>

      <DrawerPanel
        open={Boolean(selectedObs)}
        title={`${selectedObs?.symbol ?? ""} · ${selectedObs?.regime ?? ""}`}
        subtitle={formatTimestamp(selectedObs?.timestamp)}
        onClose={() => setSelectedObs(null)}
      >
        {selectedObs && (
          <pre className="text-xs font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.06] overflow-x-auto">
            {JSON.stringify(selectedObs, null, 2)}
          </pre>
        )}
      </DrawerPanel>
    </div>
  );
};
