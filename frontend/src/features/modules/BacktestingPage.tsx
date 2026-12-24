import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, FlaskConical } from "lucide-react";
import { AreaPoint, ObsidianAreaChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { formatNumber, formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import {
  BacktestCoverageResponse,
  BacktestRunItem,
  BacktestSignalSummaryResponse,
  RegimeObservationItem,
} from "@/types/api";

export const BacktestingPage: React.FC = () => {
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [compareRunId, setCompareRunId] = useState<string>("");
  const [chartMode, setChartMode] = useState<"equity" | "drawdown">("equity");
  const [tab, setTab] = useState<string>("curves");

  const coverageQ = useQuery({
    queryKey: ["backtesting-coverage"],
    queryFn: ({ signal }) => apiRequest<BacktestCoverageResponse>("/backtesting/instruments/coverage", { signal }),
  });

  const configsQ = useQuery({
    queryKey: ["backtesting-configs"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>>; total: number }>("/backtesting/configurations", { signal }),
  });

  const runsQ = useQuery({
    queryKey: ["backtesting-runs-all"],
    queryFn: ({ signal }) => apiRequest<{ items: BacktestRunItem[]; total: number }>("/backtesting/runs", { signal }),
  });

  const runs = runsQ.data?.items ?? [];
  const activeRun = runs.find((r) => r.run_id === selectedRunId) ?? runs[0];
  const activeRunId = activeRun?.run_id ?? "";
  const compareRun = runs.find((r) => r.run_id === compareRunId) ?? runs[1];

  const equityQ = useQuery({
    queryKey: ["bt-equity", activeRunId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<{ timestamp: string; equity: string; drawdown_pct: number }> }>(
        `/backtesting/runs/${activeRunId}/equity-curve`,
        { signal }
      ),
    enabled: Boolean(activeRunId),
  });

  const drawdownQ = useQuery({
    queryKey: ["bt-drawdown", activeRunId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<{ timestamp: string; drawdown_pct: number; regime: string }> }>(
        `/backtesting/runs/${activeRunId}/drawdown`,
        { signal }
      ),
    enabled: Boolean(activeRunId),
  });

  const perfQ = useQuery({
    queryKey: ["bt-perf", activeRunId],
    queryFn: ({ signal }) => apiRequest<{ performance: Record<string, number | string | null> }>(`/backtesting/runs/${activeRunId}/performance`, { signal }),
    enabled: Boolean(activeRunId),
  });

  const tradesQ = useQuery({
    queryKey: ["bt-trades", activeRunId],
    queryFn: ({ signal }) => apiRequest<{ items: Array<Record<string, unknown>>; total: number }>(`/backtesting/runs/${activeRunId}/trades`, { signal }),
    enabled: Boolean(activeRunId),
  });

  const signalsQ = useQuery({
    queryKey: ["bt-signals", activeRunId],
    queryFn: ({ signal }) => apiRequest<BacktestSignalSummaryResponse>(`/backtesting/runs/${activeRunId}/signals`, { signal }),
    enabled: Boolean(activeRunId),
  });

  const regimesQ = useQuery({
    queryKey: ["bt-regimes", activeRunId],
    queryFn: ({ signal }) => apiRequest<{ items: RegimeObservationItem[] }>(`/backtesting/runs/${activeRunId}/regimes`, { signal }),
    enabled: Boolean(activeRunId),
  });

  const chartPoints: AreaPoint[] = useMemo(() => {
    if (chartMode === "equity") {
      return (equityQ.data?.items ?? []).map((p) => ({
        label: new Date(p.timestamp).toLocaleDateString("en-US", { month: "short", day: "2-digit" }),
        sublabel: formatTimestamp(p.timestamp),
        value: Number(p.equity),
      }));
    }
    return (drawdownQ.data?.items ?? []).map((p) => ({
      label: new Date(p.timestamp).toLocaleDateString("en-US", { month: "short", day: "2-digit" }),
      sublabel: `${formatTimestamp(p.timestamp)} · ${p.regime}`,
      value: Number(p.drawdown_pct),
    }));
  }, [chartMode, equityQ.data, drawdownQ.data]);

  const runCols: ColumnDef<BacktestRunItem>[] = [
    { key: "key", header: "Run Key", render: (r) => <span className="font-mono text-[#f19b65]">{r.idempotency_key}</span> },
    { key: "mkt", header: "Market / TF", render: (r) => <span>{r.market} · {r.timeframe}</span> },
    {
      key: "source",
      header: "Data Classification",
      render: (r) => (
        <Badge tone={r.is_synthetic ? "warning" : r.data_coverage_pct < 100 ? "accent" : "positive"}>
          {r.is_synthetic ? "Synthetic Fixture" : r.data_coverage_pct < 100 ? "Partial Genuine" : r.provider_code}
        </Badge>
      ),
    },
    { key: "cov", header: "Coverage %", align: "right", render: (r) => <span>{r.data_coverage_pct}%</span> },
    { key: "st", header: "Status", align: "right", render: (r) => <Badge tone={r.status === "COMPLETED" ? "positive" : "neutral"}>{r.status}</Badge> },
  ];

  const perf = perfQ.data?.performance ?? activeRun?.performance ?? {};
  const matchedConfig = (configsQ.data?.items ?? []).find((c) => c.config_id === activeRun?.config_id);
  const totalCandles = (coverageQ.data?.shared_market_candles ?? 0) + (coverageQ.data?.personal_market_candles ?? 0);

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Institutional-Flow Backtesting Engine"
        subtitle="Walk-forward simulation, genuine vs synthetic provenance, risk/return decomposition & run comparison"
        action={<Badge tone="accent">{runs.length} Runs Persisted</Badge>}
      />

      {runsQ.isError && <ErrorState message="Failed to fetch backtesting runs." />}

      {activeRun?.is_synthetic && (
        <div className="rounded-xl border border-[#fbbf24]/30 bg-[#fbbf24]/10 px-4 py-3 flex items-center gap-3 text-xs text-[#fde68a]">
          <AlertTriangle className="w-4 h-4 text-[#fbbf24] shrink-0" />
          <span>
            <strong>SYNTHETIC FIXTURE NOTICE:</strong> Run <code className="font-mono">{activeRun.idempotency_key}</code> has{" "}
            <code className="font-mono">is_synthetic = true</code> and <strong>{totalCandles} genuine historical candles</strong>. Synthetic runs test engine mechanics only, never real alpha.
          </span>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Saved Configs" value={configsQ.data?.total ?? 0} icon={<FlaskConical className="w-4 h-4" />} loading={configsQ.isLoading} />
        <MetricCard label="Total Return %" value={`${Number(perf.total_return_pct ?? 0).toFixed(2)}%`} tone={Number(perf.total_return_pct ?? 0) >= 0 ? "positive" : "negative"} />
        <MetricCard label="Max Drawdown %" value={`${Number(perf.max_drawdown_pct ?? 0).toFixed(2)}%`} tone="negative" />
        <MetricCard
          label="Historical Coverage"
          value={`${activeRun?.data_coverage_pct ?? 0}%`}
          subtext={`DB Candles: ${formatNumber(totalCandles)}`}
          tone={totalCandles > 0 ? "cyan" : "warning"}
        />
      </div>

      <Tabs
        activeTab={tab}
        onChange={setTab}
        tabs={[
          { id: "curves", label: "Curves & Metrics" },
          { id: "regimes", label: "Regimes & Signals", count: regimesQ.data?.items.length ?? 0 },
          { id: "trades", label: "Trade Stats", count: tradesQ.data?.total ?? 0 },
          { id: "compare", label: "Compare Runs" },
          { id: "assumptions", label: "Execution Assumptions" },
        ]}
      />

      {tab === "curves" && (
        <div className="space-y-4">
          <div className="terminal-hero-chart p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-xs text-[#9c948c]">
                  {activeRun ? `Run ${activeRun.idempotency_key} · ${activeRun.market} ${activeRun.timeframe}` : "Select a run"}
                </p>
                <p className="text-sm font-semibold text-white mt-0.5">
                  {chartMode === "equity" ? "Portfolio Equity Curve" : "Historical Drawdown (%)"}
                </p>
              </div>
              <Tabs
                activeTab={chartMode}
                onChange={(id) => setChartMode(id as "equity" | "drawdown")}
                tabs={[
                  { id: "equity", label: "Equity Curve" },
                  { id: "drawdown", label: "Drawdown Curve" },
                ]}
              />
            </div>

            <ObsidianAreaChart
              points={chartPoints}
              tone={chartMode === "drawdown" ? "coral" : "copper"}
              unitPrefix={chartMode === "equity" ? "₹" : ""}
              unitSuffix={chartMode === "drawdown" ? "%" : ""}
              emptyMessage="Select a backtest run to inspect equity and drawdown curves."
            />
          </div>

          <div className="terminal-panel p-4 grid grid-cols-2 md:grid-cols-4 gap-4 text-xs">
            <div><span className="text-[#8c857e] block">Volatility</span><span className="font-mono text-white">{String(perf.volatility ?? "N/A")}</span></div>
            <div><span className="text-[#8c857e] block">Downside Deviation</span><span className="font-mono text-white">{String(perf.downside_deviation ?? "N/A")}</span></div>
            <div>
              <span className="text-[#8c857e] block">Sharpe Ratio</span>
              <span className="font-mono text-[#fbbf24]">
                {perf.sharpe_ratio ?? "Unavailable (0 return variance / < 20 bars)"}
              </span>
            </div>
            <div>
              <span className="text-[#8c857e] block">Historical VaR 95%</span>
              <span className="font-mono text-[#fbbf24]">
                {perf.historical_var_95 ?? String(perf.var_methodology ?? "Requires >= 20 return bars")}
              </span>
            </div>
          </div>
        </div>
      )}

      {tab === "regimes" && (
        <div className="space-y-4">
          <div className="terminal-panel p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
            <div>Signals Fired: <span className="text-white">{signalsQ.data?.summary.total_signals ?? 0}</span></div>
            <div>Directional Hits: <span className="text-[#3ee08f]">{signalsQ.data?.summary.directional_hits ?? 0}</span></div>
            <div>Directional Accuracy: <span className="text-[#fbbf24]">{signalsQ.data?.summary.directional_accuracy ?? "Unavailable (0 signals)"}</span></div>
            <div>False Positive Rate: <span className="text-[#fbbf24]">{signalsQ.data?.summary.false_positive_rate ?? "Unavailable"}</span></div>
          </div>
          <DataTable
            columns={[
              { key: "sym", header: "Symbol", render: (r) => <span className="font-mono text-[#f19b65]">{r.symbol}</span> },
              { key: "reg", header: "Regime", render: (r) => <Badge tone={r.regime === "INSUFFICIENT_DATA" ? "warning" : "cyan"}>{r.regime}</Badge> },
              { key: "ts", header: "Timestamp", render: (r) => <span>{formatTimestamp(r.timestamp)}</span> },
              { key: "exp", header: "Explanation", render: (r) => <span className="text-[#9c948c] whitespace-normal">{r.explanation}</span> },
            ]}
            rows={regimesQ.data?.items ?? []}
            rowKey={(r) => `${r.symbol}-${r.timestamp}`}
          />
        </div>
      )}

      {tab === "trades" && (
        <DataTable
          columns={[
            { key: "sym", header: "Symbol", render: (r) => <span className="font-mono">{String(r.symbol ?? "—")}</span> },
            { key: "side", header: "Side", render: (r) => <span>{String(r.side ?? "—")}</span> },
            { key: "pnl", header: "PnL", align: "right", render: (r) => <span>{String(r.pnl ?? 0)}</span> },
          ]}
          rows={tradesQ.data?.items ?? []}
          rowKey={(r) => String(r.trade_id ?? Math.random())}
          emptyKind="zero"
          emptyTitle="0 Executed Backtest Trades"
          emptyDescription="Insufficient signal bars (`< 15` bars / `INSUFFICIENT_DATA`) produced 0 simulated trades in this run."
        />
      )}

      {tab === "compare" && (
        <div className="terminal-panel p-5 space-y-4 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-[#8c857e]">Compare Run A (<strong className="text-[#f19b65]">{activeRun?.idempotency_key}</strong>) vs Run B:</span>
            <select
              value={compareRun?.run_id ?? ""}
              onChange={(e) => setCompareRunId(e.target.value)}
              className="h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-white"
            >
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.idempotency_key} ({r.data_coverage_pct}%)
                </option>
              ))}
            </select>
          </div>
          {compareRun && (
            <div className="grid grid-cols-3 gap-3 font-mono bg-[#0b0a09] p-4 rounded-xl border border-white/[0.06]">
              <div className="text-[#8c857e]">Metric</div>
              <div className="text-[#f19b65]">{activeRun?.idempotency_key}</div>
              <div className="text-[#2dd4bf]">{compareRun.idempotency_key}</div>
              <div>Synthetic Flag</div><div>{String(activeRun?.is_synthetic)}</div><div>{String(compareRun.is_synthetic)}</div>
              <div>Coverage %</div><div>{activeRun?.data_coverage_pct}%</div><div>{compareRun.data_coverage_pct}%</div>
              <div>Total Return %</div><div>{String(activeRun?.performance.total_return_pct ?? 0)}%</div><div>{String(compareRun.performance.total_return_pct ?? 0)}%</div>
              <div>Max Drawdown %</div><div>{String(activeRun?.performance.max_drawdown_pct ?? 0)}%</div><div>{String(compareRun.performance.max_drawdown_pct ?? 0)}%</div>
            </div>
          )}
        </div>
      )}

      {tab === "assumptions" && (
        <div className="terminal-panel p-5 text-xs">
          <pre className="font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.06] overflow-x-auto">
            {JSON.stringify(matchedConfig ?? { run_id: activeRunId, is_synthetic: activeRun?.is_synthetic, provider_code: activeRun?.provider_code }, null, 2)}
          </pre>
        </div>
      )}

      <div className="space-y-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
          Backtest Run History (Click any row to inspect)
        </h3>
        <DataTable
          columns={runCols}
          rows={runs}
          rowKey={(r) => r.run_id}
          loading={runsQ.isLoading}
          onRowClick={(r) => setSelectedRunId(r.run_id)}
          selectedKey={activeRunId}
        />
      </div>
    </div>
  );
};
