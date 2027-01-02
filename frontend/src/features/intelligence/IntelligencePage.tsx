import React, { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ExternalLink, Flag, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { ageText, secondsSince, sentence } from "@/lib/labels";
import { apiRequest } from "@/services/apiClient";

type Stance = "FAVOURABLE" | "NEUTRAL" | "UNFAVOURABLE" | "NO_OPINION";
type Verdict = "FAVOURABLE" | "MIXED" | "UNFAVOURABLE" | "NOT_ENOUGH_EVIDENCE";

interface Point {
  text: string;
  effect: number;
  max_effect: number;
  kind: "REPORTED" | "MEASURED" | "INFERRED";
  source: string;
  as_of: string | null;
  url: string | null;
}
interface Finding {
  role: string;
  title: string;
  stance: Stance;
  score: number | null;
  confidence: number;
  points: Point[];
  missing: string[];
  red_flags: string[];
}
interface Report {
  report_id: string;
  symbol: string;
  exchange: string;
  name: string | null;
  sector: string | null;
  verdict: Verdict;
  score: number | null;
  confidence: number;
  coverage: number;
  summary: string;
  specialists: Finding[];
  conflicts: Array<{ favourable: string; unfavourable: string; explanation: string }>;
  dissent: string | null;
  red_flags: string[];
  missing: string[];
  key_metrics: Record<string, number>;
  thesis_change: { previous_at: string; previous_verdict: Verdict; previous_score: number | null; changes: string[] } | null;
  narrative: { text: string | null; model: string | null; note: string } | null;
  rules_version: string;
  created_at: string;
  checked_at: string;
  notice: string;
}
interface Row {
  instrument_key: string;
  symbol: string;
  exchange: string;
  report: (Pick<Report, "name" | "sector" | "verdict" | "score" | "confidence" | "red_flags"> & { checked_at: string }) | null;
}
interface HistoryItem {
  report_id: string;
  verdict: Verdict;
  score: number | null;
  changes: string[];
  created_at: string;
}

const VERDICT: Record<Verdict, { text: string; color: string }> = {
  FAVOURABLE: { text: "Favourable", color: "#3ee08f" },
  MIXED: { text: "Mixed", color: "#fbbf24" },
  UNFAVOURABLE: { text: "Unfavourable", color: "#f26b6b" },
  NOT_ENOUGH_EVIDENCE: { text: "Not enough evidence", color: "#9c948c" },
};
const STANCE_COLOR: Record<Stance, string> = {
  FAVOURABLE: "#3ee08f",
  NEUTRAL: "#fbbf24",
  UNFAVOURABLE: "#f26b6b",
  NO_OPINION: "#7d766f",
};
const METRICS: Array<[string, string, (v: number) => string]> = [
  ["PE_RATIO", "Price / earnings", (v) => `${v.toFixed(1)}×`],
  ["EV_TO_EBITDA", "EV / EBITDA", (v) => `${v.toFixed(1)}×`],
  ["FCF_YIELD", "Free cash flow yield", (v) => `${v.toFixed(1)}%`],
  ["REVENUE_GROWTH", "Revenue growth", (v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`],
  ["OPERATING_PROFIT_MARGIN", "Operating margin", (v) => `${v.toFixed(1)}%`],
  ["ROIC", "Return on capital", (v) => `${v.toFixed(1)}%`],
  ["DEBT_TO_EQUITY", "Debt / equity", (v) => v.toFixed(2)],
  ["CFO_TO_PAT", "Cash flow / profit", (v) => v.toFixed(2)],
];

/** A score from -100 to 100 on a line with zero in the middle. */
const ScoreLine: React.FC<{ score: number | null; confidence?: number }> = ({ score, confidence = 100 }) => (
  <div className="relative h-1.5 rounded-full bg-white/[0.06]" role="img" aria-label={score === null ? "No score" : `Score ${score.toFixed(0)} from minus 100 to 100`}>
    <span className="absolute left-1/2 -top-[3px] h-3 w-px bg-white/25" />
    {score !== null && (
      <span
        className="absolute h-full rounded-full transition-all duration-500"
        style={{
          left: `${score >= 0 ? 50 : 50 + score / 2}%`,
          width: `${Math.max(1, Math.abs(score) / 2)}%`,
          background: score >= 0 ? "#3ee08f" : "#f26b6b",
          opacity: 0.35 + 0.65 * (confidence / 100),
        }}
      />
    )}
  </div>
);

const Specialist: React.FC<{ finding: Finding }> = ({ finding: f }) => {
  const [open, setOpen] = useState(false);
  const silent = f.stance === "NO_OPINION";
  return (
    <li className="border-b border-white/[0.06] last:border-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="w-full grid grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[190px_minmax(0,1fr)_120px_20px] items-center gap-x-4 gap-y-2 px-5 py-3 text-left hover:bg-white/[0.025] transition-colors"
      >
        <span className={`text-[13px] font-medium ${silent ? "text-[#8c857e]" : "text-[#f5f2ef]"}`}>{f.title}</span>
        <span className="hidden md:block">
          {silent ? <span className="text-xs text-[#8c857e] line-clamp-1">{f.missing[0]}</span> : <ScoreLine score={f.score} confidence={f.confidence} />}
        </span>
        <span className="text-xs text-right md:text-left" style={{ color: STANCE_COLOR[f.stance] }}>
          {silent ? "No opinion" : sentence(f.stance)}
        </span>
        <ChevronDown className={`hidden md:block w-4 h-4 text-[#7d766f] transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="px-5 pb-4 space-y-3">
          <ul className="space-y-2">
            {f.points.map((p) => (
              <li key={p.text} className="flex gap-3 text-[13px] leading-relaxed">
                <span
                  className="mt-[7px] w-1.5 h-1.5 rounded-full shrink-0"
                  style={{ background: p.effect > 0.05 ? "#3ee08f" : p.effect < -0.05 ? "#f26b6b" : "#8c857e" }}
                />
                <span className="text-[#e5dfd9]">
                  {p.text}{" "}
                  <span className="text-[11px] text-[#8c857e]">
                    {sentence(p.kind)} · {p.source}
                    {p.as_of ? ` · ${p.as_of}` : ""}
                    {p.url && (
                      <a href={p.url} target="_blank" rel="noreferrer" className="ml-1.5 inline-flex items-center gap-0.5 text-[#f19b65] hover:underline">
                        Source <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </span>
                </span>
              </li>
            ))}
          </ul>
          {f.missing.length > 0 && <p className="text-xs text-[#9c948c] leading-relaxed">Not covered: {f.missing.join(" · ")}</p>}
          {!silent && <p className="text-[11px] text-[#8c857e]">Confidence {f.confidence.toFixed(0)}%</p>}
        </div>
      )}
    </li>
  );
};

export const IntelligencePage: React.FC = () => {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const stocks = useQuery({
    queryKey: ["intelligence", "stocks"],
    queryFn: ({ signal }) => apiRequest<{ items: Row[] }>("/intelligence/stocks", { signal }),
  });
  const rows = stocks.data?.items ?? [];
  const selected = params.get("stock") ?? rows[0]?.instrument_key ?? null;
  const [exchange, symbol] = (selected ?? ":").split(":");
  const path = `/intelligence/stocks/${encodeURIComponent(exchange)}/${encodeURIComponent(symbol)}`;

  const report = useQuery({
    queryKey: ["intelligence", "report", selected],
    queryFn: ({ signal }) => apiRequest<{ report: Report | null }>(path, { signal }),
    enabled: Boolean(selected),
  });
  const history = useQuery({
    queryKey: ["intelligence", "history", selected],
    queryFn: ({ signal }) => apiRequest<{ items: HistoryItem[] }>(`${path}/history`, { signal }),
    enabled: Boolean(selected),
  });
  const evaluate = useMutation({
    mutationFn: (localAi: boolean) => apiRequest<{ report: Report }>(`${path}/evaluate?use_local_ai=${localAi}`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["intelligence"] }),
  });
  const r = report.data?.report ?? null;
  const metrics = r ? METRICS.filter(([key]) => key in r.key_metrics) : [];

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-[#f5f2ef]">Stock Intelligence</h1>
        <p className="text-[13px] text-[#9c948c] mt-0.5">
          Nine specialists judge the stored evidence. A Jury weighs them and shows where they disagree.
        </p>
      </header>

      {stocks.isError && <ErrorState title="Stock intelligence could not be loaded" message={(stocks.error as Error).message} />}
      {stocks.isLoading ? (
        <LoadingSkeleton lines={5} />
      ) : rows.length === 0 && !params.get("stock") ? (
        <EmptyState
          kind="zero"
          title="Your watchlist is empty"
          description="Add stocks on the Institutional Activity page. Each one gets its own Jury here."
          action={<Link to="/surveillance" className="text-xs font-medium text-[#f19b65] hover:underline">Open the watchlist</Link>}
        />
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-[260px_minmax(0,1fr)] gap-5 items-start">
          <nav aria-label="Watchlist stocks" className="terminal-panel overflow-hidden">
            <ul className="max-h-[260px] xl:max-h-[calc(100dvh-260px)] overflow-y-auto divide-y divide-white/[0.05]">
              {rows.map((s) => {
                const active = s.instrument_key === selected;
                return (
                  <li key={s.instrument_key}>
                    <button
                      type="button"
                      aria-current={active}
                      onClick={() => setParams({ stock: s.instrument_key }, { replace: true })}
                      className={`w-full px-4 py-2.5 text-left border-l-2 transition-colors ${active ? "border-[#e07b42] bg-[#e07b42]/[0.09]" : "border-transparent hover:bg-white/[0.03]"}`}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span className="text-[13px] font-semibold text-[#f5f2ef]">{s.symbol}</span>
                        {s.report && s.report.red_flags.length > 0 && <Flag className="w-3 h-3 text-[#f26b6b]" aria-label="Red flag" />}
                      </span>
                      <span className="block text-[11px]" style={{ color: s.report ? VERDICT[s.report.verdict].color : "#8c857e" }}>
                        {s.report ? VERDICT[s.report.verdict].text : "Not judged yet"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>

          <div className="space-y-5 min-w-0">
            {evaluate.isError && <ErrorState title="The report was not made" message={(evaluate.error as Error).message} />}
            {report.isError ? (
              <ErrorState title="This stock could not be opened" message={(report.error as Error).message} />
            ) : report.isLoading ? (
              <LoadingSkeleton lines={6} />
            ) : !r ? (
              <EmptyState
                title={`${symbol} has not been judged yet`}
                description="Watchlist stocks are judged once a day. You can also start it now; it takes a moment."
                action={<Button size="sm" disabled={evaluate.isPending} onClick={() => evaluate.mutate(false)}>{evaluate.isPending ? "Judging" : "Judge now"}</Button>}
              />
            ) : (
              <>
                <section aria-label="Jury verdict" className="terminal-panel p-5 md:p-6">
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div>
                      <p className="text-[13px] text-[#9c948c]">
                        <span className="font-semibold text-[#f5f2ef]">{r.symbol}</span> {r.name ?? r.exchange}
                        {r.sector ? ` · ${r.sector}` : ""}
                      </p>
                      <p className="mt-2 text-3xl font-semibold tracking-tight" style={{ color: VERDICT[r.verdict].color }}>
                        {VERDICT[r.verdict].text}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button size="sm" variant="secondary" disabled={evaluate.isPending} onClick={() => evaluate.mutate(true)}>
                        Add AI summary
                      </Button>
                      <Button size="sm" disabled={evaluate.isPending} onClick={() => evaluate.mutate(false)}>
                        <RefreshCw className={`w-3.5 h-3.5 ${evaluate.isPending ? "animate-spin" : ""}`} />
                        {evaluate.isPending ? "Judging" : "Judge again"}
                      </Button>
                    </div>
                  </div>
                  <div className="mt-5 grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_auto] gap-x-10 gap-y-4 items-center">
                    <ScoreLine score={r.score} confidence={r.confidence} />
                    <dl className="flex gap-7 text-xs">
                      {[
                        ["Score", r.score === null ? "–" : `${r.score > 0 ? "+" : ""}${r.score.toFixed(0)}`],
                        ["Confidence", `${r.confidence.toFixed(0)}%`],
                        ["Evidence covered", `${r.coverage.toFixed(0)}%`],
                      ].map(([label, value]) => (
                        <div key={label}>
                          <dt className="text-[#8c857e]">{label}</dt>
                          <dd className="text-base font-semibold tabular-nums text-[#f5f2ef]">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                  <p className="mt-4 text-[13px] text-[#d6cfc7] leading-relaxed max-w-[75ch]">{r.summary}</p>
                  {r.narrative && (
                    <div className="mt-4 pl-4 border-l-2 border-[#2dd4bf]/40 max-w-[75ch]">
                      {r.narrative.text && <p className="text-[13px] text-[#e5dfd9] leading-relaxed">{r.narrative.text}</p>}
                      <p className="mt-1 text-[11px] text-[#8c857e]">{r.narrative.note}</p>
                    </div>
                  )}
                  {r.red_flags.length > 0 && (
                    <ul className="mt-4 space-y-1.5">
                      {r.red_flags.map((f) => (
                        <li key={f} className="flex items-center gap-2 text-[13px] text-[#f7a3a3]">
                          <Flag className="w-3.5 h-3.5 shrink-0" /> {f}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                {metrics.length > 0 && (
                  <dl className="grid grid-cols-2 md:grid-cols-4 gap-px rounded-xl overflow-hidden bg-white/[0.07] border border-white/[0.07]">
                    {metrics.map(([key, label, show]) => (
                      <div key={key} className="bg-[#12100e] px-4 py-3">
                        <dt className="text-[11px] text-[#8c857e]">{label}</dt>
                        <dd className="mt-0.5 text-[15px] font-semibold tabular-nums text-[#f5f2ef]">{show(r.key_metrics[key])}</dd>
                      </div>
                    ))}
                    {metrics.length % 4 !== 0 && <div className="hidden md:block bg-[#12100e]" style={{ gridColumn: `span ${4 - (metrics.length % 4)}` }} />}
                  </dl>
                )}

                <section aria-label="Specialists" className="terminal-panel overflow-hidden">
                  <h2 className="px-5 pt-4 pb-2 text-sm font-semibold text-[#f5f2ef]">What each specialist found</h2>
                  <ul>
                    {r.specialists.map((f) => (
                      <Specialist key={f.role} finding={f} />
                    ))}
                  </ul>
                </section>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
                  <section aria-label="Disagreement" className="terminal-panel p-5 space-y-3">
                    <h2 className="text-sm font-semibold text-[#f5f2ef]">Where they disagree</h2>
                    {r.conflicts.length === 0 && !r.dissent ? (
                      <p className="text-[13px] text-[#9c948c]">No strong disagreement.</p>
                    ) : (
                      <>
                        {r.dissent && <p className="text-[13px] text-[#e5dfd9] leading-relaxed">{r.dissent}</p>}
                        {r.conflicts.map((c) => (
                          <p key={c.explanation} className="text-[13px] text-[#b5ada5] leading-relaxed pt-3 border-t border-white/[0.06]">
                            {c.explanation}
                          </p>
                        ))}
                      </>
                    )}
                  </section>
                  <section aria-label="History" className="terminal-panel p-5 space-y-3">
                    <h2 className="text-sm font-semibold text-[#f5f2ef]">How the view changed</h2>
                    <ol className="space-y-3">
                      {(history.data?.items ?? []).slice(0, 8).map((h) => (
                        <li key={h.report_id} className="grid grid-cols-[84px_minmax(0,1fr)] gap-3 text-[13px]">
                          <time className="text-xs text-[#8c857e] pt-0.5">{new Date(h.created_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "2-digit" })}</time>
                          <div>
                            <span style={{ color: VERDICT[h.verdict].color }}>{VERDICT[h.verdict].text}</span>
                            {h.score !== null && <span className="text-[#8c857e] tabular-nums"> {h.score > 0 ? "+" : ""}{h.score.toFixed(0)}</span>}
                            {h.changes.map((c) => (
                              <p key={c} className="text-xs text-[#b5ada5]">{c}</p>
                            ))}
                          </div>
                        </li>
                      ))}
                    </ol>
                  </section>
                </div>
                <p className="text-[11px] text-[#8c857e]">
                  Checked {ageText(secondsSince(r.checked_at))}. {r.notice}
                </p>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default IntelligencePage;
