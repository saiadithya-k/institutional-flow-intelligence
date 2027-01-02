import React from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { useAuth } from "@/features/auth/AuthContext";
import { directionColor, directionText, PressureBar } from "@/features/surveillance/EvidenceView";
import { SurveillanceIncident, SurveillanceStockState } from "@/features/surveillance/types";
import { sentence } from "@/lib/labels";
import { apiRequest } from "@/services/apiClient";

interface JudgedStock {
  instrument_key: string;
  symbol: string;
  report: { verdict: string; score: number | null; red_flags: string[] } | null;
}

const VERDICT_COLOR: Record<string, string> = { FAVOURABLE: "#3ee08f", UNFAVOURABLE: "#f26b6b", MIXED: "#fbbf24" };

const Panel: React.FC<{ title: string; to: string; link: string; children: React.ReactNode }> = ({ title, to, link, children }) => (
  <section aria-label={title} className="terminal-panel p-5 min-w-0">
    <div className="flex items-center justify-between gap-3 mb-3">
      <h2 className="text-sm font-semibold text-[#f5f2ef]">{title}</h2>
      <Link to={to} className="text-xs text-[#f19b65] hover:underline flex items-center gap-1 whitespace-nowrap">
        {link} <ArrowRight className="w-3 h-3" />
      </Link>
    </div>
    {children}
  </section>
);

/** What changed in the watchlist: unusual activity first, then what the Jury thinks of each stock. */
export const TodayPanel: React.FC = () => {
  const { hasPermission } = useAuth();
  const canSee = hasPermission("flow.read");
  const canJudge = hasPermission("fundamentals.read");
  const options = { refetchInterval: 20_000, retry: 1 };
  const stocksQ = useQuery({
    queryKey: ["surveillance", "universe"],
    queryFn: ({ signal }) => apiRequest<{ items?: SurveillanceStockState[] }>("/surveillance/universe?page_size=200", { signal }),
    enabled: canSee,
    ...options,
  });
  const incidentsQ = useQuery({
    queryKey: ["surveillance", "incidents"],
    queryFn: ({ signal }) => apiRequest<{ items?: SurveillanceIncident[] }>("/surveillance/incidents", { signal }),
    enabled: canSee,
    ...options,
  });
  const juryQ = useQuery({
    queryKey: ["intelligence", "stocks"],
    queryFn: ({ signal }) => apiRequest<{ items?: JudgedStock[] }>("/intelligence/stocks", { signal }),
    enabled: canJudge,
    retry: 1,
  });

  const incidentByKey = new Map((incidentsQ.data?.items ?? []).map((i) => [i.instrument_key, i]));
  const strength = (s: SurveillanceStockState) =>
    Math.max(s.buying_score, s.selling_score) + (incidentByKey.has(s.instrument_key) ? 100 : 0);
  const stocks = [...(stocksQ.data?.items ?? [])]
    .filter((s) => s.direction !== "UNKNOWN")
    .sort((a, b) => strength(b) - strength(a))
    .slice(0, 5);
  const judged = (juryQ.data?.items ?? [])
    .filter((s) => s.report && s.report.verdict !== "NOT_ENOUGH_EVIDENCE")
    .sort((a, b) => Math.abs(b.report?.score ?? 0) - Math.abs(a.report?.score ?? 0))
    .slice(0, 5);

  if (!canSee && !canJudge) return null;
  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {canSee && (
        <div className="lg:col-span-7">
          <Panel title="Activity in your watchlist" to="/surveillance" link="See the evidence">
            {stocksQ.isLoading ? (
              <LoadingSkeleton lines={3} />
            ) : stocksQ.isError ? (
              <p className="text-[13px] text-[#f26b6b]">Watchlist activity could not be loaded.</p>
            ) : stocks.length === 0 ? (
              <p className="text-[13px] text-[#9c948c]">
                {stocksQ.data?.items?.length ? "No trade data has arrived for your watchlist yet." : "Your watchlist is empty."}
              </p>
            ) : (
              <ul className="divide-y divide-white/[0.05]">
                {stocks.map((s) => {
                  const incident = incidentByKey.get(s.instrument_key);
                  const side = incident?.direction ?? s.direction;
                  return (
                    <li key={s.instrument_key} className="grid grid-cols-[76px_minmax(40px,1fr)_auto] items-center gap-3 sm:gap-4 py-2.5 text-[13px]">
                      <span className="font-semibold text-[#f5f2ef] truncate">{s.symbol}</span>
                      <PressureBar buying={s.buying_score} selling={s.selling_score} />
                      <span className="text-right sm:w-36" style={{ color: incident ? directionColor(side) : "#8c857e" }}>
                        {incident ? `${directionText(side)}, ${sentence(incident.lifecycle_state).toLowerCase()}` : "Quiet"}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </Panel>
        </div>
      )}
      {canJudge && (
        <div className="lg:col-span-5">
          <Panel title="Jury verdicts" to="/intelligence" link="Open stocks">
            {juryQ.isLoading ? (
              <LoadingSkeleton lines={3} />
            ) : juryQ.isError ? (
              <p className="text-[13px] text-[#f26b6b]">Verdicts could not be loaded.</p>
            ) : judged.length === 0 ? (
              <p className="text-[13px] text-[#9c948c]">No watchlist stock has enough evidence for a verdict yet.</p>
            ) : (
              <ul className="divide-y divide-white/[0.05]">
                {judged.map(({ instrument_key, symbol, report }) => (
                  <li key={instrument_key} className="flex items-center justify-between gap-3 py-2.5 text-[13px]">
                    <span className="font-semibold text-[#f5f2ef]">{symbol}</span>
                    <span className="text-[#9c948c] truncate flex-1 text-right">
                      {report?.red_flags.length ? `${report.red_flags.length} red ${report.red_flags.length === 1 ? "flag" : "flags"}` : ""}
                    </span>
                    <span style={{ color: VERDICT_COLOR[report?.verdict ?? ""] ?? "#d6cfc7" }}>{sentence(report?.verdict)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      )}
    </div>
  );
};
