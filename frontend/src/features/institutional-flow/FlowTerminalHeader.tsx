import React from "react";
import { CustomSelect } from "./CustomSelect";
import { FlowDataMode } from "./types";

export type FlowSubView = "canvas" | "blocks" | "activity" | "penalty" | "leaderboards" | "signals";

interface FlowTerminalHeaderProps {
  activeView: FlowSubView;
  onChangeView: (view: FlowSubView) => void;
  mode: FlowDataMode;
  onToggleMode: (mode: FlowDataMode) => void;
  selectedMarket: string;
  onChangeMarket: (mkt: string) => void;
  selectedExchange: string;
  onChangeExchange: (ex: string) => void;
  statusLabel: string;
  apiLatencyMs: number | null;
}

const MARKET_OPTIONS = [
  { value: "ALL", label: "All Markets" },
  { value: "INDIA", label: "India NSE · BSE" },
  { value: "UNITED_STATES", label: "United States" },
  { value: "CRYPTO", label: "Crypto" },
];

const EXCHANGE_OPTIONS = [
  { value: "ALL", label: "NSE · BSE · US" },
  { value: "NSE", label: "NSE" },
  { value: "BSE", label: "BSE" },
  { value: "NASDAQ", label: "NASDAQ" },
  { value: "BINANCE", label: "BINANCE" },
];

export const FlowTerminalHeader: React.FC<FlowTerminalHeaderProps> = ({
  activeView,
  onChangeView,
  mode,
  onToggleMode,
  selectedMarket,
  onChangeMarket,
  selectedExchange,
  onChangeExchange,
  statusLabel,
  apiLatencyMs,
}) => {
  const subTabs: Array<{ id: FlowSubView; label: string }> = [
    { id: "canvas", label: "Flow Canvas" },
    { id: "blocks", label: "Order Blocks" },
    { id: "activity", label: "Institutional Activity" },
    { id: "penalty", label: "Five-Penalty Gates" },
    { id: "leaderboards", label: "Leaderboards" },
    { id: "signals", label: "Alerts" },
  ];

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] pb-2">
      {/* Editorial Underline Navigation */}
      <nav className="flex flex-wrap items-center gap-5 text-[11px]" aria-label="Flow Workstation Views">
        {subTabs.map((t) => {
          const active = activeView === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => onChangeView(t.id)}
              className={`relative pb-1.5 font-medium transition-colors whitespace-nowrap ${
                active ? "text-[#f5f2ef]" : "text-[#7d766f] hover:text-[#d6cfc7]"
              }`}
            >
              {t.label}
              {active && (
                <span className="absolute left-0 right-0 -bottom-[9px] h-[2px] rounded-full bg-gradient-to-r from-[#e07b42] to-[#f5a973]" />
              )}
            </button>
          );
        })}
      </nav>

      {/* Right Mode Switch + Custom Popover Selectors */}
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        {mode === "preview" && (
          <span
            role="status"
            className="text-[10px] font-mono uppercase tracking-wider text-[#ffd6a5] bg-[#f48c42]/15 border border-[#ffb56b]/35 px-2.5 py-0.5 rounded-full"
          >
            ILLUSTRATIVE 20+20 DESIGN FIXTURE
          </span>
        )}

        <div
          className="inline-flex items-center rounded-full bg-[#14110e] p-0.5 border border-[#2a231c]"
          role="group"
          aria-label="Data Source Mode"
        >
          <button
            type="button"
            onClick={() => onToggleMode("live")}
            className={`px-3 py-1 rounded-full text-[10px] font-semibold transition-all ${
              mode === "live"
                ? "bg-[#1f2922] text-[#3ee08f] shadow-sm"
                : "text-[#8e7f71] hover:text-[#f5f2ef]"
            }`}
          >
            Live API
          </button>
          <button
            type="button"
            onClick={() => onToggleMode("preview")}
            className={`px-3 py-1 rounded-full text-[10px] font-semibold transition-all ${
              mode === "preview"
                ? "bg-gradient-to-r from-[#e07b42] to-[#c25b23] text-[#fff8f0] shadow-[0_2px_10px_rgba(224,123,66,0.28)]"
                : "text-[#8e7f71] hover:text-[#f5f2ef]"
            }`}
          >
            Design Preview (20+20)
          </button>
        </div>

        <CustomSelect
          ariaLabel="Market Selector"
          prefix="Market"
          value={selectedMarket}
          options={MARKET_OPTIONS}
          onChange={onChangeMarket}
        />

        <CustomSelect
          ariaLabel="Exchange Selector"
          prefix="Exchange"
          value={selectedExchange}
          options={EXCHANGE_OPTIONS}
          onChange={onChangeExchange}
        />

        <span className="inline-flex items-center gap-1.5 pl-2 border-l border-white/[0.08] font-mono text-[10px]">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              mode === "preview"
                ? "bg-[#e07b42]"
                : statusLabel === "OFFLINE"
                ? "bg-[#f26b6b]"
                : "bg-[#3ee08f]"
            }`}
          />
          <span className="text-[#d6cfc7]">{statusLabel}</span>
          {apiLatencyMs !== null && <span className="text-[#7d766f]">{apiLatencyMs.toFixed(1)}ms</span>}
        </span>
      </div>
    </header>
  );
};
