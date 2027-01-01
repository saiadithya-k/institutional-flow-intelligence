import React from "react";
import { DynamicMetricValue } from "@/lib/motion";
import { FlowWorkstationDataset } from "./types";

const DARK_SAND_SURFACE =
  "bg-gradient-to-br from-[#221912] via-[#15110e] to-[#0e0c0a] border border-[#e07b42]/20 shadow-[inset_0_1px_0_rgba(241,155,101,0.06),0_12px_26px_-16px_rgba(0,0,0,0.9)]";
const DARK_EMERALD_SURFACE =
  "bg-gradient-to-br from-[#102018] via-[#0e1511] to-[#0b0e0c] border border-[#3ee08f]/20 shadow-[inset_0_1px_0_rgba(62,224,143,0.06),0_12px_26px_-16px_rgba(0,0,0,0.9)]";
const DARK_CORAL_SURFACE =
  "bg-gradient-to-br from-[#231311] via-[#160f0e] to-[#0e0b0a] border border-[#f26b6b]/20 shadow-[inset_0_1px_0_rgba(242,107,107,0.06),0_12px_26px_-16px_rgba(0,0,0,0.9)]";

export const FlowKpiStrip: React.FC<{ dataset: FlowWorkstationDataset }> = ({ dataset }) => {
  const buyPct = dataset.flowBalanceBuyPct;
  const sellPct = buyPct !== null ? Number((100 - buyPct).toFixed(1)) : null;

  // Build-up needs open interest, which live data does not have, so live mode counts strong scores instead.
  const isLive = dataset.mode === "live";
  const strong = (side: "BUY" | "SELL") => dataset.stocks.filter((s) => s.side === side && s.flowStrength >= 50).length;
  const longCount = isLive ? strong("BUY") : dataset.longBuildCount;
  const shortCount = isLive ? strong("SELL") : dataset.shortBuildCount;

  const netLabel =
    dataset.netFlowCr === null
      ? "No data"
      : dataset.netFlowCr > 0
      ? "Positive"
      : dataset.netFlowCr < 0
      ? "Negative"
      : "Neutral";

  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2.5 animate-panel-enter">
      {/* 1. Market Status — Dark Obsidian Warm Sand Card */}
      <div className={`rounded-2xl px-3 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#e07b42]/45 ${DARK_SAND_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#a89380] text-center">Market Status</span>
        <div className="my-1 flex items-center justify-center">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold tracking-wide whitespace-nowrap border ${
              dataset.marketStatusLabel === "OFFLINE"
                ? "bg-[#f26b6b]/15 border-[#f26b6b]/35 text-[#f58585]"
                : "bg-[#e07b42]/20 border-[#e07b42]/40 text-[#f5a973]"
            }`}
          >
            <span className="relative inline-flex h-1.5 w-1.5 items-center justify-center">
              {dataset.marketStatusLabel !== "OFFLINE" && (
                <span className="absolute inset-0 rounded-full bg-[#e07b42] animate-status-ping" />
              )}
              <span
                className={`relative h-1.5 w-1.5 rounded-full ${
                  dataset.marketStatusLabel === "OFFLINE" ? "bg-[#f26b6b]" : "bg-[#f5a973]"
                }`}
              />
            </span>
            {dataset.marketStatusLabel}
          </span>
        </div>
        <span className="text-[10.5px] font-mono text-[#8c7a69] text-center truncate">
          {Number.isNaN(Date.parse(dataset.observationTime))
            ? dataset.observationTime
            : new Date(dataset.observationTime).toLocaleTimeString()}
        </span>
      </div>

      {/* 2. Profit / Buy Flow — Dark Emerald Sand */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#3ee08f]/40 ${DARK_EMERALD_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#7fb597]">Buying pressure</span>
        <div className="flex items-center justify-between gap-1.5 my-0.5">
          <span className="text-2xl font-bold text-[#3ee08f] tabular-nums leading-none">
            <DynamicMetricValue value={dataset.profitCount} numericValue={dataset.profitCount} />
          </span>
          <span className="px-2 py-0.5 rounded-full bg-[#3ee08f]/15 text-[#4de69c] text-[10px] font-semibold font-mono tabular-nums">
            {buyPct !== null ? `↑ ${buyPct}%` : "—"}
          </span>
        </div>
        <span className="text-[10.5px] font-mono text-[#8aa395]">
          {dataset.buyFlowCr !== null ? `₹${dataset.buyFlowCr.toLocaleString()} Cr` : "No money value"}
        </span>
      </div>

      {/* 3. Loss / Sell Flow — Dark Sunset Coral */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#f26b6b]/40 ${DARK_CORAL_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#c28a84]">Selling pressure</span>
        <div className="flex items-center justify-between gap-1.5 my-0.5">
          <span className="text-2xl font-bold text-[#f26b6b] tabular-nums leading-none">
            <DynamicMetricValue value={dataset.lossCount} numericValue={dataset.lossCount} />
          </span>
          <span className="px-2 py-0.5 rounded-full bg-[#f26b6b]/15 text-[#f58585] text-[10px] font-semibold font-mono tabular-nums">
            {sellPct !== null ? `↓ ${sellPct}%` : "—"}
          </span>
        </div>
        <span className="text-[10.5px] font-mono text-[#a38581]">
          {dataset.sellFlowCr !== null ? `₹${dataset.sellFlowCr.toLocaleString()} Cr` : "No money value"}
        </span>
      </div>

      {/* 4. Net Flow — Dark Obsidian Warm Sand */}
      <div className={`rounded-2xl px-3 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#e07b42]/45 ${DARK_SAND_SURFACE}`}>
        <div className="flex items-center justify-between gap-1">
          <span className="text-[10.5px] font-medium text-[#a89380]">Net Flow</span>
          <span className="px-1.5 py-0.5 rounded-full bg-[#e07b42]/20 border border-[#e07b42]/35 text-[#f5a973] text-[9px] font-semibold shrink-0 leading-none">
            {netLabel}
          </span>
        </div>
        <span
          className={`text-[15px] 2xl:text-[17px] font-bold tabular-nums font-mono whitespace-nowrap my-0.5 ${
            dataset.netFlowCr === null
              ? "text-[#e6d7c7]"
              : dataset.netFlowCr >= 0
              ? "text-[#3ee08f]"
              : "text-[#f26b6b]"
          }`}
        >
          {dataset.netFlowCr !== null
            ? `${dataset.netFlowCr >= 0 ? "+" : ""}₹${dataset.netFlowCr.toLocaleString()} Cr`
            : "–"}
        </span>
        <span className="text-[10.5px] text-[#8c7a69] truncate">
          {dataset.netFlowCr === null
            ? "Needs money values"
            : dataset.netFlowCr > 0
            ? "Net Accumulation"
            : dataset.netFlowCr < 0
            ? "Net Distribution"
            : "Balanced"}
        </span>
      </div>

      {/* 5. Total Scrips — Dark Obsidian Warm Sand */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#e07b42]/45 ${DARK_SAND_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#a89380]">Total Scrips</span>
        <span className="text-2xl font-bold text-[#f7efe6] tabular-nums leading-none my-0.5">
          <DynamicMetricValue value={dataset.totalScrips} numericValue={dataset.totalScrips} />
        </span>
        <span className="text-[10.5px] text-[#8c7a69] tabular-nums">
          ({dataset.profitCount} Buy • {dataset.lossCount} Sell)
        </span>
      </div>

      {/* 6. Long Build-Up — Dark Emerald Sand */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#3ee08f]/40 ${DARK_EMERALD_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#7fb597]">{isLive ? "Strong buying" : "Long Build-Up"}</span>
        <span className="text-2xl font-bold text-[#3ee08f] tabular-nums leading-none my-0.5">
          <DynamicMetricValue value={longCount} numericValue={longCount} />
        </span>
        <span className="text-[10.5px] text-[#8aa395]">{isLive ? "Score 50 or more" : "Buy Bias"}</span>
      </div>

      {/* 7. Short Build-Up — Dark Sunset Coral */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#f26b6b]/40 ${DARK_CORAL_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#c28a84]">{isLive ? "Strong selling" : "Short Build-Up"}</span>
        <span className="text-2xl font-bold text-[#f26b6b] tabular-nums leading-none my-0.5">
          <DynamicMetricValue value={shortCount} numericValue={shortCount} />
        </span>
        <span className="text-[10.5px] text-[#a38581]">{isLive ? "Score 50 or more" : "Sell Bias"}</span>
      </div>

      {/* 8. Flow Balance Spectrum — Dark Obsidian Warm Sand */}
      <div className={`rounded-2xl px-3.5 py-2.5 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:border-[#e07b42]/45 ${DARK_SAND_SURFACE}`}>
        <span className="text-[10.5px] font-medium text-[#a89380]">Flow Balance</span>
        <div className="h-2.5 w-full rounded-full bg-[#241b14] border border-[#33271e] overflow-hidden flex my-1.5">
          <div
            className="h-full bg-gradient-to-r from-[#10b981] to-[#3ee08f] transition-all duration-500"
            style={{ width: `${buyPct ?? 0}%` }}
          />
          <div
            className="h-full bg-gradient-to-r from-[#f26b6b] to-[#e07b42] transition-all duration-500"
            style={{ width: `${sellPct ?? 0}%` }}
          />
        </div>
        <div className="flex justify-between text-[10.5px] font-mono font-semibold tabular-nums">
          <span className="text-[#3ee08f]">{buyPct !== null ? `${buyPct}%` : "—"}</span>
          <span className="text-[#f26b6b]">{sellPct !== null ? `${sellPct}%` : "—"}</span>
        </div>
      </div>
    </div>
  );
};
