import React from "react";
import { FlowWorkstationDataset } from "./types";

interface MarketContextPanelProps {
  dataset: FlowWorkstationDataset;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  compactFooter?: boolean;
  sectionMode?: "all" | "sidebar" | "sector_only";
}

export const MarketContextPanel: React.FC<MarketContextPanelProps> = ({
  dataset,
  selectedSymbol,
  onSelectSymbol,
  compactFooter = false,
  sectionMode = "all",
}) => {
  const topBuys = dataset.stocks.filter((s) => s.side === "BUY").slice(0, 5);
  const topSells = dataset.stocks.filter((s) => s.side === "SELL").slice(0, 5);
  const maxSectorAbs = Math.max(...dataset.sectors.map((s) => Math.abs(s.netFlowCr ?? 0)), 1);

  const showIndicesOnly = sectionMode === "all" || sectionMode === "sidebar";
  const showInstitutional = sectionMode === "all";
  const showSectors = sectionMode === "all" || sectionMode === "sector_only";

  return (
    <div className={compactFooter ? "grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs" : "space-y-3 text-xs"}>
      {/* 1. Market Context Indices */}
      {showIndicesOnly && (
      <section className="rounded-xl bg-[#100f0e] border border-[#251f1a] hover:border-[#e07b42]/30 transition-colors overflow-hidden animate-panel-enter">
        <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-[#221c17]">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-[#8c857e]">Market Context</h3>
          <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-[#e07b42]/15 border border-[#e07b42]/25 text-[#f19b65]">
            {dataset.mode === "preview" ? "FIXTURE" : "SYNCED"}
          </span>
        </div>
        <div className="divide-y divide-white/[0.05]">
          {dataset.indices.map((idx) => (
            <div
              key={idx.symbol}
              className="flex items-center justify-between gap-2 px-3.5 py-2 transition-colors hover:bg-white/[0.02]"
            >
              <span className="font-semibold text-[#f5f2ef] text-[11px] truncate">{idx.symbol}</span>
              {idx.lastPrice !== null ? (
                <div className="text-right font-mono tabular-nums shrink-0 leading-tight">
                  <span className="text-[#f5f2ef] text-[11px] block">{idx.lastPrice.toLocaleString()}</span>
                  <span className={`text-[10px] block ${(idx.changePct ?? 0) >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"}`}>
                    {idx.changePct !== null ? `${idx.changePct >= 0 ? "+" : ""}${idx.changePct}%` : "—"}
                  </span>
                </div>
              ) : (
                <span className="text-[10px] text-[#7d766f] shrink-0">No Index Feed</span>
              )}
            </div>
          ))}
        </div>
      </section>
      )}

      {/* 2. Institutional Flow Summary (FII / DII) */}
      {showInstitutional && (
      <section className="rounded-xl bg-[#100f0e] border border-[#251f1a] hover:border-[#e07b42]/30 transition-colors overflow-hidden animate-panel-enter">
        <div className="px-3.5 py-2.5 border-b border-[#221c17]">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-[#8c857e]">
            Institutional Categories
          </h3>
        </div>
        <div className="divide-y divide-white/[0.05]">
          {dataset.participants.map((p) => (
            <div
              key={p.category}
              className="flex items-center justify-between gap-2 px-3.5 py-2 transition-colors hover:bg-white/[0.02]"
            >
              <div className="flex items-baseline gap-2">
                <span className="font-semibold text-[#f5f2ef] text-[11px]">{p.category}</span>
                <span className="text-[9px] text-[#7d766f]">{p.period}</span>
              </div>
              {p.netCr !== null ? (
                <span
                  className={`font-mono font-semibold tabular-nums text-[11px] ${
                    p.netCr >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"
                  }`}
                >
                  {p.netCr >= 0 ? "+" : ""}₹{p.netCr.toLocaleString()} Cr
                </span>
              ) : (
                <span className="text-[10px] text-[#7d766f] text-right">Awaiting Feed</span>
              )}
            </div>
          ))}
        </div>
      </section>
      )}

      {/* 3. Top Buy Flow (Hidden when compact footer or sidebar mode) */}
      {!compactFooter && sectionMode === "all" && (
      <section className="flow-shaped-panel p-3.5 space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-[#3ee08f]">Top Buy Flow</h3>
          <span className="text-[10px] font-mono text-[#7d766f]">{topBuys.length}</span>
        </div>
        {topBuys.length === 0 ? (
          <p className="text-[11px] text-[#7d766f] py-1">0 equities</p>
        ) : (
          <div className="space-y-1">
            {topBuys.map((s) => (
              <button
                key={s.symbol}
                type="button"
                onClick={() => onSelectSymbol(s.symbol)}
                className={`w-full flex items-center justify-between px-3 py-1.5 rounded-xl text-[11px] transition-all duration-200 ${
                  selectedSymbol === s.symbol
                    ? "bg-gradient-to-r from-emerald-500/20 to-teal-500/5 border border-[#3ee08f]/45 text-[#f5f2ef] shadow-[0_4px_14px_-6px_rgba(62,224,143,0.4)]"
                    : "bg-white/[0.025] hover:bg-white/[0.05] border border-transparent text-[#d6cfc7]"
                }`}
              >
                <span className="font-semibold">{s.symbol}</span>
                <span className="font-mono tabular-nums text-[#3ee08f]">
                  {s.changePct !== null ? `+${s.changePct.toFixed(2)}%` : `${s.flowStrength.toFixed(0)}`}
                </span>
              </button>
            ))}
          </div>
        )}
      </section>
      )}

      {/* 4. Top Sell Flow */}
      {!compactFooter && sectionMode === "all" && (
      <section className="flow-shaped-panel p-3.5 space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-[#f26b6b]">Top Sell Flow</h3>
          <span className="text-[10px] font-mono text-[#7d766f]">{topSells.length}</span>
        </div>
        {topSells.length === 0 ? (
          <p className="text-[11px] text-[#7d766f] py-1">0 equities</p>
        ) : (
          <div className="space-y-1">
            {topSells.map((s) => (
              <button
                key={s.symbol}
                type="button"
                onClick={() => onSelectSymbol(s.symbol)}
                className={`w-full flex items-center justify-between px-3 py-1.5 rounded-xl text-[11px] transition-all duration-200 ${
                  selectedSymbol === s.symbol
                    ? "bg-gradient-to-r from-rose-500/20 to-[#e07b42]/5 border border-[#f26b6b]/45 text-[#f5f2ef] shadow-[0_4px_14px_-6px_rgba(242,107,107,0.4)]"
                    : "bg-white/[0.025] hover:bg-white/[0.05] border border-transparent text-[#d6cfc7]"
                }`}
              >
                <span className="font-semibold">{s.symbol}</span>
                <span className="font-mono tabular-nums text-[#f26b6b]">
                  {s.changePct !== null ? `${s.changePct.toFixed(2)}%` : `${s.flowStrength.toFixed(0)}`}
                </span>
              </button>
            ))}
          </div>
        )}
      </section>
      )}

      {/* 5. Sector Flow (NET) */}
      {showSectors && (
      <section className={`rounded-xl bg-[#100f0e] border border-[#251f1a] hover:border-[#e07b42]/30 transition-colors p-3.5 space-y-2.5 animate-panel-enter ${compactFooter ? "sm:col-span-2" : ""}`}>
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-[#8c857e]">Sector Flow (Net)</h3>
        {dataset.sectors.length === 0 ? (
          <p className="text-[11px] text-[#7d766f] py-1">0 sectors</p>
        ) : (
          <div className="space-y-2.5">
            {dataset.sectors.slice(0, 6).map((sec) => {
              const netVal = sec.netFlowCr ?? sec.buyStrength - sec.sellStrength;
              const isPos = netVal >= 0;
              const pct = Math.min(100, Math.max(8, (Math.abs(netVal) / maxSectorAbs) * 100));
              return (
                <div key={sec.sector} className="space-y-1">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-[#d6cfc7] font-medium truncate">{sec.sector}</span>
                    <span className={`font-mono tabular-nums ${isPos ? "text-[#3ee08f]" : "text-[#f26b6b]"}`}>
                      {sec.netFlowCr !== null ? `${isPos ? "+" : ""}${sec.netFlowCr.toFixed(0)} Cr` : `${netVal.toFixed(1)}`}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                    <div
                      className="h-full rounded-full flow-shimmer-track transition-all duration-500"
                      style={{
                        width: `${pct}%`,
                        background: isPos
                          ? "linear-gradient(90deg, #0d9488 0%, #10b981 55%, #3ee08f 100%)"
                          : "linear-gradient(90deg, #e07b42 0%, #e11d48 55%, #f26b6b 100%)",
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
      )}
    </div>
  );
};
