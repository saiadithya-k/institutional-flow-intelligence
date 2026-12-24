import React from "react";
import { Maximize2, Search } from "lucide-react";
import { CustomSelect } from "./CustomSelect";
import {
  FlowCanvasMetric,
  FlowDataMode,
  FlowSideFilter,
  FlowSortField,
  FlowTimeframe,
} from "./types";

interface FlowWorkstationControlsProps {
  mode: FlowDataMode;
  totalAllCount: number;
  buyTotalCount: number;
  sellTotalCount: number;
  sideFilter: FlowSideFilter;
  onChangeSideFilter: (s: FlowSideFilter) => void;
  sectors: string[];
  sectorFilter: string;
  onChangeSectorFilter: (sec: string) => void;
  sortBy: FlowSortField;
  onChangeSortBy: (sort: FlowSortField) => void;
  query: string;
  onChangeQuery: (q: string) => void;
  metric: FlowCanvasMetric;
  onChangeMetric: (m: FlowCanvasMetric) => void;
  timeframe: FlowTimeframe;
  onChangeTimeframe: (tf: FlowTimeframe) => void;
  scaleLimit: number;
  onChangeScaleLimit: (limit: number) => void;
  onOpenFullscreen: () => void;
}

const METRIC_OPTIONS = [
  { value: "net_flow", label: "Net Flow", hint: "Buy - Sell" },
  { value: "buy_flow", label: "Buy Flow", hint: "Inflow Cr" },
  { value: "sell_flow", label: "Sell Flow", hint: "Outflow Cr" },
  { value: "flow_strength", label: "Strength", hint: "0–100" },
];

const SORT_OPTIONS = [
  { value: "agreement", label: "Inst. Agreement", hint: "MTF + Flow" },
  { value: "net_flow", label: "Flow Magnitude", hint: "₹ Cr" },
  { value: "strength", label: "Strength Score", hint: "0–100" },
  { value: "change_pct", label: "% Price Move" },
];

const ACTIVE_SAND_PILL =
  "bg-gradient-to-r from-[#e07b42] to-[#c25b23] text-[#fff8f0] font-semibold border border-[#f5a973]/35 shadow-[0_2px_10px_rgba(224,123,66,0.28)]";

