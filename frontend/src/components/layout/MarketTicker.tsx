import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/features/auth/AuthContext";
import { TickerFeedStatus, TickerInstrumentItem, useMarketTickerData } from "./useMarketTickerData";

const STATUS_BADGE_STYLES: Record<TickerFeedStatus, string> = {
  LIVE: "bg-emerald-500/15 text-[#3ee08f] border-[#3ee08f]/35",
  DELAYED: "bg-[#fbbf24]/15 text-[#fbbf24] border-[#fbbf24]/35",
  HISTORICAL: "bg-[#2dd4bf]/15 text-[#2dd4bf] border-[#2dd4bf]/30",
  OFFLINE: "bg-white/[0.05] text-[#9c948c] border-white/[0.12]",
  UNAVAILABLE: "bg-rose-500/15 text-[#f26b6b] border-[#f26b6b]/35",
};

function formatTickerPrice(price: number | null, decimals: number): string {
  if (price === null || !Number.isFinite(price)) return "—";
  return price.toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

const TickerCell: React.FC<{
  item: TickerInstrumentItem;
  pulse: "up" | "down" | null;
  onSelect: (item: TickerInstrumentItem) => void;
}> = React.memo(({ item, pulse, onSelect }) => {
  const isPositive = item.changePct !== null && item.changePct > 0;
  const isNegative = item.changePct !== null && item.changePct < 0;
  const toneClass = isPositive
    ? "text-[#3ee08f]"
    : isNegative
      ? "text-[#f26b6b]"
      : item.price !== null
        ? "text-[#d6cfc7]"
        : "text-[#7d766f]";

  const pulseClass =
    pulse === "up" ? "animate-pulse-up" : pulse === "down" ? "animate-pulse-down" : "";

  const secondaryLabel =
    item.changePct !== null
      ? `${item.changePct >= 0 ? "+" : ""}${item.changePct.toFixed(2)}%`
      : item.price !== null
        ? item.status
        : item.status;

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      title={`${item.symbol} (${item.exchange}) · ${item.status} · ${item.sourceNote}`}
      className={`h-[42px] px-3.5 border-r border-white/[0.08] flex items-center gap-2.5 shrink-0 hover:bg-white/[0.04] transition-colors text-left ${pulseClass}`}
    >
      <span className="text-[11px] font-bold tracking-tight text-[#f5f2ef] whitespace-nowrap">
        {item.symbol}
      </span>

      <div className="flex flex-col items-end leading-none font-mono tabular-nums">
        <span className={`text-[11px] font-semibold whitespace-nowrap flex items-center gap-1 ${toneClass}`}>
          <span>{formatTickerPrice(item.price, item.priceDecimals)}</span>
          {isPositive && <span aria-hidden="true" className="text-[8px]">▲</span>}
          {isNegative && <span aria-hidden="true" className="text-[8px]">▼</span>}
        </span>
        <span className={`text-[9.5px] mt-0.5 whitespace-nowrap ${item.changePct !== null ? toneClass : "text-[#7d766f]"}`}>
          {secondaryLabel}
        </span>
      </div>
    </button>
  );
});

TickerCell.displayName = "TickerCell";

export const MarketTicker: React.FC = () => {
  const navigate = useNavigate();
  const { reducedMotion } = useAuth();
  const { items, aggregateStatus } = useMarketTickerData();
  const [paused, setPaused] = useState<boolean>(false);
  const [pulses, setPulses] = useState<Record<string, "up" | "down">>({});
  const prevPricesRef = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    const nextPulses: Record<string, "up" | "down"> = {};
    for (const item of items) {
      if (item.price === null) continue;
      const prev = prevPricesRef.current.get(item.id);
      if (prev !== undefined && item.price !== prev) {
        nextPulses[item.id] = item.price > prev ? "up" : "down";
      }
      prevPricesRef.current.set(item.id, item.price);
    }

    if (Object.keys(nextPulses).length === 0) return;
    setPulses(nextPulses);
    const timer = window.setTimeout(() => {
      setPulses({});
    }, 650);
    return () => window.clearTimeout(timer);
  }, [items]);

  const handleSelectItem = (item: TickerInstrumentItem) => {
    navigate(item.targetPath);
  };

  const trackDisabled = paused || reducedMotion;

  const renderedCopies = useMemo(() => {
    if (trackDisabled) return [0];
    return [0, 1];
  }, [trackDisabled]);

  return (
    <section
      data-testid="live-market-ticker"
      aria-label="Global Market Ticker"
      className="h-[42px] w-full shrink-0 bg-[#08090a] border-b border-white/[0.08] flex items-center select-none z-20"
    >
      {/* Left Pinned Connection Status & Pause/Resume Toggle */}
      <div className="h-full shrink-0 flex items-center gap-1.5 px-3 border-r border-white/[0.08] bg-[#0b0a09]">
        <span
          data-testid="ticker-status-badge"
          className={`px-2 py-0.5 rounded-full text-[10px] font-bold tracking-wider uppercase border ${STATUS_BADGE_STYLES[aggregateStatus]}`}
        >
          {aggregateStatus}
        </span>
        <button
          type="button"
          onClick={() => setPaused((p) => !p)}
          aria-label={paused ? "Resume market ticker" : "Pause market ticker"}
          aria-pressed={!paused}
          disabled={reducedMotion}
          title={reducedMotion ? "Ticker static (Reduced Motion enabled)" : paused ? "Resume ticker" : "Pause ticker"}
          className={`px-2 py-0.5 rounded-full text-[10px] font-semibold tracking-wide uppercase border transition-colors ${
            reducedMotion
              ? "bg-white/[0.04] text-[#7d766f] border-white/[0.08] cursor-not-allowed"
              : paused
                ? "bg-[#e07b42]/15 text-[#f19b65] border-[#e07b42]/35"
                : "bg-[#191b1d] text-[#d6cfc7] border-white/[0.12] hover:border-white/[0.25]"
          }`}
        >
          {reducedMotion ? "STATIC" : paused ? "PAUSED" : "ON"}
        </button>
      </div>

      {/* Horizontally Moving Ticker Strip */}
      <div
        className={`flex-1 min-w-0 h-full relative ${
          trackDisabled ? "overflow-x-auto overflow-y-hidden" : "overflow-hidden ifi-ticker-viewport"
        }`}
      >
        <div
          data-testid="ticker-scroll-track"
          className={trackDisabled ? "flex w-max h-full" : `ifi-ticker-track h-full ${paused ? "is-paused" : ""}`}
        >
          {renderedCopies.map((copyIdx) => (
            <div
              key={copyIdx}
              aria-hidden={copyIdx === 1 ? true : undefined}
              className="flex items-center h-full shrink-0"
            >
              {items.map((item) => (
                <TickerCell
                  key={`${copyIdx}-${item.id}`}
                  item={item}
                  pulse={pulses[item.id] ?? null}
                  onSelect={handleSelectItem}
                />
              ))}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
