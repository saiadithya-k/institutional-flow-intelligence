import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FlaskConical, X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { useAuth } from "@/features/auth/AuthContext";
import { sentence } from "@/lib/labels";
import { apiRequest } from "@/services/apiClient";

type Kind = "STRATEGIES" | "PREDICTION" | "LEARNING_AGENT";
interface Coverage { exchange: string; symbol: string; timeframe: string; bars: number }
interface Brief { return_pct: number | null; sharpe: number | null; max_drawdown_pct: number; trades: number; win_rate: number | null; costs: number }
interface StrategyResult {
  key: string;
  name: string;
  description: string;
  status: "TESTED" | "NOT_TESTED" | "REJECTED";
  verdict?: "PASSED" | "FAILED" | "UNPROVEN" | "NO_TRADES" | "BENCHMARK";
  reasons: string[];
  full?: Brief;
  unseen?: Brief;
  return_without_costs_pct?: number;
  better_than_random?: number | null;
  regimes?: Array<{ regime: string; trades: number; pnl: number; win_rate: number | null }>;
  equity?: Array<{ t: string; v: number }>;
}
interface Detector {
  status: "TESTED" | "NOT_TESTED";
  reason?: string;
  signals?: number;
  horizons?: Array<{ bars_later: number; signals: number; correct_direction: number; range_low: number; range_high: number; false_positive_rate: number; average_move_pct: number; usual_move_pct: number }>;
  persistence?: number | null;
  median_delay_seconds?: number | null;
  conclusion?: string;
  false_positive_meaning?: string;
}
interface Run {
  run_id: string;
  kind: Kind;
  exchange: string;
  symbol: string;
  timeframe: string;
  created_at: string;
  data: { provider: string; bars: number; from: string; to: string; missing_bars_pct: number; is_synthetic: boolean; buying_share: string };
  result: Record<string, unknown>;
}

const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`);
const share = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(0)}%`);
const tone = (v: number | null | undefined) => (v === null || v === undefined || v === 0 ? "#b5ada5" : v > 0 ? "#3ee08f" : "#f26b6b");
const VERDICTS: Record<string, { text: string; color: string }> = {
  PASSED: { text: "Passed", color: "#3ee08f" },
  FAILED: { text: "Failed", color: "#f26b6b" },
  UNPROVEN: { text: "Unproven", color: "#fbbf24" },
  NO_TRADES: { text: "No trades", color: "#8c857e" },
  BENCHMARK: { text: "Benchmark", color: "#b5ada5" },
  NOT_TESTED: { text: "Not tested", color: "#8c857e" },
  REJECTED: { text: "Rejected", color: "#f26b6b" },
};