export const FlowWorkstationControls: React.FC<FlowWorkstationControlsProps> = ({
  mode,
  totalAllCount,
  buyTotalCount,
  sellTotalCount,
  sideFilter,
  onChangeSideFilter,
  sectors,
  sectorFilter,
  onChangeSectorFilter,
  sortBy,
  onChangeSortBy,
  query,
  onChangeQuery,
  metric,
  onChangeMetric,
  timeframe,
  onChangeTimeframe,
  scaleLimit,
  onChangeScaleLimit,
  onOpenFullscreen,
}) => {
  const sectorOptions = sectors.map((sec) => ({
    value: sec,
    label: sec === "ALL" ? "All Sectors" : sec,
  }));

  return (
    <div
      data-testid="flow-external-controls"
      aria-label="Flow Graph Controls"
      className="flex flex-wrap items-center justify-center xl:justify-between gap-2 py-1"
    >
      {/* Left-Center Capsule Group: Side Filter | Metric Select | Timeframes | Top Scale */}
      <div className="flex flex-wrap items-center justify-center gap-2 text-[11px]">
        {/* 1. Side Filter Capsule */}
        <div className="inline-flex items-center rounded-full bg-[#15120f] p-1 border border-[#2a231c]">
          <button
            type="button"
            onClick={() => onChangeSideFilter("ALL")}
            className={`px-3 py-1 rounded-full transition-all duration-150 ${
              sideFilter === "ALL" ? ACTIVE_SAND_PILL : "text-[#c4b4a3] hover:text-[#fff4e6]"
            }`}
          >
            All ({totalAllCount})
          </button>
          <button
            type="button"
            onClick={() => onChangeSideFilter("BUY")}
            className={`px-3 py-1 rounded-full transition-all duration-150 ${
              sideFilter === "BUY" ? ACTIVE_SAND_PILL : "text-[#c4b4a3] hover:text-[#3ee08f]"
            }`}
          >
            Buy Build-Up ({buyTotalCount})
          </button>
          <button
            type="button"
            onClick={() => onChangeSideFilter("SELL")}
            className={`px-3 py-1 rounded-full transition-all duration-150 ${
              sideFilter === "SELL" ? ACTIVE_SAND_PILL : "text-[#c4b4a3] hover:text-[#f26b6b]"
            }`}
          >
            Sell Build-Up ({sellTotalCount})
          </button>
        </div>

        <span className="h-5 w-px bg-white/[0.1] hidden sm:inline-block" aria-hidden="true" />

        {/* 2. Metric Custom Dropdown Capsule */}
        <CustomSelect
          ariaLabel="Select flow metric"
          roundedFull
          value={metric}
          options={METRIC_OPTIONS}
          onChange={(v) => onChangeMetric(v as FlowCanvasMetric)}
        />

        <span className="h-5 w-px bg-white/[0.1] hidden sm:inline-block" aria-hidden="true" />

        {/* 3. Timeframe Capsule */}
        <div className="inline-flex items-center rounded-full bg-[#15120f] p-1 border border-[#2a231c] font-mono">
          {(["1m", "5m", "15m", "1h", "1d"] as const).map((tf) => (
            <button
              key={tf}
              type="button"
              onClick={() => onChangeTimeframe(tf)}
              className={`px-2.5 py-1 rounded-full transition-all duration-150 ${
                timeframe === tf ? ACTIVE_SAND_PILL : "text-[#c4b4a3] hover:text-[#fff4e6]"
              }`}
            >
              {tf}
            </button>
          ))}
        </div>

        {/* 4. Top-N Scale Capsule */}
        {mode === "preview" && (
          <div
            className="inline-flex items-center rounded-full bg-[#15120f] p-1 border border-[#2a231c] font-mono"
            aria-label="Scale Companies"
          >
            {[20, 25, 35, 50].map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => onChangeScaleLimit(n)}
                className={`px-2.5 py-1 rounded-full transition-all duration-150 ${
                  scaleLimit === n ? ACTIVE_SAND_PILL : "text-[#c4b4a3] hover:text-[#fff4e6]"
                }`}
              >
                Top {n}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right Capsule Group: Search Input + Sector + Sort + Fullscreen */}
      <div className="flex flex-wrap items-center justify-center gap-2 text-[11px]">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#9e8670] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={query}
            onChange={(e) => onChangeQuery(e.target.value)}
            placeholder="Search ticker..."
            aria-label="Filter stock blocks"
            className="h-8 w-36 pl-8 pr-3 rounded-full bg-[#15120f] border border-[#2a231c] text-[11px] text-[#fff4e6] placeholder:text-[#8d7965] focus:outline-none focus:border-[#f49d56]/55 transition-colors"
          />
        </div>

        <CustomSelect
          ariaLabel="Filter sector"
          roundedFull
          value={sectorFilter}
          options={sectorOptions}
          onChange={onChangeSectorFilter}
        />

        <CustomSelect
          ariaLabel="Sort stock blocks"
          roundedFull
          value={sortBy}
          options={SORT_OPTIONS}
          onChange={(v) => onChangeSortBy(v as FlowSortField)}
        />

        <button
          type="button"
          onClick={onOpenFullscreen}
          aria-label="Expand canvas fullscreen"
          title="Fullscreen Flow Canvas"
          className="h-8 px-3 rounded-full bg-[#15120f] hover:bg-[#1f1914] border border-[#2a231c] hover:border-[#f49d56]/45 text-[#e6d7c7] hover:text-[#fff4e6] flex items-center gap-1.5 text-[11px] transition-all"
        >
          <Maximize2 className="w-3.5 h-3.5 text-[#ffb56b]" />
          <span className="hidden 2xl:inline">Fullscreen</span>
        </button>
      </div>
    </div>
  );
};
