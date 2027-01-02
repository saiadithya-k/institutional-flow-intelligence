import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowRight, BellOff, CheckCheck } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { sentence } from "@/lib/labels";
import {
  directionColor,
  directionText,
  EvidenceDetailView,
  LifecycleSteps,
  PressureBar,
  SourceTag,
  TimeframeStrip,
} from "./EvidenceView";
import { AlertHistoryEntry, AlertLifecycleState, SurveillanceIncident, SurveillanceStockState } from "./types";

type Order = "activity" | "symbol";

interface Props {
  stocks: SurveillanceStockState[];
  incidents: SurveillanceIncident[];
  loading: boolean;
  selectedKey: string | null;
  onSelect: (key: string) => void;
  fetchHistory: (alertId: string) => Promise<AlertHistoryEntry[]>;
  onAction: (args: { alertId: string; action: "acknowledge" | "dismiss" }) => Promise<unknown>;
}

const RANK: Record<AlertLifecycleState, number> = { ACTIVE: 5, CONFIRMED: 4, VALIDATING: 3, DETECTED: 2, RESOLVED: 1, DISMISSED: 0 };

const StatePill: React.FC<{ incident?: SurveillanceIncident }> = ({ incident }) => {
  if (!incident) return <span className="text-xs text-[#7d766f]">Quiet</span>;
  const strong = incident.lifecycle_state === "ACTIVE" || incident.lifecycle_state === "CONFIRMED";
  return (
    <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${strong ? "text-[#f19b65]" : "text-[#d6cfc7]"}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${strong ? "bg-[#e07b42]" : "border border-[#e07b42]"}`} />
      {sentence(incident.lifecycle_state)}
    </span>
  );
};

/** The watchlist with live pressure on the left, and the evidence for the selected stock on the right. */
export const ActivityMonitor: React.FC<Props> = ({
  stocks,
  incidents,
  loading,
  selectedKey,
  onSelect,
  fetchHistory,
  onAction,
}) => {
  const [order, setOrder] = useState<Order>("activity");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const incidentByKey = useMemo(() => {
    const m = new Map<string, SurveillanceIncident>();
    for (const i of incidents) {
      const known = m.get(i.instrument_key);
      if (!known || RANK[i.lifecycle_state] > RANK[known.lifecycle_state]) m.set(i.instrument_key, i);
    }
    return m;
  }, [incidents]);

  const rows = useMemo(() => {
    const strength = (s: SurveillanceStockState) =>
      (RANK[incidentByKey.get(s.instrument_key)?.lifecycle_state ?? "DISMISSED"] ?? 0) * 1000 + Math.max(s.buying_score, s.selling_score);
    return [...stocks].sort((a, b) =>
      order === "symbol" ? a.symbol.localeCompare(b.symbol) : strength(b) - strength(a) || a.symbol.localeCompare(b.symbol)
    );
  }, [stocks, incidentByKey, order]);

  const stock = rows.find((s) => s.instrument_key === selectedKey) ?? rows[0];
  const strength = stock ? Math.max(stock.buying_score, stock.selling_score) : 0;
  const strong = strength >= 50 && (stock?.direction === "BUY" || stock?.direction === "SELL");
  const incident = stock ? incidentByKey.get(stock.instrument_key) : undefined;
  const leadAlert = incident?.alert_ids[0];
  const historyQuery = useQuery({
    queryKey: ["surveillance", "history", leadAlert, incident?.lifecycle_state],
    queryFn: () => fetchHistory(leadAlert as string),
    enabled: Boolean(leadAlert),
  });

  const act = async (action: "acknowledge" | "dismiss") => {
    if (!incident) return;
    setBusy(true);
    setActionError(null);
    try {
      for (const alertId of incident.alert_ids) await onAction({ alertId, action });
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "The change was not saved.");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="terminal-panel p-5">
        <LoadingSkeleton lines={6} />
      </div>
    );
  }
  if (!stock) {
    return (
      <EmptyState
        kind="zero"
        title="Your watchlist is empty"
        description="Only stocks on your watchlist are monitored. Add one below to start."
      />
    );
  }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
      <section aria-label="Watchlist activity" className="xl:col-span-7 terminal-panel overflow-hidden">
        <header className="px-4 py-3 flex items-center justify-between gap-3 border-b border-white/[0.07]">
          <h2 className="text-sm font-semibold text-[#f5f2ef]">Watchlist activity</h2>
          <div className="flex items-center gap-1 text-xs" role="group" aria-label="Sort">
            {(["activity", "symbol"] as Order[]).map((o) => (
              <button
                key={o}
                type="button"
                aria-pressed={order === o}
                onClick={() => setOrder(o)}
                className={`px-2.5 py-1 rounded-lg transition-colors ${order === o ? "bg-white/[0.07] text-[#f5f2ef]" : "text-[#8c857e] hover:text-[#f5f2ef]"}`}
              >
                {o === "activity" ? "Most active" : "A to Z"}
              </button>
            ))}
          </div>
        </header>
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="text-[11px] text-[#8c857e] border-b border-white/[0.05]">
                <th className="py-2 pl-4 pr-3 font-medium">Stock</th>
                <th className="py-2 px-3 font-medium min-w-[170px]">Selling and buying strength</th>
                <th className="py-2 px-3 font-medium">Timeframes</th>
                <th className="py-2 px-3 font-medium">Alert</th>
                <th className="py-2 pl-3 pr-4 font-medium">Data</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05]">
              {rows.map((s) => {
                const active = s.instrument_key === stock.instrument_key;
                const pattern =
                  Math.max(s.buying_score, s.selling_score) >= 50
                    ? s.evidence?.patterns.find((p) => p.direction === s.direction)
                    : undefined;
                return (
                  <tr
                    key={s.instrument_key}
                    onClick={() => onSelect(s.instrument_key)}
                    className={`cursor-pointer ${active ? "bg-[#e07b42]/[0.09]" : "hover:bg-white/[0.03]"}`}
                  >
                    <td className={`py-2.5 pl-4 pr-3 border-l-2 ${active ? "border-[#e07b42]" : "border-transparent"}`}>
                      <button type="button" className="text-left" aria-label={`Show evidence for ${s.symbol}`}>
                        <span className="block text-[13px] font-semibold text-[#f5f2ef]">{s.symbol}</span>
                        <span className="block text-[11px] text-[#8c857e]">{s.exchange}</span>
                      </button>
                    </td>
                    <td className="py-2.5 px-3">
                      <PressureBar buying={s.buying_score} selling={s.selling_score} />
                      <span className="mt-1 flex justify-between text-[11px] font-mono tabular-nums text-[#8c857e]">
                        <span>{s.direction === "UNKNOWN" ? "" : s.selling_score.toFixed(0)}</span>
                        <span className="font-sans truncate px-2 text-[#b5ada5]">{pattern?.label ?? ""}</span>
                        <span>{s.direction === "UNKNOWN" ? "" : s.buying_score.toFixed(0)}</span>
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <TimeframeStrip items={s.timeframe_confirmations} />
                    </td>
                    <td className="py-2.5 px-3">
                      <StatePill incident={incidentByKey.get(s.instrument_key)} />
                    </td>
                    <td className="py-2.5 pl-3 pr-4">
                      <SourceTag kind={s.provenance_kind} evidence={s.evidence} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-label={`Evidence for ${stock.symbol}`} className="xl:col-span-5 terminal-panel p-5 space-y-5">
        <header className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-[#f5f2ef] leading-tight">
              {stock.symbol} <span className="text-xs font-normal text-[#8c857e]">{stock.exchange}</span>
            </h2>
            <p className="text-[13px] mt-1" style={{ color: strong ? directionColor(stock.direction) : "#9c948c" }}>
              {strong
                ? `${directionText(stock.direction)} pressure ${strength.toFixed(0)}, confidence ${stock.evidence_confidence.toFixed(0)}%`
                : stock.direction === "UNKNOWN"
                  ? "No trade data"
                  : "No clear buying or selling pressure"}
            </p>
          </div>
          <SourceTag kind={stock.provenance_kind} evidence={stock.evidence} />
        </header>

        {incident && <LifecycleSteps state={incident.lifecycle_state} history={historyQuery.data} />}

        {stock.evidence && stock.evidence.patterns.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Patterns">
            {stock.evidence.patterns.map((p) => (
              <li
                key={`${p.pattern}-${p.direction}`}
                className="px-2.5 py-1 rounded-lg bg-white/[0.04] border border-white/[0.08] text-xs text-[#e5dfd9]"
              >
                <span
                  className="inline-block w-1.5 h-1.5 mr-1.5 rounded-full align-middle"
                  style={{ background: directionColor(p.direction) }}
                />
                {p.label} <span className="text-[#8c857e]">{p.confidence.toFixed(0)}%</span>
              </li>
            ))}
          </ul>
        )}

        {stock.timeframe_confirmations.length > 0 && <TimeframeStrip items={stock.timeframe_confirmations} labels />}

        <EvidenceDetailView evidence={stock.evidence} flagged={Boolean(incident)} />

        <footer className="flex flex-wrap items-center gap-2 pt-4 border-t border-white/[0.07]">
          {incident && (
            <>
              <Button size="sm" disabled={busy} onClick={() => void act("acknowledge")}>
                <CheckCheck className="w-3.5 h-3.5" />
                Acknowledge
              </Button>
              <Button size="sm" variant="secondary" disabled={busy} onClick={() => void act("dismiss")}>
                <BellOff className="w-3.5 h-3.5" />
                Dismiss alert
              </Button>
            </>
          )}
          <Link
            to={`/intelligence?stock=${encodeURIComponent(stock.instrument_key)}`}
            className="ml-auto inline-flex items-center gap-1.5 text-xs font-medium text-[#f19b65] hover:text-[#ffb98a]"
          >
            Company intelligence <ArrowRight className="w-3.5 h-3.5" />
          </Link>
          {actionError && <p className="w-full text-xs text-[#f26b6b]">{actionError}</p>}
        </footer>
      </section>
    </div>
  );
};