/** The strategy's value over time against buy and hold. The shaded part is the unseen data. */
const EquityChart: React.FC<{ strategy: StrategyResult; benchmark?: StrategyResult; splitAt: string }> = ({ strategy, benchmark, splitAt }) => {
  const lines = [benchmark, strategy].filter((s): s is StrategyResult => Boolean(s?.equity?.length));
  if (!strategy.equity?.length) return null;
  const all = lines.flatMap((l) => l.equity ?? []);
  const times = all.map((p) => Date.parse(p.t));
  const [t0, t1] = [Math.min(...times), Math.max(...times)];
  const [lo, hi] = [Math.min(...all.map((p) => p.v)), Math.max(...all.map((p) => p.v))];
  const x = (t: string) => ((Date.parse(t) - t0) / Math.max(1, t1 - t0)) * 1000;
  const y = (v: number) => 200 - ((v - lo) / Math.max(1, hi - lo)) * 190;
  return (
    <figure>
      <svg viewBox="0 0 1000 206" preserveAspectRatio="none" className="w-full h-[210px]" role="img" aria-label={`${strategy.name} compared with buy and hold`}>
        <rect x={x(splitAt)} y="0" width={1000 - x(splitAt)} height="206" fill="rgba(255,255,255,0.03)" />
        <line x1="0" x2="1000" y1={y(100000)} y2={y(100000)} stroke="rgba(255,255,255,0.14)" vectorEffect="non-scaling-stroke" />
        {lines.map((l) => (
          <polyline
            key={l.key}
            fill="none"
            stroke={l.key === strategy.key ? "#e07b42" : "#8c857e"}
            strokeWidth={l.key === strategy.key ? 2 : 1.25}
            vectorEffect="non-scaling-stroke"
            points={(l.equity ?? []).map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}
          />
        ))}
      </svg>
      <figcaption className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-[#9c948c]">
        <span className="inline-flex items-center gap-1.5"><span className="w-4 h-0.5 bg-[#e07b42]" />{strategy.name}</span>
        {benchmark && benchmark.key !== strategy.key && <span className="inline-flex items-center gap-1.5"><span className="w-4 h-0.5 bg-[#8c857e]" />Buy and hold</span>}
        <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 bg-white/[0.06] border border-white/[0.1]" />Newest 30%, kept apart as unseen data</span>
      </figcaption>
    </figure>
  );
};

const Reasons: React.FC<{ good: boolean; items: string[] }> = ({ good, items }) => (
  <ul className="space-y-1.5">
    {items.map((t) => (
      <li key={t} className="flex gap-2 text-[13px] text-[#d6cfc7] leading-relaxed">
        {good ? <Check className="w-3.5 h-3.5 mt-1 shrink-0 text-[#3ee08f]" /> : <X className="w-3.5 h-3.5 mt-1 shrink-0 text-[#f26b6b]" />}
        {t}
      </li>
    ))}
  </ul>
);

const Strategies: React.FC<{ run: Run }> = ({ run }) => {
  const result = run.result as unknown as { strategies: StrategyResult[]; split_at: string; costs: { fee_bps: number; slippage_bps: number; volume_limit_pct: number } };
  const [selected, setSelected] = useState<string | null>(null);
  const benchmark = result.strategies.find((s) => s.key === "buy_and_hold");
  const current = result.strategies.find((s) => s.key === selected) ?? result.strategies.find((s) => s.status === "TESTED" && s.key !== "buy_and_hold") ?? result.strategies[0];
  const verdict = VERDICTS[current.verdict ?? current.status];
  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
      <section aria-label="Strategies" className="xl:col-span-7 terminal-panel overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr className="text-[11px] text-[#8c857e] border-b border-white/[0.07]">
              <th className="py-2.5 pl-4 pr-3 font-medium">Strategy</th>
              <th className="py-2.5 px-3 font-medium">Result</th>
              <th className="py-2.5 px-3 font-medium text-right">Return</th>
              <th className="py-2.5 px-3 font-medium text-right">Unseen data</th>
              <th className="py-2.5 px-3 font-medium text-right">Worst drop</th>
              <th className="py-2.5 px-3 font-medium text-right">Trades</th>
              <th className="py-2.5 pl-3 pr-4 font-medium text-right" title="Share of random entries it did better than">Beat chance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.05]">
            {result.strategies.map((s) => {
              const v = VERDICTS[s.verdict ?? s.status];
              const active = s.key === current.key;
              return (
                <tr key={s.key} onClick={() => setSelected(s.key)} className={`cursor-pointer text-[13px] tabular-nums ${active ? "bg-[#e07b42]/[0.09]" : "hover:bg-white/[0.03]"}`}>
                  <td className={`py-2.5 pl-4 pr-3 border-l-2 ${active ? "border-[#e07b42]" : "border-transparent"}`}>
                    <button type="button" className="text-left text-[#f5f2ef] font-medium">{s.name}</button>
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap" style={{ color: v.color }}>{v.text}</td>
                  <td className="py-2.5 px-3 text-right" style={{ color: tone(s.full?.return_pct) }}>{pct(s.full?.return_pct)}</td>
                  <td className="py-2.5 px-3 text-right" style={{ color: tone(s.unseen?.return_pct) }}>{pct(s.unseen?.return_pct)}</td>
                  <td className="py-2.5 px-3 text-right text-[#b5ada5]">{s.full?.trades || s.full?.max_drawdown_pct ? `−${s.full.max_drawdown_pct.toFixed(1)}%` : "–"}</td>
                  <td className="py-2.5 px-3 text-right text-[#b5ada5]">{s.full?.trades ?? "–"}</td>
                  <td className="py-2.5 pl-3 pr-4 text-right text-[#b5ada5]">{share(s.better_than_random)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="px-4 py-3 text-[11px] text-[#8c857e] border-t border-white/[0.05]">
          Orders fill at the next bar's opening price, with {result.costs.fee_bps / 100}% fees and {result.costs.slippage_bps / 100}% slippage per side, and take at most {result.costs.volume_limit_pct}% of a bar's volume.
        </p>
      </section>

      <section aria-label={current.name} className="xl:col-span-5 terminal-panel p-5 space-y-5">
        <div>
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="text-base font-semibold text-[#f5f2ef]">{current.name}</h2>
            <span className="text-[13px] font-medium" style={{ color: verdict.color }}>{verdict.text}</span>
          </div>
          <p className="mt-1 text-xs text-[#9c948c] leading-relaxed">{current.description}</p>
        </div>
        <EquityChart strategy={current} benchmark={benchmark} splitAt={result.split_at} />
        <Reasons good={current.verdict === "PASSED" || current.verdict === "BENCHMARK"} items={current.reasons} />
        {current.regimes && current.regimes.length > 0 && (
          <div>
            <h3 className="text-xs font-semibold text-[#f5f2ef] mb-2">By market phase at entry</h3>
            <ul className="space-y-1 text-xs">
              {current.regimes.map((g) => (
                <li key={g.regime} className="flex justify-between gap-3 text-[#b5ada5] tabular-nums">
                  <span>{sentence(g.regime)}</span>
                  <span>
                    {g.trades} trades · {share(g.win_rate)} won · <span style={{ color: tone(g.pnl) }}>{g.pnl > 0 ? "+" : ""}{g.pnl.toFixed(0)}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  );
};

const DetectorResult: React.FC<{ run: Run }> = ({ run }) => {
  const d = (run.result as unknown as { detector: Detector }).detector;
  if (d.status === "NOT_TESTED") return <EmptyState kind="unverified" title="The IFI detector could not be tested here" description={d.reason ?? ""} />;
  return (
    <section aria-label="Detector accuracy" className="terminal-panel p-5 space-y-5">
      <p className="text-[15px] text-[#f5f2ef] leading-relaxed max-w-[75ch]">{d.conclusion}</p>
      <dl className="flex flex-wrap gap-x-10 gap-y-3 text-xs">
        {[["Strong signals tested", String(d.signals)], ["Followed by the same direction", share(d.persistence)], ["Typical delay", d.median_delay_seconds == null ? "–" : `${d.median_delay_seconds.toFixed(0)} s`]].map(([l, v]) => (
          <div key={l}><dt className="text-[#8c857e]">{l}</dt><dd className="text-base font-semibold tabular-nums text-[#f5f2ef]">{v}</dd></div>
        ))}
      </dl>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px] tabular-nums">
          <thead>
            <tr className="text-[11px] text-[#8c857e] border-b border-white/[0.07]">
              <th className="py-2 pr-3 font-medium">Bars later</th>
              <th className="py-2 px-3 font-medium min-w-[220px]">Right direction (likely range)</th>
              <th className="py-2 px-3 font-medium text-right">False positives</th>
              <th className="py-2 pl-3 font-medium text-right">Average move</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.05]">
            {d.horizons?.map((h) => (
              <tr key={h.bars_later}>
                <td className="py-2.5 pr-3 text-[#f5f2ef]">{h.bars_later}</td>
                <td className="py-2.5 px-3">
                  <div className="flex items-center gap-3">
                    <div className="relative flex-1 h-1.5 rounded-full bg-white/[0.06]">
                      <span className="absolute left-1/2 -top-1 h-3.5 w-px bg-white/30" title="Chance: 50%" />
                      <span className="absolute h-full rounded-full bg-[#e07b42]/45" style={{ left: `${100 * h.range_low}%`, width: `${100 * (h.range_high - h.range_low)}%` }} />
                      <span className="absolute -top-0.5 h-2.5 w-1 rounded-sm bg-[#e07b42]" style={{ left: `${100 * h.correct_direction}%` }} />
                    </div>
                    <span className="text-[#f5f2ef] w-10 text-right">{share(h.correct_direction)}</span>
                  </div>
                </td>
                <td className="py-2.5 px-3 text-right text-[#b5ada5]">{share(h.false_positive_rate)}</td>
                <td className="py-2.5 pl-3 text-right" style={{ color: tone(h.average_move_pct) }}>{pct(h.average_move_pct, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-[#8c857e]">The line in the middle is chance (50%). False positive: {d.false_positive_meaning}</p>
    </section>
  );
};

const Experiment: React.FC<{ run: Run }> = ({ run }) => {
  const r = run.result as unknown as {
    useful: boolean; verdict: string; reasons: string[]; method: string;
    accuracy?: number; accuracy_low?: number; accuracy_high?: number; simple_accuracy?: number; trading_return_pct?: number; buy_and_hold_return_pct: number; tested_predictions?: number;
    forecast?: { chance_of_rise: number; after_bars: number; from: string } | null;
    middle_return_pct?: number; worst_return_pct?: number; best_return_pct?: number; training_runs?: number; runs_that_beat_both?: number;
  };
  const figures: Array<[string, string]> =
    run.kind === "PREDICTION"
      ? [
          ["Right predictions", `${(100 * (r.accuracy ?? 0)).toFixed(1)}%`],
          ["Likely range", `${(100 * (r.accuracy_low ?? 0)).toFixed(0)}–${(100 * (r.accuracy_high ?? 0)).toFixed(0)}%`],
          ["Simple guessing", `${(100 * (r.simple_accuracy ?? 0)).toFixed(1)}%`],
          ["Return after costs", pct(r.trading_return_pct)],
          ["Buy and hold", pct(r.buy_and_hold_return_pct)],
        ]
      : [
          ["Middle result", pct(r.middle_return_pct)],
          ["Worst to best", `${pct(r.worst_return_pct)} to ${pct(r.best_return_pct)}`],
          ["Buy and hold", pct(r.buy_and_hold_return_pct)],
          ["Runs that beat cash and holding", `${r.runs_that_beat_both} of ${r.training_runs}`],
        ];
  return (
    <section aria-label="Experiment result" className="terminal-panel p-5 md:p-6 space-y-5">
      <div>
        <p className="text-xs text-[#fbbf24]">Experiment. It never places an order, not even on paper.</p>
        <h2 className="mt-1.5 text-xl font-semibold tracking-tight" style={{ color: r.useful ? "#3ee08f" : "#f5f2ef" }}>{r.verdict}</h2>
      </div>
      <Reasons good={r.useful} items={r.reasons} />
      <dl className="flex flex-wrap gap-x-10 gap-y-3 text-xs pt-4 border-t border-white/[0.07]">
        {figures.map(([l, v]) => (
          <div key={l}><dt className="text-[#8c857e]">{l}</dt><dd className="text-base font-semibold tabular-nums text-[#f5f2ef]">{v}</dd></div>
        ))}
      </dl>
      {run.kind === "PREDICTION" && (
        <p className="text-[13px] text-[#d6cfc7]">
          {r.forecast
            ? `Model estimate: ${(100 * r.forecast.chance_of_rise).toFixed(0)}% chance that the price is higher ${r.forecast.after_bars} bars after ${new Date(r.forecast.from).toLocaleString()}.`
            : "No forecast is shown, because the model did not prove itself."}
        </p>
      )}
      <p className="text-[11px] text-[#8c857e]">{r.method}</p>
    </section>
  );
};

type Tab = "STRATEGIES" | "DETECTOR" | "PREDICTION" | "LEARNING_AGENT";

export const ValidationPage: React.FC = () => {
  const qc = useQueryClient();
  const { hasPermission, user } = useAuth();
  const canRun = !user || hasPermission("backtesting.create");
  const [tab, setTab] = useState<Tab>("STRATEGIES");
  const kind: Kind = tab === "DETECTOR" ? "STRATEGIES" : tab;
  const [choice, setChoice] = useState<string | null>(null);

  const coverage = useQuery({
    queryKey: ["research", "coverage"],
    queryFn: ({ signal }) => apiRequest<{ items: Coverage[] }>("/research/coverage", { signal }),
  });
  const runs = useQuery({
    queryKey: ["research", "runs", kind],
    queryFn: ({ signal }) => apiRequest<{ items: Run[] }>(`/research/runs?kind=${kind}&limit=30`, { signal }),
  });
  const options = coverage.data?.items ?? [];
  const keyOf = (c: { exchange: string; symbol: string; timeframe: string }) => `${c.exchange}|${c.symbol}|${c.timeframe}`;
  const preferred = options.find((o) => o.timeframe === "1h") ?? options[0];
  const key = choice ?? (preferred ? keyOf(preferred) : "");
  const run = useMemo(() => runs.data?.items.find((r) => keyOf(r) === key) ?? null, [runs.data, key]);

  const start = useMutation({
    mutationFn: () => {
      const [exchange, symbol, timeframe] = key.split("|");
      return apiRequest<Run>("/research/runs", { method: "POST", body: { kind, exchange, symbol, timeframe } });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["research", "runs"] }),
  });

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#f5f2ef]">Validation Lab</h1>
          <p className="text-[13px] text-[#9c948c] mt-0.5">Checks whether a strategy or signal really worked, or was only lucky.</p>
        </div>
        {options.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 min-w-0 max-w-full">
            <select
              aria-label="Stock and timeframe"
              value={key}
              onChange={(e) => setChoice(e.target.value)}
              className="h-9 px-3 min-w-0 flex-1 rounded-xl bg-[#141210] border border-white/[0.1] text-[13px] text-[#f5f2ef] focus:outline-none focus:border-[#e07b42]"
            >
              {options.map((o) => (
                <option key={keyOf(o)} value={keyOf(o)}>{o.symbol} · {o.timeframe} · {o.bars.toLocaleString()} bars</option>
              ))}
            </select>
            <Button disabled={!canRun || start.isPending} onClick={() => start.mutate()} title={canRun ? undefined : "Your role can view results but not start tests."}>
              <FlaskConical className="w-4 h-4" />
              {start.isPending ? "Testing" : "Run test"}
            </Button>
          </div>
        )}
      </header>

      <Tabs
        activeTab={tab}
        onChange={(id) => setTab(id as Tab)}
        tabs={[
          { id: "STRATEGIES", label: "Strategies" },
          { id: "DETECTOR", label: "IFI detector" },
          { id: "PREDICTION", label: "Prediction (experiment)" },
          { id: "LEARNING_AGENT", label: "Learning agent (experiment)" },
        ]}
      />

      {start.isError && <ErrorState title="The test did not run" message={(start.error as Error).message} />}
      {(coverage.isError || runs.isError) && <ErrorState title="The lab could not be loaded" message={((coverage.error ?? runs.error) as Error).message} />}
      {coverage.isLoading || runs.isLoading ? (
        <LoadingSkeleton lines={6} />
      ) : coverage.isError || runs.isError ? null : options.length === 0 ? (
        <EmptyState
          kind="zero"
          title="There is no stored price history yet"
          description="A test needs at least 120 candles. Switch on Binance candles, or load history for a stock, and it appears here."
        />
      ) : !run ? (
        <EmptyState title="Not tested yet" description="Choose a stock and press Run test. It takes a few seconds." />
      ) : (
        <>
          <p className="text-xs text-[#9c948c]">
            {run.data.bars.toLocaleString()} bars from {run.data.provider}, {new Date(run.data.from).toLocaleDateString()} to {new Date(run.data.to).toLocaleDateString()}. Tested {new Date(run.created_at).toLocaleString()}.
            {run.data.missing_bars_pct > 1 && <span className="text-[#fbbf24]"> {run.data.missing_bars_pct.toFixed(1)}% of the bars are missing.</span>}
            {run.data.is_synthetic && <span className="text-[#fbbf24]"> This is synthetic test data, not market history.</span>}
          </p>
          {tab === "STRATEGIES" ? <Strategies key={run.run_id} run={run} /> : tab === "DETECTOR" ? <DetectorResult run={run} /> : <Experiment run={run} />}
        </>
      )}
    </div>
  );
};

export default ValidationPage;
