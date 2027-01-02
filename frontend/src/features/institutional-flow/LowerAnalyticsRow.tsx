import React from "react";
import { ArrowRight, CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { FlowWorkstationDataset } from "./types";

interface LowerAnalyticsRowProps {
  dataset: FlowWorkstationDataset;
  onSelectSymbol: (symbol: string) => void;
}

export const LowerAnalyticsRow: React.FC<LowerAnalyticsRowProps & { stacked?: boolean }> = ({
  dataset,
  onSelectSymbol,
  stacked = false,
}) => {
  const navigate = useNavigate();
  const { gateChecks } = dataset;

  return (
    <section
      aria-label="Institutional Lower Analytics"
      className={stacked ? "flex flex-col gap-3" : "grid grid-cols-1 xl:grid-cols-12 gap-3"}
    >
      {/* 1. Options Flow & Institutional Activity */}
      <div className={`${stacked ? "" : "xl:col-span-5 "}flow-shaped-panel p-4 flex flex-col justify-between`}>
        <div className="flex items-center justify-between gap-2 mb-2.5">
          <h3 className="text-xs font-semibold text-[#f5f2ef]">Options Flow & Block Prints</h3>
          <span className="px-2.5 py-0.5 rounded-full bg-white/[0.04] border border-white/[0.08] text-[9px] font-mono text-[#f19b65]">
            {dataset.mode === "preview" ? "ILLUSTRATIVE" : "LIVE FEED"}
          </span>
        </div>

        {dataset.optionsFlow.length === 0 ? (
          <div className="flex-1 flex items-center justify-center bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.05] rounded-2xl p-3.5 text-[11px]">
            <p className="font-medium text-[#7d766f]">Options Chain Flow Unavailable</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[10px] font-mono">
              <thead>
                <tr className="text-[#7d766f] border-b border-white/[0.07] text-left">
                  <th className="py-1.5 pr-2 font-medium">Time</th>
                  <th className="py-1.5 pr-2 font-medium">Ticker</th>
                  <th className="py-1.5 pr-2 font-medium">Type</th>
                  <th className="py-1.5 pr-2 font-medium text-right">Strike</th>
                  <th className="py-1.5 pr-2 font-medium text-right">OI Δ%</th>
                  <th className="py-1.5 font-medium text-right">Premium</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.04]">
                {dataset.optionsFlow.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => onSelectSymbol(row.ticker)}
                    className="hover:bg-white/[0.04] cursor-pointer transition-colors"
                  >
                    <td className="py-1.5 pr-2 text-[#7d766f] tabular-nums">{row.time}</td>
                    <td className="py-1.5 pr-2 font-semibold text-[#f5f2ef]">{row.ticker}</td>
                    <td className="py-1.5 pr-2">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[9px] ${
                          row.direction === "BUY"
                            ? "bg-emerald-500/15 text-[#3ee08f]"
                            : row.direction === "SELL"
                            ? "bg-rose-500/15 text-[#f26b6b]"
                            : "bg-white/[0.05] text-[#8c857e]"
                        }`}
                      >
                        {row.contractType}
                      </span>
                    </td>
                    <td className="py-1.5 pr-2 text-right text-[#f5f2ef] tabular-nums">
                      {row.strike !== null ? row.strike.toLocaleString() : "—"}
                    </td>
                    <td
                      className={`py-1.5 pr-2 text-right tabular-nums ${
                        row.oiChangePct === null
                          ? "text-[#7d766f]"
                          : row.oiChangePct >= 0
                          ? "text-[#3ee08f]"
                          : "text-[#f26b6b]"
                      }`}
                    >
                      {row.oiChangePct !== null ? `${row.oiChangePct >= 0 ? "+" : ""}${row.oiChangePct.toFixed(1)}%` : "—"}
                    </td>
                    <td className="py-1.5 text-right text-[#d6cfc7] tabular-nums">
                      {row.premiumCr !== null ? `₹${row.premiumCr.toFixed(1)} Cr` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 2. Five-Penalty / M2.3.4 Readiness Gates */}
      <div className={`${stacked ? "" : "xl:col-span-4 "}flow-shaped-panel p-4 flex flex-col justify-between gap-2.5`}>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-semibold text-[#f5f2ef]">Five-Penalty Model & Gates</h3>
          <div className="text-right font-mono">
            <span className="text-[10px] text-[#7d766f] mr-1">Score:</span>
            <span className="text-sm font-semibold text-[#3ee08f] tabular-nums">
              {gateChecks.overallScore !== null ? `${gateChecks.overallScore} / 100` : "Awaiting"}
            </span>
          </div>
        </div>

        <div className="h-2.5 rounded-full bg-white/[0.05] overflow-hidden">
          <div
            className="h-full rounded-full flow-shimmer-track transition-all duration-500"
            style={{
              width: `${gateChecks.overallScore !== null ? Math.min(100, Math.max(4, gateChecks.overallScore)) : 0}%`,
              background: "linear-gradient(90deg, #0d9488 0%, #3ee08f 48%, #f19b65 82%, #e07b42 100%)",
            }}
          />
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-5 xl:grid-cols-3 gap-1.5">
          {gateChecks.items.map((gate) => (
            <div
              key={gate.id}
              title={gate.detail}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-full bg-white/[0.03] border border-white/[0.07] text-[10px] hover:border-white/[0.14] transition-colors"
            >
              {gate.status === "PASS" ? (
                <CheckCircle2 className="w-3 h-3 text-[#3ee08f] shrink-0" />
              ) : gate.status === "FAIL" ? (
                <XCircle className="w-3 h-3 text-[#f26b6b] shrink-0" />
              ) : (
                <ShieldAlert className="w-3 h-3 text-[#e07b42] shrink-0" />
              )}
              <span className="text-[#d6cfc7] truncate">{gate.label}</span>
            </div>
          ))}
        </div>
      </div>

      {/* 3. Live Flow Signals */}
      <div className={`${stacked ? "" : "xl:col-span-3 "}flow-shaped-panel p-4 flex flex-col justify-between`}>
        <div className="flex items-center justify-between gap-2 mb-2.5">
          <h3 className="text-xs font-semibold text-[#f5f2ef]">Live Flow Signals</h3>
          <button
            type="button"
            onClick={() => navigate("/surveillance?view=alerts")}
            className="inline-flex items-center gap-1 text-[10px] font-medium text-[#f19b65] hover:underline"
          >
            View All <ArrowRight className="w-3 h-3" />
          </button>
        </div>

        {dataset.signals.length === 0 ? (
          <div className="flex-1 flex items-center justify-center bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.05] rounded-2xl p-3.5 text-[11px]">
            <p className="font-medium text-[#7d766f]">0 Active Flow Signals</p>
          </div>
        ) : (
          <div className="space-y-1.5">
            {dataset.signals.slice(0, 5).map((sig) => (
              <button
                key={sig.id}
                type="button"
                onClick={() => onSelectSymbol(sig.symbol)}
                className="w-full flex items-center justify-between gap-2 px-3 py-1.5 rounded-xl bg-white/[0.025] hover:bg-white/[0.055] border border-white/[0.06] text-left transition-all"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span
                    className={`h-2 w-2 rounded-full shrink-0 ${
                      sig.direction === "BUY"
                        ? "bg-[#3ee08f]"
                        : sig.direction === "SELL"
                        ? "bg-[#f26b6b]"
                        : "bg-[#e07b42]"
                    }`}
                  />
                  <span className="text-[10px] font-mono text-[#7d766f] shrink-0">{sig.time}</span>
                  <span className="text-[11px] font-semibold text-[#f5f2ef] truncate">{sig.symbol}</span>
                </div>
                <span
                  className={`text-[10px] font-medium truncate ${
                    sig.direction === "BUY"
                      ? "text-[#3ee08f]"
                      : sig.direction === "SELL"
                      ? "text-[#f26b6b]"
                      : "text-[#f19b65]"
                  }`}
                >
                  {sig.signalType}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
};
