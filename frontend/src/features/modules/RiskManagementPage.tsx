import React, { useState } from "react";
import { NavLink } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowRight, ShieldAlert, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { Input } from "@/components/ui/Input";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { useToast } from "@/components/ui/ToastProvider";
import { formatTimestamp } from "@/lib/format";
import { PAPER_EXCHANGES } from "@/lib/paperExchanges";
import { apiRequest } from "@/services/apiClient";
import { ApiError, PaperAccountItem, RiskHealthResponse, RiskPaperSnapshot } from "@/types/api";

interface RiskEvalHistoryItem {
  id: string;
  symbol: string;
  side: string;
  quantity: number;
  decision: string;
  reasons: string[];
  timestamp: string;
}

export const RiskManagementPage: React.FC = () => {
  const { pushToast } = useToast();
  const [accountId, setAccountId] = useState("");
  const [symbol, setSymbol] = useState("RELIANCE");
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState("10");
  const [exchange, setExchange] = useState("NSE");
  const [evalResult, setEvalResult] = useState<Record<string, unknown> | null>(null);
  const [evalHistory, setEvalHistory] = useState<RiskEvalHistoryItem[]>([]);

  const riskHealthQ = useQuery({
    queryKey: ["risk-health"],
    queryFn: ({ signal }) => apiRequest<RiskHealthResponse>("/risk/health", { signal }),
  });

  const snapQ = useQuery({
    queryKey: ["monitoring-risk-paper"],
    queryFn: ({ signal }) => apiRequest<RiskPaperSnapshot>("/monitoring/risk-paper", { signal }),
  });

  const accountsQ = useQuery({
    queryKey: ["paper-accounts"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: PaperAccountItem[]; total: number }>("/paper/accounts", { signal }),
  });

  const accounts = accountsQ.data?.items ?? [];
  const activeAccountId = accountId || accounts[0]?.account_id || "";

  const limitsQ = useQuery({
    queryKey: ["risk-limits", activeAccountId],
    queryFn: ({ signal }) => apiRequest<Record<string, unknown>>(`/risk/limits/${activeAccountId}`, { signal }),
    enabled: Boolean(activeAccountId),
  });

  const exposureQ = useQuery({
    queryKey: ["risk-exposure", activeAccountId],
    queryFn: ({ signal }) => apiRequest<Record<string, unknown>>(`/risk/exposure/${activeAccountId}`, { signal }),
    enabled: Boolean(activeAccountId),
  });

  const evalMut = useMutation({
    mutationFn: () =>
      apiRequest<Record<string, unknown>>("/risk/evaluate", {
        method: "POST",
        body: {
          account_id: activeAccountId,
          symbol: symbol.trim().toUpperCase(),
          exchange,
          side,
          quantity,
        },
      }),
    onSuccess: (res) => {
      setEvalResult(res);
      const decision = String(res.decision ?? (res.approved ? "APPROVED" : "REJECTED"));
      const reasons = Array.isArray(res.triggered_constraints) ? res.triggered_constraints.map(String) : [];
      setEvalHistory((prev) => [
        {
          id: `${Date.now()}`,
          symbol: symbol.trim().toUpperCase(),
          side,
          quantity: Number(quantity) || 1,
          decision,
          reasons,
          timestamp: new Date().toISOString(),
        },
        ...prev.slice(0, 9),
      ]);
      pushToast({ title: `Risk Decision: ${decision}`, description: "Pre-trade evaluation returned from backend." });
    },
    onError: (err) => {
      pushToast({ title: "Evaluation Failed", description: err instanceof ApiError ? err.message : "Error" });
    },
  });

  const histCols: ColumnDef<RiskEvalHistoryItem>[] = [
    { key: "sym", header: "Symbol", render: (r) => <span className="font-mono text-[#f19b65]">{r.symbol}</span> },
    { key: "side", header: "Side", render: (r) => <span>{r.side} × {r.quantity}</span> },
    {
      key: "dec",
      header: "Decision",
      render: (r) => (
        <Badge tone={r.decision.toUpperCase().includes("APPROV") ? "positive" : "negative"}>{r.decision}</Badge>
      ),
    },
    { key: "rsn", header: "Triggered Rules / Reasons", render: (r) => <span className="text-[#9c948c]">{r.reasons.join("; ") || "Passed"}</span> },
    { key: "ts", header: "Time", align: "right", render: (r) => <span>{formatTimestamp(r.timestamp)}</span> },
  ];

  const limitEntries = Object.entries(limitsQ.data ?? {}).filter(([, v]) => typeof v !== "object" || v === null);
  const exposureEntries = Object.entries(exposureQ.data ?? {}).filter(([, v]) => typeof v !== "object" || v === null);

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Risk Management & Limit Enforcement"
        subtitle="Account-bound pre-trade evaluator, configured risk thresholds, exposure checks & explainable decisions"
        action={<Badge tone="positive">{riskHealthQ.data?.paper_trading_only ? "Paper-Only Guarded" : "Status"}</Badge>}
      />

      {riskHealthQ.isError && <ErrorState message="Failed to query /api/v1/risk/health." />}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Risk Engine Version" value={riskHealthQ.data?.config_version ?? "—"} tone="cyan" loading={riskHealthQ.isLoading} />
        <MetricCard label="Live Execution" value={riskHealthQ.data?.live_trading_enabled ? "ENABLED" : "DISABLED"} tone="positive" icon={<ShieldCheck className="w-4 h-4" />} />
        <MetricCard label="Risk Evaluations" value={snapQ.data?.risk_evaluations ?? 0} numericValue={snapQ.data?.risk_evaluations} tone="accent" loading={snapQ.isLoading} />
        <MetricCard label="Rejections / Stale" value={`${snapQ.data?.risk_rejections ?? 0} / ${snapQ.data?.stale_price_rejections ?? 0}`} icon={<ShieldAlert className="w-4 h-4" />} loading={snapQ.isLoading} />
      </div>

      {!activeAccountId ? (
        <div className="terminal-panel p-6">
          <EmptyState
            kind="no_records"
            title="No Paper Account Configured for Risk Evaluation"
            description="Risk limits and pre-trade exposure checks require an initialized simulated paper portfolio. Default limits are not fabricated without an account."
            action={
              <NavLink
                to="/paper-trading"
                className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#e07b42] hover:bg-[#f08b52] text-xs font-semibold text-white transition-colors"
              >
                <span>Initialize Paper Account in Paper Trading</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </NavLink>
            }
          />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Interactive Evaluator */}
            <div className="lg:col-span-5 terminal-panel p-5 space-y-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
                Pre-Trade Risk Evaluator (POST /api/v1/risk/evaluate)
              </h3>
              <div className="space-y-3">
                <div>
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c] mb-1.5">
                    Paper Account
                  </label>
                  <select
                    value={activeAccountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    className="w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
                  >
                    {accounts.map((a) => (
                      <option key={a.account_id} value={a.account_id}>
                        {a.name} ({a.base_currency} {Number(a.cash_balance).toLocaleString()})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <Input label="Symbol" value={symbol} onChange={(e) => setSymbol(e.target.value)} />
                  <div>
                    <label className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c] mb-1.5">Side</label>
                    <select
                      value={side}
                      onChange={(e) => setSide(e.target.value as "BUY" | "SELL")}
                      className="w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
                    >
                      <option value="BUY">BUY</option>
                      <option value="SELL">SELL</option>
                    </select>
                  </div>
                  <Input label="Quantity" type="number" min={1} value={quantity} onChange={(e) => setQuantity(e.target.value)} />
                  <div>
                    <label htmlFor="risk-exchange" className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c] mb-1.5">Exchange</label>
                    <select
                      id="risk-exchange"
                      value={exchange}
                      onChange={(e) => setExchange(e.target.value)}
                      className="w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
                    >
                      {PAPER_EXCHANGES.map((x) => <option key={x} value={x}>{x}</option>)}
                    </select>
                  </div>
                </div>
                <Button onClick={() => evalMut.mutate()} disabled={evalMut.isPending} className="w-full">
                  {evalMut.isPending ? "Evaluating..." : "Run Pre-Trade Risk Check"}
                </Button>
              </div>
            </div>

            {/* Configured Limits & Exposure */}
            <div className="lg:col-span-7 terminal-panel p-5 space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
                    Configured Account Risk Limits
                  </h3>
                  {limitEntries.length === 0 ? (
                    <p className="text-xs text-[#7d766f]">Loading account risk limits...</p>
                  ) : (
                    <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-3 space-y-1.5 text-xs">
                      {limitEntries.map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2">
                          <span className="text-[#8c857e] font-mono text-[11px]">{k}</span>
                          <span className="text-[#f5f2ef] font-mono">{String(v)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
                    Current Portfolio Exposure
                  </h3>
                  {exposureEntries.length === 0 ? (
                    <p className="text-xs text-[#7d766f]">No open risk exposure recorded.</p>
                  ) : (
                    <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-3 space-y-1.5 text-xs">
                      {exposureEntries.map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2">
                          <span className="text-[#8c857e] font-mono text-[11px]">{k}</span>
                          <span className="text-[#2dd4bf] font-mono">{String(v)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {evalResult && (
                <div className="rounded-xl bg-[#0e0c0b] border border-[#e07b42]/30 p-3.5 text-xs space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-[#f19b65]">Latest Risk Decision Detail</span>
                    <Badge tone={String(evalResult.decision ?? (evalResult.approved ? "APPROVED" : "REJECTED")).includes("APPROV") ? "positive" : "negative"}>
                      {String(evalResult.decision ?? (evalResult.approved ? "APPROVED" : "REJECTED"))}
                    </Badge>
                  </div>
                  <pre className="text-[11px] font-mono text-[#d6cfc7] overflow-x-auto">
                    {JSON.stringify(evalResult, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          </div>

          <DataTable
            columns={histCols}
            rows={evalHistory}
            rowKey={(r) => r.id}
            emptyKind="no_records"
            emptyTitle="0 Interactive Evaluations Executed This Session"
            emptyDescription="Submit an order above to inspect explainable risk rule decisions."
          />
        </>
      )}
    </div>
  );
};
