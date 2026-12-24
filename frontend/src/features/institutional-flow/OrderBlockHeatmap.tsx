import React, { useMemo, useState } from "react";
import { RotateCcw, ZoomIn } from "lucide-react";
import { getAgreementCount } from "./flowOrdering";
import { computeSquarifiedTreemap, getHeatmapTilePalette, HeatmapColorMode } from "./treemapLayout";
import { StockFlowItem } from "./types";

export type HeatmapSizeMode = "abs_flow" | "flow_strength" | "mono";
export type HeatmapGroupMode = "sector" | "side" | "flat";

interface OrderBlockHeatmapProps {
  stocks: StockFlowItem[];
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  zoomedSector: string | null;
  onChangeZoomedSector: (sector: string | null) => void;
  mode: "live" | "preview";
  onRequestPreview?: () => void;
}

function getTileWeight(stock: StockFlowItem, sizeBy: HeatmapSizeMode): number {
  if (sizeBy === "mono") return 1;
  if (sizeBy === "flow_strength") return Math.max(10, stock.flowStrength);
  const absFlow = stock.netFlowCr !== null ? Math.abs(stock.netFlowCr) : stock.flowStrength * 10;
  return Math.max(25, absFlow);
}

export const OrderBlockHeatmap: React.FC<OrderBlockHeatmapProps> = ({
  stocks,
  selectedSymbol,
  onSelectSymbol,
  zoomedSector,
  onChangeZoomedSector,
  mode,
  onRequestPreview,
}) => {
  const [sizeBy, setSizeBy] = useState<HeatmapSizeMode>("abs_flow");
  const [colorBy, setColorBy] = useState<HeatmapColorMode>("net_flow");
  const [groupBy, setGroupBy] = useState<HeatmapGroupMode>("sector");
  const [hoveredStock, setHoveredStock] = useState<StockFlowItem | null>(null);

  const visibleStocks = useMemo(() => {
    if (!zoomedSector) return stocks;
    return stocks.filter((s) => s.sector.toUpperCase() === zoomedSector.toUpperCase());
  }, [stocks, zoomedSector]);

  const groupLayouts = useMemo(() => {
    if (visibleStocks.length === 0) return [];

    const groupsMap = new Map<string, StockFlowItem[]>();
    for (const s of visibleStocks) {
      const key =
        groupBy === "flat"
          ? "ALL ORDER BLOCKS"
          : groupBy === "side"
            ? s.side === "BUY"
              ? "BUY BUILD-UP"
              : "SELL BUILD-UP"
            : s.sector.toUpperCase();
      const arr = groupsMap.get(key) ?? [];
      arr.push(s);
      groupsMap.set(key, arr);
    }

    const groupEntries = Array.from(groupsMap.entries()).map(([groupName, items]) => {
      const totalWeight = items.reduce((acc, s) => acc + getTileWeight(s, sizeBy), 0);
      const netFlowSum = items.reduce((acc, s) => acc + (s.netFlowCr ?? 0), 0);
      return { groupName, items, totalWeight, netFlowSum };
    });

    const outerRects = computeSquarifiedTreemap(
      groupEntries.map((g) => ({ id: g.groupName, weight: g.totalWeight }))
    );
    const groupByName = new Map(groupEntries.map((g) => [g.groupName, g]));

    return outerRects.map((rect) => {
      const grp = groupByName.get(rect.id)!;
      const innerRects = computeSquarifiedTreemap(
        grp.items.map((s) => ({ id: s.symbol, weight: getTileWeight(s, sizeBy) }))
      );
      const stockMap = new Map(grp.items.map((s) => [s.symbol, s]));
      return {
        ...grp,
        rect,
        tiles: innerRects.map((tr) => ({
          rect: tr,
          stock: stockMap.get(tr.id)!,
        })),
      };
    });
  }, [visibleStocks, groupBy, sizeBy]);

  const canvasHeightClass =
    visibleStocks.length > 85
      ? "h-[560px] sm:h-[640px]"
      : visibleStocks.length > 45
        ? "h-[500px] sm:h-[560px]"
        : "h-[460px] sm:h-[520px]";

  return (
    <section
      data-testid="order-block-heatmap"
      aria-label="Order Block Stock Heatmap"
      className="rounded-2xl border border-white/[0.08] bg-[#100e0d] p-4 space-y-3"
    >
      {/* TradingView-Style Heatmap Controls Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-2.5 border-b border-white/[0.06]">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h3 className="text-sm font-semibold text-[#f5f2ef] tracking-tight">
            Order Block Market Heatmap
          </h3>
          <span className="px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.08] text-[10px] font-mono text-[#9c948c]">
            {visibleStocks.length} blocks
          </span>
          {zoomedSector && (
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="text-[#7d766f]">›</span>
              <span className="px-2 py-0.5 rounded bg-[#e07b42]/15 border border-[#e07b42]/30 text-[#f19b65] font-semibold uppercase">
                {zoomedSector}
              </span>
              <button
                type="button"
                onClick={() => onChangeZoomedSector(null)}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-white/[0.05] hover:bg-white/[0.1] text-[#d6cfc7] text-[10px] transition-colors"
              >
                <RotateCcw className="w-3 h-3" />
                <span>All Sectors</span>
              </button>
            </div>
          )}
        </div>

        {/* Size By / Color By / Group By selectors */}
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <label className="flex items-center gap-1.5 text-[#8c857e]">
            <span>Size:</span>
            <select
              aria-label="Heatmap Size By"
              value={sizeBy}
              onChange={(e) => setSizeBy(e.target.value as HeatmapSizeMode)}
              className="h-7 px-2 rounded-lg bg-[#171412] border border-white/[0.09] text-[11px] text-[#f5f2ef]"
            >
              <option value="abs_flow">Abs Net Flow</option>
              <option value="flow_strength">Flow Strength</option>
              <option value="mono">Mono Size</option>
            </select>
          </label>

          <label className="flex items-center gap-1.5 text-[#8c857e]">
            <span>Color:</span>
            <select
              aria-label="Heatmap Color By"
              value={colorBy}
              onChange={(e) => setColorBy(e.target.value as HeatmapColorMode)}
              className="h-7 px-2 rounded-lg bg-[#171412] border border-white/[0.09] text-[11px] text-[#f5f2ef]"
            >
              <option value="net_flow">Net Flow</option>
              <option value="change_pct">Change %</option>
              <option value="flow_strength">Flow Strength</option>
            </select>
          </label>

          <label className="flex items-center gap-1.5 text-[#8c857e]">
            <span>Group:</span>
            <select
              aria-label="Heatmap Group By"
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as HeatmapGroupMode)}
              className="h-7 px-2 rounded-lg bg-[#171412] border border-white/[0.09] text-[11px] text-[#f5f2ef]"
            >
              <option value="sector">Sector</option>
              <option value="side">Buy / Sell Side</option>
              <option value="flat">Flat</option>
            </select>
          </label>
        </div>
      </div>

      {/* Interactive Treemap Canvas */}
      {visibleStocks.length === 0 ? (
        <div className="h-[340px] rounded-xl border border-dashed border-white/[0.09] bg-[#0b0a09] flex flex-col items-center justify-center text-center p-6 space-y-2.5">
          <p className="text-sm font-semibold text-[#f5f2ef]">0 Verified Order Blocks for Heatmap</p>
          <p className="text-xs text-[#8c857e] max-w-md">
            Live backend currently has 0 persisted intraday flow blocks. Switch to{" "}
            <strong className="text-[#f19b65]">Design Preview (20+20)</strong> to inspect the TradingView-style sector & stock treemap.
          </p>
          {mode === "live" && onRequestPreview && (
            <button
              type="button"
              onClick={onRequestPreview}
              className="mt-1 px-3.5 py-1.5 rounded-lg bg-[#e07b42] hover:bg-[#ea8a54] text-white text-xs font-semibold transition-colors"
            >
              Load Design Preview (20+20)
            </button>
          )}
        </div>
      ) : (
        <div className={`relative w-full ${canvasHeightClass} rounded-xl overflow-hidden bg-[#0a0908] border border-white/[0.07]`}>
          {groupLayouts.map((group) => {
            const groupPositive = group.netFlowSum >= 0;
            const canZoom = groupBy === "sector" && !zoomedSector;
            const canvasHeightClass =
    visibleStocks.length > 85
      ? "h-[560px] sm:h-[640px]"
      : visibleStocks.length > 45
        ? "h-[500px] sm:h-[560px]"
        : "h-[460px] sm:h-[520px]";

  return (
              <div
                key={group.groupName}
                data-testid="heatmap-sector-group"
                style={{
                  left: `${group.rect.x}%`,
                  top: `${group.rect.y}%`,
                  width: `${group.rect.width}%`,
                  height: `${group.rect.height}%`,
                }}
                className="absolute p-[2px]"
              >
                <div className="w-full h-full rounded-md bg-[#141210] border border-white/[0.1] flex flex-col overflow-hidden">
                  {/* Sector / Group Header Bar */}
                  <div className="px-2 py-1 bg-[#171412] border-b border-white/[0.08] flex items-center justify-between gap-1 shrink-0 min-h-[22px]">
                    {canZoom ? (
                      <button
                        type="button"
                        onClick={() => onChangeZoomedSector(group.groupName)}
                        className="inline-flex items-center gap-1 text-[10px] font-bold tracking-wider uppercase text-[#f5f2ef] hover:text-[#f19b65] truncate"
                        title={`Zoom into ${group.groupName}`}
                      >
                        <span className="truncate">{group.groupName}</span>
                        <ZoomIn className="w-2.5 h-2.5 text-[#857e76] shrink-0" />
                      </button>
                    ) : (
                      <span className="text-[10px] font-bold tracking-wider uppercase text-[#f5f2ef] truncate">
                        {group.groupName}
                      </span>
                    )}
                    <span
                      className={`text-[9.5px] font-mono font-semibold tabular-nums shrink-0 ${
                        groupPositive ? "text-[#3ee08f]" : "text-[#f26b6b]"
                      }`}
                    >
                      {group.netFlowSum >= 0 ? "+" : ""}
                      {group.netFlowSum.toFixed(0)} Cr
                    </span>
                  </div>

                  {/* Inner Squarified Stock Tiles */}
                  <div className="relative flex-1 min-h-0">
                    {group.tiles.map(({ rect, stock }) => {
                      const palette = getHeatmapTilePalette(colorBy, {
                        side: stock.side,
                        netFlowCr: stock.netFlowCr,
                        changePct: stock.changePct,
                        flowStrength: stock.flowStrength,
                      });
                      const isSelected = stock.symbol === selectedSymbol;
                      const estWidthPct = (rect.width * group.rect.width) / 100;
                      const estHeightPct = (rect.height * group.rect.height) / 100;
                      const showFull = estHeightPct >= 10.5 && estWidthPct >= 7.5;
                      const showChange = estHeightPct >= 6.0 && estWidthPct >= 5.0;
                      const showLabel = estHeightPct >= 3.2 && estWidthPct >= 2.8;

                      const canvasHeightClass =
    visibleStocks.length > 85
      ? "h-[560px] sm:h-[640px]"
      : visibleStocks.length > 45
        ? "h-[500px] sm:h-[560px]"
        : "h-[460px] sm:h-[520px]";

  return (
                        <button
                          key={stock.symbol}
                          type="button"
                          data-testid="heatmap-stock-tile"
                          data-symbol={stock.symbol}
                          onClick={() => onSelectSymbol(stock.symbol)}
                          onMouseEnter={() => setHoveredStock(stock)}
                          onMouseLeave={() => setHoveredStock((prev) => (prev?.symbol === stock.symbol ? null : prev))}
                          title={`${stock.symbol} (${stock.sector}) · Flow: ${stock.netFlowCr !== null ? `${stock.netFlowCr >= 0 ? "+" : ""}₹${stock.netFlowCr.toFixed(1)} Cr` : "N/A"} · Strength: ${stock.flowStrength.toFixed(1)}`}
                          style={{
                            left: `${rect.x}%`,
                            top: `${rect.y}%`,
                            width: `${rect.width}%`,
                            height: `${rect.height}%`,
                            backgroundColor: palette.bg,
                            borderColor: isSelected ? "#fbbf24" : palette.border,
                          }}
                          className={`absolute border transition-[filter,transform] duration-100 hover:brightness-115 hover:z-10 flex flex-col items-center justify-center p-0.5 overflow-hidden text-center ${
                            isSelected ? "ring-2 ring-[#fbbf24] z-10 brightness-110" : ""
                          }`}
                        >
                          {showLabel && (
                            <span
                              style={{ color: palette.text }}
                              className={`font-bold leading-tight truncate max-w-full ${
                                showFull ? "text-[12px]" : "text-[9.5px]"
                              }`}
                            >
                              {stock.symbol}
                            </span>
                          )}
                          {showChange && (
                            <span
                              style={{ color: palette.subtext }}
                              className="text-[9.5px] font-mono font-semibold tabular-nums leading-tight truncate max-w-full"
                            >
                              {stock.changePct !== null
                                ? `${stock.changePct >= 0 ? "+" : ""}${stock.changePct.toFixed(2)}%`
                                : `${stock.flowStrength.toFixed(0)}`}
                            </span>
                          )}
                          {showFull && stock.netFlowCr !== null && (
                            <span
                              style={{ color: palette.subtext }}
                              className="text-[9px] font-mono tabular-nums opacity-90 truncate max-w-full"
                            >
                              {stock.netFlowCr >= 0 ? "+" : ""}
                              {stock.netFlowCr.toFixed(0)} Cr
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            );
          })}

          {/* Floating Hover Tooltip */}
          {hoveredStock && (
            <div className="pointer-events-none absolute top-3 right-3 z-20 w-56 rounded-xl bg-[#0d0c0a]/95 border border-white/[0.14] shadow-2xl p-3 text-[11px] space-y-1.5 backdrop-blur-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-[#f5f2ef] truncate">{hoveredStock.symbol}</span>
                <span
                  className={`px-1.5 py-0.5 rounded text-[9px] font-semibold ${
                    hoveredStock.side === "BUY" ? "bg-[#3ee08f]/15 text-[#3ee08f]" : "bg-[#f26b6b]/15 text-[#f26b6b]"
                  }`}
                >
                  {hoveredStock.side}
                </span>
              </div>
              <p className="text-[10px] text-[#8c857e] truncate">
                {hoveredStock.companyName} · {hoveredStock.sector}
              </p>
              <div className="grid grid-cols-2 gap-y-1 pt-1 border-t border-white/[0.07] font-mono text-[10px]">
                <span className="text-[#7d766f]">LTP / Chg</span>
                <span className="text-right text-[#f5f2ef]">
                  {hoveredStock.lastPrice !== null ? `₹${hoveredStock.lastPrice.toFixed(2)}` : "—"}{" "}
                  {hoveredStock.changePct !== null && (
                    <span className={hoveredStock.changePct >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"}>
                      ({hoveredStock.changePct >= 0 ? "+" : ""}
                      {hoveredStock.changePct.toFixed(2)}%)
                    </span>
                  )}
                </span>
                <span className="text-[#7d766f]">Net Flow</span>
                <span className={`text-right ${hoveredStock.side === "BUY" ? "text-[#3ee08f]" : "text-[#f26b6b]"}`}>
                  {hoveredStock.netFlowCr !== null
                    ? `${hoveredStock.netFlowCr >= 0 ? "+" : ""}₹${hoveredStock.netFlowCr.toFixed(1)} Cr`
                    : "—"}
                </span>
                <span className="text-[#7d766f]">Strength / TF</span>
                <span className="text-right text-[#f19b65]">
                  {hoveredStock.flowStrength.toFixed(1)} · {getAgreementCount(hoveredStock)}/{Math.max(1, hoveredStock.timeframeBreakdown.length)}
                </span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TradingView-style Color Scale Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-[#8c857e]">
        <span>Click any stock tile to inspect · Click a sector header to zoom</span>
        <div className="flex items-center gap-1.5 font-mono">
          <span>-5%+</span>
          <span className="w-5 h-2.5 rounded-sm bg-[#c82348]" />
          <span className="w-5 h-2.5 rounded-sm bg-[#9f1d3a]" />
          <span className="w-5 h-2.5 rounded-sm bg-[#6d1b2e]" />
          <span className="w-5 h-2.5 rounded-sm bg-[#262320] border border-white/10" />
          <span className="w-5 h-2.5 rounded-sm bg-[#12573c]" />
          <span className="w-5 h-2.5 rounded-sm bg-[#0c7c4e]" />
          <span className="w-5 h-2.5 rounded-sm bg-[#08995d]" />
          <span>+5%+</span>
        </div>
      </div>
    </section>
  );
};
