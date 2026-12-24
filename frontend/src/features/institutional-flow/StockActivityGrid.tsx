import React, { useState } from "react";
import { Search } from "lucide-react";
import { getAgreementCount } from "./flowOrdering";
import { FlowSideFilter, FlowSortField, StockFlowItem } from "./types";

interface StockActivityGridProps {
  filteredStocks: StockFlowItem[];
  totalAllCount: number;
  buyTotalCount: number;
  sellTotalCount: number;
  sectors: string[];
  sideFilter: FlowSideFilter;
  onChangeSideFilter: (s: FlowSideFilter) => void;
  sectorFilter: string;
  onChangeSectorFilter: (sec: string) => void;
  sortBy: FlowSortField;
  onChangeSortBy: (sort: FlowSortField) => void;
  query: string;
  onChangeQuery: (q: string) => void;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  hoveredSymbol: string | null;
  onHoverSymbol: (symbol: string | null) => void;
  embedded?: boolean;
}

export const StockActivityGrid: React.FC<StockActivityGridProps> = ({
  filteredStocks,
  totalAllCount,
  buyTotalCount,
  sellTotalCount,
  sectors,
  sideFilter,
  onChangeSideFilter,
  sectorFilter,
  onChangeSectorFilter,
  sortBy,
  onChangeSortBy,
  query,
  onChangeQuery,
  selectedSymbol,
  onSelectSymbol,
  hoveredSymbol,
  onHoverSymbol,
  embedded = false,
}) => {
  const [page, setPage] = useState(1);
  const pageSize = 100;

  const totalPages = Math.max(1, Math.ceil(filteredStocks.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paged = filteredStocks.slice((safePage - 1) * pageSize, safePage * pageSize);

  const buyItems = paged.filter((s) => s.side === "BUY");
  const sellItems = paged.filter((s) => s.side === "SELL");
  const showGroupedSections = sideFilter === "ALL" && buyItems.length > 0 && sellItems.length > 0 && sortBy !== "change_pct";

  const renderStockCard = (stock: StockFlowItem, rankWithinSide: number) => {
    const isBuy = stock.side === "BUY";
    const isSelected = selectedSymbol === stock.symbol;
    const isHovered = hoveredSymbol === stock.symbol;
    const agree = getAgreementCount(stock);
    const totalTf = Math.max(1, stock.timeframeBreakdown.length);

    const coords = stock.miniHistogram.map((v, i) => {
      const x = (i / Math.max(1, stock.miniHistogram.length - 1)) * 42;
      const y = 16 - Math.min(13, Math.max(2, (v / 100) * 13));
      return { x, y };
    });
    const linePath = coords
      .map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
      .join(" ");
    const areaPath =
      coords.length > 0
        ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} 17 L ${coords[0].x.toFixed(1)} 17 Z`
        : "";
    const gradId = isBuy ? "sparkBuyFill" : "sparkSellFill";

    return (
      <button
        key={stock.symbol}
        type="button"
        data-selected={isSelected ? "true" : "false"}
        data-hovered={isHovered ? "true" : "false"}
        onMouseEnter={() => onHoverSymbol(stock.symbol)}
        onMouseLeave={() => onHoverSymbol(null)}
        onClick={() => onSelectSymbol(stock.symbol)}
        className={`flow-stock-card min-h-[76px] shrink-0 ${
          isBuy ? "flow-stock-card-buy" : "flow-stock-card-sell"
        } text-left p-2.5 flex flex-col justify-between gap-1`}
      >
        <div className="flex items-center justify-between gap-1">
          <span className="text-[11px] font-semibold text-[#f5f2ef] truncate">
            <span className="text-[#857e76] font-mono text-[9px] mr-1">#{rankWithinSide}</span>
            {stock.symbol}
          </span>
          <span
            className={`text-[10px] font-mono font-semibold tabular-nums ${
              isBuy ? "text-[#3ee08f]" : "text-[#f26b6b]"
            }`}
          >
            {stock.changePct !== null
              ? `${stock.changePct >= 0 ? "+" : ""}${stock.changePct.toFixed(2)}%`
              : `${stock.flowStrength.toFixed(0)}`}
          </span>
        </div>

        <div className="flex items-center justify-between gap-1 text-[9px] text-[#a89f96]">
          <span className="uppercase tracking-wide truncate">{stock.classification}</span>
          <span className="font-mono text-[#b5ada5] shrink-0">{agree}/{totalTf} TF</span>
        </div>

        <div className="flex items-end justify-between gap-1.5 pt-0.5">
          <span className="text-[10px] font-mono text-[#d6cfc7] tabular-nums">
            {stock.netFlowCr !== null
              ? `${isBuy ? "+" : "-"}₹${Math.abs(stock.netFlowCr).toFixed(0)} Cr`
              : `Conf ${stock.confidenceScore ?? "—"}`}
          </span>
          <svg viewBox="0 0 42 18" className="w-11 h-4 overflow-visible shrink-0">
            <defs>
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={isBuy ? "#3ee08f" : "#f26b6b"} stopOpacity="0.38" />
                <stop offset="100%" stopColor={isBuy ? "#3ee08f" : "#f26b6b"} stopOpacity="0.0" />
              </linearGradient>
            </defs>
            {areaPath && <path d={areaPath} fill={`url(#${gradId})`} />}
            {linePath && (
              <path
                d={linePath}
                fill="none"
                stroke={isBuy ? "#3ee08f" : "#f26b6b"}
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            )}
          </svg>
        </div>
      </button>
    );
  };

  return (
    <section
      data-testid="stock-activity-grid"
      className={`${embedded ? "bg-transparent" : "flow-shaped-panel"} p-4 flex flex-col gap-3 ${
        totalAllCount > 0 ? "h-full" : "h-full min-h-[380px]"
      }`}
    >
      {/* Synchronized Filter & Ordering Controls (Drives Both Grid & Flow Graph!) */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-white/[0.065]">
        <div className="flow-pill-dock p-0.5 flex items-center gap-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => {
              onChangeSideFilter("ALL");
              setPage(1);
            }}
            className={`px-3 py-1 rounded-full font-medium transition-all ${
              sideFilter === "ALL"
                ? "bg-[#221e1a] text-[#f5f2ef] shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
                : "text-[#857e76] hover:text-[#f5f2ef]"
            }`}
          >
            All ({totalAllCount})
          </button>
          <button
            type="button"
            onClick={() => {
              onChangeSideFilter("BUY");
              setPage(1);
            }}
            className={`px-3 py-1 rounded-full font-medium transition-all ${
              sideFilter === "BUY"
                ? "bg-gradient-to-r from-emerald-500/20 to-teal-500/10 text-[#3ee08f] border border-[#3ee08f]/35"
                : "text-[#857e76] hover:text-[#3ee08f] border border-transparent"
            }`}
          >
            Buy Build-Up ({buyTotalCount})
          </button>
          <button
            type="button"
            onClick={() => {
              onChangeSideFilter("SELL");
              setPage(1);
            }}
            className={`px-3 py-1 rounded-full font-medium transition-all ${
              sideFilter === "SELL"
                ? "bg-gradient-to-r from-rose-500/20 to-[#e07b42]/10 text-[#f26b6b] border border-[#f26b6b]/35"
                : "text-[#857e76] hover:text-[#f26b6b] border border-transparent"
            }`}
          >
            Sell Build-Up ({sellTotalCount})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <div className="relative">
            <Search className="w-3 h-3 text-[#7d766f] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              value={query}
              onChange={(e) => {
                onChangeQuery(e.target.value);
                setPage(1);
              }}
              placeholder="Ticker..."
              aria-label="Filter stock blocks"
              className="h-7 w-24 pl-7 pr-2 rounded-full bg-[#0d0c0b] border border-white/[0.08] text-[11px] text-[#f5f2ef] placeholder:text-[#7d766f] focus:outline-none focus:border-[#e07b42]/50"
            />
          </div>
          <select
            aria-label="Filter sector"
            value={sectorFilter}
            onChange={(e) => {
              onChangeSectorFilter(e.target.value);
              setPage(1);
            }}
            className="h-7 px-2 rounded-full bg-[#0d0c0b] border border-white/[0.08] text-[10px] text-[#f5f2ef]"
          >
            {sectors.map((sec) => (
              <option key={sec} value={sec}>
                {sec === "ALL" ? "All Sectors" : sec}
              </option>
            ))}
          </select>
          <select
            aria-label="Sort stock blocks"
            value={sortBy}
            onChange={(e) => onChangeSortBy(e.target.value as FlowSortField)}
            className="h-7 px-2 rounded-full bg-[#0d0c0b] border border-white/[0.08] text-[10px] text-[#f5f2ef]"
          >
            <option value="agreement">Sort: Inst. Agreement</option>
            <option value="net_flow">Sort: Flow Magnitude</option>
            <option value="strength">Sort: Strength</option>
            <option value="change_pct">Sort: % Chg</option>
          </select>
        </div>
      </div>

      {/* Synchronized Ranked Stock Cards */}
      {paged.length === 0 ? (
        <div className="flex-1 flex items-center justify-center text-center py-6 px-4 rounded-2xl bg-[#0b0a09]/90 border border-white/[0.045]">
          <p className="text-xs font-medium text-[#7d766f]">0 Stock Activity Blocks</p>
        </div>
      ) : showGroupedSections ? (
        <div className="flex-1 space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {buyItems.map((st, idx) => renderStockCard(st, idx + 1))}
          </div>

          <div className="flex items-center gap-2 py-0.5">
            <div className="h-px flex-1 bg-gradient-to-r from-[#3ee08f]/35 via-white/[0.14] to-[#f26b6b]/35" />
            <span className="text-[9px] font-mono uppercase tracking-wider text-[#7d766f]">
              Distribution ({sellItems.length})
            </span>
            <div className="h-px flex-1 bg-gradient-to-r from-[#f26b6b]/35 via-white/[0.14] to-transparent" />
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {sellItems.map((st, idx) => renderStockCard(st, idx + 1))}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 flex-1 content-start">
          {paged.map((st, idx) => renderStockCard(st, idx + 1))}
        </div>
      )}

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-[10px] text-[#7d766f] pt-2 border-t border-white/[0.06]">
          <span>
            Page {safePage} / {totalPages} ({filteredStocks.length} scrips)
          </span>
          <div className="flex gap-1.5">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="px-2.5 py-0.5 rounded-full bg-[#0d0c0b] border border-white/[0.08] disabled:opacity-40"
            >
              Prev
            </button>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="px-2.5 py-0.5 rounded-full bg-[#0d0c0b] border border-white/[0.08] disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
