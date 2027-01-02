import React, { useMemo, useState } from "react";
import { NavLink } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  ArrowUpDown,
  BarChart3,
  Briefcase,
  Compass,
  Database,
  Globe2,
  ShieldCheck,
  X,
} from "lucide-react";
import { AreaPoint, BarItem, ObsidianAreaChart, ObsidianBarChart } from "@/components/charts/ObsidianCharts";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { MetricCard } from "@/components/ui/MetricCard";
import { ErrorState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { useToast } from "@/components/ui/ToastProvider";
import { formatLatencyMs, formatNumber, formatTimestamp } from "@/lib/format";
import { RevealPanel } from "@/lib/motion";
import { TodayPanel } from "./TodayPanel";
import { apiRequest } from "@/services/apiClient";
import {
  AgentTelemetryItem,
  ApiError,
  BacktestCoverageResponse,
  BacktestRunItem,
  EntitlementItem,
  ExchangeDefinition,
  IngestionStatusResponse,
  InstrumentProviderItem,
  MarketDefinition,
  MonitoringHealthResponse,
  PaperAccountItem,
  PlatformHealthResponse,
  RegimeObservationItem,
  RiskHealthResponse,
  RiskPaperSnapshot,
  SchedulerSnapshot,
} from "@/types/api";

export const OverviewPage: React.FC = () => {
  const qc = useQueryClient();
  const { pushToast } = useToast();
  const [tfRange, setTfRange] = useState<"1 year" | "6 month" | "3 month" | "1 month">("6 month");
  const [sortDesc, setSortDesc] = useState(true);
  const [selectedAcctId, setSelectedAcctId] = useState("");
  const [createAcctOpen, setCreateAcctOpen] = useState(false);
  const [acctName, setAcctName] = useState("Research Desk Alpha");
  const [acctCapital, setAcctCapital] = useState("1000000");

  const healthQ = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => apiRequest<PlatformHealthResponse>("/health", { signal, skipAuth: true }),
    refetchInterval: 30_000,
  });

  const monHealthQ = useQuery({
    queryKey: ["monitoring-health"],
    queryFn: ({ signal }) => apiRequest<MonitoringHealthResponse>("/monitoring/health", { signal }),
    refetchInterval: 30_000,
  });

  const marketsQ = useQuery({
    queryKey: ["instruments-markets"],
    queryFn: ({ signal }) => apiRequest<MarketDefinition[]>("/instruments/markets", { signal }),
  });

  const exchangesQ = useQuery({
    queryKey: ["instruments-exchanges"],
    queryFn: ({ signal }) => apiRequest<ExchangeDefinition[]>("/instruments/exchanges", { signal }),
  });

  const instProvidersQ = useQuery({
    queryKey: ["instruments-providers"],
    queryFn: ({ signal }) => apiRequest<InstrumentProviderItem[]>("/instruments/providers", { signal }),
  });

  const ingestionQ = useQuery({
    queryKey: ["market-data-ingestion-status"],
    queryFn: ({ signal }) => apiRequest<IngestionStatusResponse>("/market-data/ingestion/status", { signal }),
  });

  const coverageQ = useQuery({
    queryKey: ["backtesting-coverage"],
    queryFn: ({ signal }) => apiRequest<BacktestCoverageResponse>("/backtesting/instruments/coverage", { signal }),
  });

  const flowConfirmQ = useQuery({
    queryKey: ["overview-flow-confirmation"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>("/market-flow/confirmation", { signal }),
  });

  const flowSignalSumQ = useQuery({
    queryKey: ["overview-flow-signals-summary"],
    queryFn: ({ signal }) =>
      apiRequest<{ total: number; by_severity: Record<string, number>; by_lifecycle: Record<string, number> }>(
        "/market-flow/signals/summary",
        { signal }
      ),
  });

  const agentsQ = useQuery({
    queryKey: ["monitoring-agents"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: AgentTelemetryItem[]; total: number }>("/monitoring/agents", { signal }),
    refetchInterval: 20_000,
  });

  const schedulerQ = useQuery({
    queryKey: ["monitoring-scheduler"],
    queryFn: ({ signal }) => apiRequest<SchedulerSnapshot>("/monitoring/scheduler", { signal }),
    refetchInterval: 20_000,
  });

  const riskHealthQ = useQuery({
    queryKey: ["risk-health"],
    queryFn: ({ signal }) => apiRequest<RiskHealthResponse>("/risk/health", { signal }),
  });

  const riskPaperQ = useQuery({
    queryKey: ["monitoring-risk-paper"],
    queryFn: ({ signal }) => apiRequest<RiskPaperSnapshot>("/monitoring/risk-paper", { signal }),
  });

  const entitlementsQ = useQuery({
    queryKey: ["entitlements"],
    queryFn: ({ signal }) => apiRequest<{ items: EntitlementItem[]; total?: number }>("/entitlements", { signal }),
  });

  const paperAccountsQ = useQuery({
    queryKey: ["paper-accounts"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: PaperAccountItem[]; total: number }>("/paper/accounts", { signal }),
  });

  const backtestRunsQ = useQuery({
    queryKey: ["backtesting-runs-overview"],
    queryFn: ({ signal }) => apiRequest<{ items: BacktestRunItem[]; total: number }>("/backtesting/runs?limit=5", { signal }),
  });

  const latestRun = backtestRunsQ.data?.items?.[0];
  const latestRunId = latestRun?.run_id;

  const equityCurveQ = useQuery({
    queryKey: ["backtest-equity-curve", latestRunId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<{ timestamp: string; equity: string; cash: string }>; total: number }>(
        `/backtesting/runs/${latestRunId}/equity-curve`,
        { signal }
      ),
    enabled: Boolean(latestRunId),
  });

  const regimesQ = useQuery({
    queryKey: ["overview-regimes", latestRunId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: RegimeObservationItem[] }>(`/backtesting/runs/${latestRunId}/regimes`, { signal }),
    enabled: Boolean(latestRunId),
  });

  const createAccountMut = useMutation({
    mutationFn: () =>
      apiRequest("/paper/accounts", {
        method: "POST",
        body: {
          name: acctName.trim() || "Research Desk Alpha",
          base_currency: "INR",
          initial_capital: Number(acctCapital) || 1000000,
        },
      }),
    onSuccess: () => {
      setCreateAcctOpen(false);
      void qc.invalidateQueries({ queryKey: ["paper-accounts"] });
      pushToast({ title: "Paper Account Initialized", description: "Virtual capital persisted in PostgreSQL ledger." });
    },
    onError: (err) => {
      pushToast({
        title: "Account Creation Failed",
        description: err instanceof ApiError ? err.message : "Request failed",
      });
    },
  });

  const areaPoints: AreaPoint[] = useMemo(() => {
    const pts = equityCurveQ.data?.items ?? [];
    if (pts.length === 0) return [];
    const days = tfRange === "1 month" ? 31 : tfRange === "3 month" ? 92 : tfRange === "6 month" ? 183 : 366;
    const end = new Date(pts[pts.length - 1].timestamp).getTime();
    const inRange = pts.filter((p) => end - new Date(p.timestamp).getTime() <= days * 86_400_000);
    const sliced = inRange.length > 0 ? inRange : pts;
    return sliced.map((p) => {
      const d = new Date(p.timestamp);
      const shortLabel = Number.isNaN(d.getTime())
        ? p.timestamp
        : d.toLocaleDateString("en-US", { month: "short", day: "2-digit" });
      return {
        label: shortLabel,
        sublabel: formatTimestamp(p.timestamp),
        value: Number(p.equity),
      };
    });
  }, [equityCurveQ.data, tfRange]);

  const agentBars: BarItem[] = useMemo(() => {
    const items = agentsQ.data?.items ?? [];
    if (items.length === 0) return [];
    const SHORT_ROLE: Record<string, string> = {
      market_data: "Market",
      data_quality: "Quality",
      provider_health: "Health",
      institutional_flow: "Flow",
      recovery_diagnostics: "Diag",
      supervisor: "Superv",
    };
    const mapped = items.map((a) => ({
      label: SHORT_ROLE[a.role] ?? a.role.split("_")[0],
      value: a.execution_count,
      duration: a.last_duration_ms ?? 0,
    }));
    mapped.sort((a, b) =>
      sortDesc ? b.value - a.value || b.duration - a.duration : a.value - b.value || a.duration - b.duration
    );
    let peakIdx = -1;
    let peakScore = -1;
    mapped.forEach((m, idx) => {
      const composite = m.value * 1000 + m.duration;
      if (m.value > 0 && composite > peakScore) {
        peakScore = composite;
        peakIdx = idx;
      }
    });
    return mapped.map((m, idx) => ({
      label: m.label,
      value: m.value,
      highlight: idx === peakIdx,
    }));
  }, [agentsQ.data, sortDesc]);

  const marketList = Array.isArray(marketsQ.data) ? marketsQ.data : [];
  const exchangeList = Array.isArray(exchangesQ.data) ? exchangesQ.data : [];
  const providerList = Array.isArray(instProvidersQ.data) ? instProvidersQ.data : [];
  const accounts = Array.isArray(paperAccountsQ.data?.items) ? paperAccountsQ.data!.items : [];
  const activeAccount = accounts.find((a) => a.account_id === selectedAcctId) ?? accounts[0];
  const agentItems = Array.isArray(agentsQ.data?.items) ? agentsQ.data!.items : [];
  const runningAgents = agentItems.filter((a) => a.state === "running").length;
  const entitlementItems = Array.isArray(entitlementsQ.data?.items) ? entitlementsQ.data!.items : [];
  const approvedProviders = entitlementItems.filter((e) => e.authorization_status === "APPROVED").length;
  const enabledAdapters = providerList.filter((p) => p.is_enabled).length;
  const totalCandles = (coverageQ.data?.shared_market_candles ?? 0) + (coverageQ.data?.personal_market_candles ?? 0);
  const latestRegime = regimesQ.data?.items?.[regimesQ.data.items.length - 1];
  const warnings = monHealthQ.data?.warnings ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold tracking-tight text-[#f5f2ef]">
            Platform Overview — Institutional Command Centre
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={coverageQ.data?.genuine_historical_data_available ? "positive" : "warning"}>
            {coverageQ.data?.genuine_historical_data_available ? "Market history ready" : "No market history yet"}
          </Badge>
          <Badge tone="cyan">
            {riskHealthQ.data?.live_trading_enabled ? "LIVE" : "PAPER ONLY · LIVE OFF"}
          </Badge>
        </div>
      </div>

      {healthQ.isError && (
        <ErrorState
          isUnavailable={healthQ.error instanceof ApiError && healthQ.error.isNetworkError}
          message={healthQ.error instanceof Error ? healthQ.error.message : "Failed to reach /health"}
        />
      )}

      {warnings.length > 0 && (
        <div className="rounded-xl border border-[#fbbf24]/30 bg-[#fbbf24]/10 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#fde68a]">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-[#fbbf24] shrink-0" />
            <span>
              Pipeline Status <strong className="uppercase">{monHealthQ.data?.processing_status}</strong>:{" "}
              <code className="font-mono">{warnings.join(", ")}</code>
            </span>
          </span>
          <NavLink to="/monitoring" className="text-[11px] font-semibold text-[#fbbf24] hover:underline flex items-center gap-1">
            Inspect Consumer Diagnostics <ArrowRight className="w-3 h-3" />
          </NavLink>
        </div>
      )}

      <TodayPanel />

      {/* Top KPI Telemetry Strip */}
      <RevealPanel>
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <MetricCard
            label="Market Registry"
            value={`${marketList.length} Markets / ${exchangeList.length} Venues`}
            subtext={`${enabledAdapters}/${providerList.length} ingestion adapters enabled`}
            icon={<Globe2 className="w-4 h-4" />}
            loading={marketsQ.isLoading || exchangesQ.isLoading}
          />
          <MetricCard
            label="Market history bars"
            value={formatNumber(totalCandles)}
            numericValue={totalCandles}
            subtext={coverageQ.data?.genuine_historical_data_available ? "From data providers" : "None stored yet"}
            tone={totalCandles > 0 ? "positive" : "warning"}
            icon={<Database className="w-4 h-4" />}
            loading={coverageQ.isLoading}
          />
          <MetricCard
            label="Operational Agents"
            value={`${runningAgents}/${agentsQ.data?.total ?? 0}`}
            numericValue={runningAgents}
            subtext={`${schedulerQ.data?.enabled_jobs ?? 0}/${schedulerQ.data?.registered_jobs ?? 0} scheduler jobs`}
            tone="accent"
            loading={agentsQ.isLoading}
          />
          <MetricCard
            label="Provider Entitlements"
            value={`${approvedProviders}/${entitlementsQ.data?.items.length ?? 0}`}
            numericValue={approvedProviders}
            subtext={ingestionQ.data?.websocket?.connected ? "Stream connected" : "Stream idle"}
            tone="cyan"
            loading={entitlementsQ.isLoading}
          />
          <MetricCard
            label="Infrastructure"
            value={formatLatencyMs(healthQ.data?.dependencies?.database?.latency_ms)}
            numericValue={healthQ.data?.dependencies?.database?.latency_ms}
            subtext={`Timescale ${healthQ.data?.dependencies?.database?.timescaledb_version ?? "—"} · Redis ${formatLatencyMs(healthQ.data?.dependencies?.redis?.latency_ms)}`}
            tone={healthQ.data?.status === "healthy" ? "positive" : "negative"}
            loading={healthQ.isLoading}
          />
        </div>
      </RevealPanel>

      {/* Main Command Centre 2-Column Asymmetric Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* PRIMARY FOCUS (8 cols): A. Market Intelligence + Equity Canvas + B. Institutional Activity + C. Multi-Timeframe */}
        <div className="lg:col-span-8 space-y-4">
          {latestRun && <section className="terminal-hero-chart p-5">
            <div className="flex flex-wrap items-start justify-between gap-4 mb-3">
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
                    Latest backtest
                  </span>
                  {latestRun?.is_synthetic && <Badge tone="warning">Synthetic Backtest Fixture</Badge>}
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="text-2xl font-semibold tabular-nums tracking-tight text-white">
                    {latestRun
                      ? `Run ${latestRun.idempotency_key} · ${latestRun.market} (${latestRun.timeframe})`
                      : "Historical Market Coverage"}
                  </span>
                  {latestRun && (
                    <span className="text-xs text-[#2dd4bf] tabular-nums">
                      Coverage {latestRun.data_coverage_pct}% · Latest {formatTimestamp(healthQ.data?.timestamp)}
                    </span>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-1 bg-[#0e0c0a] p-1 rounded-lg border border-white/[0.06]">
                {(["1 year", "6 month", "3 month", "1 month"] as const).map((tf) => (
                  <button
                    key={tf}
                    type="button"
                    onClick={() => setTfRange(tf)}
                    className={`px-3 py-1 rounded-md text-[11px] font-medium transition-colors ${
                      tfRange === tf ? "bg-[#26221e] text-white border border-white/[0.08]" : "text-[#7d766f] hover:text-white"
                    }`}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>

            {equityCurveQ.isLoading ? (
              <LoadingSkeleton lines={5} />
            ) : (
              <ObsidianAreaChart
                points={areaPoints}
                unitPrefix={latestRun?.market === "INDIA" ? "₹" : latestRun?.market === "UNITED_STATES" ? "$" : ""}
                emptyMessage={`Genuine DB candles: ${formatNumber(totalCandles)} · Execute a backtest run or ingest market history to render time-series progression.`}
              />
            )}

            <div className="mt-3 pt-3 border-t border-white/[0.06] flex flex-wrap items-center justify-between gap-3 text-[11px] text-[#8c857e] tabular-nums">
              <div className="flex flex-wrap items-center gap-3">
                <span>Markets: {marketList.map((m) => m.market).join(", ") || "—"}</span>
                <span className="text-white/20">|</span>
                <span>Adapter ({ingestionQ.data?.provider_code ?? "binance_spot"}): {ingestionQ.data?.enabled ? "ENABLED" : "DISABLED"}</span>
              </div>
              <NavLink to="/markets" className="text-[#f19b65] hover:underline font-medium flex items-center gap-1">
                Open Markets & Instrument Master <ArrowRight className="w-3 h-3" />
              </NavLink>
            </div>
          </section>}

          {/* B. Institutional Activity & C. Multi-Timeframe Intelligence Row */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* B. Institutional Activity Boundary */}
            <section className="terminal-panel p-5 flex flex-col justify-between space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c] flex items-center gap-1.5">
                    <Activity className="w-3.5 h-3.5 text-[#e07b42]" /> Institutional flow
                  </span>
                  <h2 className="text-sm font-semibold text-[#f5f2ef] mt-1">
                    Flow signals
                  </h2>
                </div>
                
              </div>

              <div className="rounded-xl bg-[#0e0c0b] border border-white/[0.06] p-3.5 space-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-[#8c857e]">Active Flow Signals</span>
                  <span className="font-mono text-[#f5f2ef] tabular-nums">{flowSignalSumQ.data?.total ?? 0}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[#8c857e]">High or critical</span>
                  <span className="font-mono text-[#f5f2ef] tabular-nums">
                    {(flowSignalSumQ.data?.by_severity?.CRITICAL ?? 0) + (flowSignalSumQ.data?.by_severity?.HIGH ?? 0)}
                  </span>
                </div>
              </div>

              <NavLink
                to="/institutional-flow"
                className="w-full py-2 px-3 rounded-lg bg-[#1d1916] border border-white/[0.08] hover:border-[#e07b42]/45 text-xs font-medium text-[#f5f2ef] flex items-center justify-between transition-colors"
              >
                <span>Open Institutional Flow Workstation</span>
                <ArrowRight className="w-3.5 h-3.5 text-[#e07b42]" />
              </NavLink>
            </section>

            {/* C. Multi-Timeframe Intelligence */}
            <section className="terminal-panel p-5 flex flex-col justify-between space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c] flex items-center gap-1.5">
                    <BarChart3 className="w-3.5 h-3.5 text-[#2dd4bf]" /> Timeframes
                  </span>
                  <h2 className="text-sm font-semibold text-[#f5f2ef] mt-1">
                    Agreement from 1 minute to 1 day
                  </h2>
                </div>
                <Badge tone={(flowConfirmQ.data?.items.length ?? 0) > 0 ? "positive" : "warning"}>
                  {(flowConfirmQ.data?.items.length ?? 0) > 0 ? "Confirmed" : "0 Observations"}
                </Badge>
              </div>

              <div className="rounded-xl bg-[#0e0c0b] border border-white/[0.06] p-3.5 space-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-[#8c857e]">Timeframe Confirmations</span>
                  <span className="font-mono text-[#f5f2ef] tabular-nums">{flowConfirmQ.data?.items.length ?? 0}</span>
                </div>
              </div>

              <NavLink
                to="/multi-timeframe"
                className="w-full py-2 px-3 rounded-lg bg-[#1d1916] border border-white/[0.08] hover:border-[#2dd4bf]/45 text-xs font-medium text-[#f5f2ef] flex items-center justify-between transition-colors"
              >
                <span>Inspect Multi-Timeframe Rules & Matrix</span>
                <ArrowRight className="w-3.5 h-3.5 text-[#2dd4bf]" />
              </NavLink>
            </section>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
          {/* F. Paper Portfolio Summary (Structured, Non-Decorative) */}
          <section className="terminal-panel p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c] flex items-center gap-1.5">
                <Briefcase className="w-3.5 h-3.5 text-[#e07b42]" /> Paper portfolio
              </span>
              <button
                type="button"
                onClick={() => setCreateAcctOpen(true)}
                className="px-2.5 py-1 rounded-lg bg-[#e07b42]/15 hover:bg-[#e07b42]/25 text-[11px] font-medium text-[#f19b65] border border-[#e07b42]/30 transition-colors"
              >
                + New Account
              </button>
            </div>

            {accounts.length > 0 && (
              <select
                aria-label="Select paper account"
                value={activeAccount?.account_id ?? ""}
                onChange={(e) => setSelectedAcctId(e.target.value)}
                className="w-full h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
              >
                {accounts.map((a) => (
                  <option key={a.account_id} value={a.account_id}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}

            <div className="rounded-xl bg-[#0e0c0b] border border-white/[0.06] p-3.5 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[#8c857e]">Virtual Cash</span>
                <span className="text-base font-semibold text-white tabular-nums">
                  {activeAccount
                    ? `${activeAccount.base_currency} ${Number(activeAccount.cash_balance).toLocaleString(undefined, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}`
                    : "0 Accounts"}
                </span>
              </div>
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-[#8c857e]">Execution Mode</span>
                <span className="inline-flex items-center gap-1 text-[#3ee08f] font-medium">
                  <ShieldCheck className="w-3 h-3" /> Simulated Paper Only
                </span>
              </div>
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-[#8c857e]">Risk Evals / Ledger</span>
                <span className="font-mono text-[#d6cfc7] tabular-nums">
                  {riskPaperQ.data?.risk_evaluations ?? 0} evals · {riskPaperQ.data?.ledger_integrity_ok !== false ? "Ledger OK" : "Check"}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <NavLink
                to="/risk"
                className="py-2 rounded-lg bg-[#191614] border border-white/[0.08] text-xs font-medium text-[#e6dfd7] text-center hover:bg-[#231e1b]"
              >
                Risk Desk
              </NavLink>
              <NavLink
                to="/paper-trading"
                className="py-2 rounded-lg bg-[#e07b42] text-xs font-semibold text-white text-center hover:bg-[#f08b52]"
              >
                Paper Trading
              </NavLink>
            </div>
          </section>

          {/* Compact Provider Status Readout */}
          <section className="terminal-panel p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c]">
                Provider Entitlements
              </span>
              <NavLink to="/providers" className="text-[11px] text-[#f19b65] hover:underline">
                Matrix ({entitlementsQ.data?.items.length ?? 0})
              </NavLink>
            </div>
            <div className="space-y-1.5">
              {(entitlementsQ.data?.items ?? []).slice(0, 4).map((p) => (
                <div key={p.provider_code} className="flex items-center justify-between text-xs py-1 border-b last:border-b-0 border-white/[0.04]">
                  <span className="font-mono text-[#d6cfc7]">
                    {p.provider_code} <span className="text-[#7d766f]">({p.access_scope})</span>
                  </span>
                  <Badge tone={p.authorization_status === "APPROVED" ? "positive" : "warning"}>
                    {p.authorization_status}
                  </Badge>
                </div>
              ))}
            </div>
          </section>
          </div>
        </div>

        {/* SUPPORTING WORKSPACE (4 cols): D. Regime + E. Operational Agents + F. Paper Portfolio + Providers */}
        <div className="lg:col-span-4 space-y-4">
          {/* D. Market Regime */}
          <section className="terminal-panel p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c] flex items-center gap-1.5">
                <Compass className="w-3.5 h-3.5 text-[#2dd4bf]" /> Market phase
              </span>
              <NavLink to="/regimes" className="text-[11px] text-[#2dd4bf] hover:underline">
                History
              </NavLink>
            </div>
            {latestRegime ? (
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <Badge tone={latestRegime.regime === "INSUFFICIENT_DATA" ? "warning" : "cyan"}>
                    {latestRegime.regime}
                  </Badge>
                  <span className="font-mono text-[11px] text-[#8c857e]">
                    {latestRegime.symbol} · v{latestRegime.config_version}
                  </span>
                </div>
                <p className="text-[11px] text-[#9c948c] leading-relaxed">{latestRegime.explanation}</p>
              </div>
            ) : (
              <p className="text-xs text-[#7d766f]">Run a backtest to see how the market phase was classified.</p>
            )}
          </section>

          {/* E. Operational Intelligence */}
          <section className="terminal-panel p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#9c948c]">
                  Agents
                </span>
                <div className="flex items-baseline gap-2 mt-0.5">
                  <span className="text-lg font-semibold text-white tabular-nums">
                    {runningAgents}/{agentsQ.data?.total ?? 0} Running
                  </span>
                  <span className="text-[11px] text-[#3ee08f] tabular-nums">
                    {schedulerQ.data?.workers_running ?? 0} worker active
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSortDesc((s) => !s)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1d1916] border border-white/[0.06] text-[11px] text-[#d6cfc7] hover:text-white"
              >
                Sort <ArrowUpDown className="w-3 h-3" />
              </button>
            </div>

            {agentsQ.isLoading ? (
              <LoadingSkeleton lines={4} />
            ) : (
              <ObsidianBarChart bars={agentBars} emptyMessage="No agent executions recorded yet" />
            )}

            <div className="pt-2 border-t border-white/[0.06] flex items-center justify-between text-[11px]">
              <span className="text-[#8c857e]">Pipeline: {(monHealthQ.data?.processing_status ?? "—").toUpperCase()}</span>
              <NavLink to="/agents" className="text-[#f19b65] hover:underline font-medium">
                Agent Topology →
              </NavLink>
            </div>
          </section>

        </div>
      </div>

      {/* Create Paper Account Modal */}
      {createAcctOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4"
          onClick={() => setCreateAcctOpen(false)}
        >
          <div
            className="w-full max-w-md terminal-panel p-6 space-y-4 shadow-2xl animate-panel-enter"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">Initialize Simulated Paper Account</h3>
              <button
                type="button"
                onClick={() => setCreateAcctOpen(false)}
                aria-label="Close modal"
                className="text-[#857e76] hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-[#9c948c]">
              Creates a virtual paper ledger persisted in PostgreSQL (`ENABLE_LIVE_TRADING=false` permanently enforced).
            </p>
            <Input label="Account Name" value={acctName} onChange={(e) => setAcctName(e.target.value)} />
            <Input
              label="Initial Virtual Capital (INR)"
              type="number"
              min={1000}
              value={acctCapital}
              onChange={(e) => setAcctCapital(e.target.value)}
            />
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setCreateAcctOpen(false)}>
                Cancel
              </Button>
              <Button onClick={() => createAccountMut.mutate()} disabled={createAccountMut.isPending}>
                {createAccountMut.isPending ? "Creating..." : "Create Paper Account"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
