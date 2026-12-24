import React, { useMemo, useState } from "react";
import { BarChart3 } from "lucide-react";
import { getAgreementCount } from "./flowOrdering";
import { OrderBlockHeatmap } from "./OrderBlockHeatmap";
import { FlowDataMode, FlowSideFilter, FlowTimeframe, FlowWorkstationDataset, StockFlowItem } from "./types";

interface OrderBlocksDashboardProps {
  dataset: FlowWorkstationDataset;
  mode: FlowDataMode;
  onToggleMode: (mode: FlowDataMode) => void;
  timeframe: FlowTimeframe;
  onChangeTimeframe: (tf: FlowTimeframe) => void;
  sideFilter: FlowSideFilter;
  onChangeSideFilter: (side: FlowSideFilter) => void;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  onOpenDrawer?: (stock: StockFlowItem) => void;
  totalAllCount: number;
  buyTotalCount: number;
  sellTotalCount: number;
  scaleLimit?: number;
  onChangeScaleLimit?: (limit: number) => void;
}

const TIMEFRAMES: FlowTimeframe[] = ["1m", "5m", "15m", "1h", "1d"];
const MIN_OPERATIONAL_FLOOR = 40;

function formatCr(val: number | null | undefined, signed = true): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  const prefix = signed ? (val >= 0 ? "+" : "-") : "";
  return `${prefix}₹${Math.abs(val).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} Cr`;
}

export const OrderBlocksDashboard: React.FC<OrderBlocksDashboardProps> = ({
  dataset,
  mode,
  onToggleMode,
  timeframe,
  onChangeTimeframe,
  sideFilter,
  onChangeSideFilter,
  selectedSymbol,
  onSelectSymbol,
  onOpenDrawer,
  totalAllCount,
  buyTotalCount,
  sellTotalCount,
  scaleLimit = 20,
  onChangeScaleLimit,
}) => {
  const [zoomedSector, setZoomedSector] = useState<string | null>(null);
  const [hoverBarIdx, setHoverBarIdx] = useState<number | null>(null);
  const [showAllBuys, setShowAllBuys] = useState<boolean>(false);
  const [showAllSells, setShowAllSells] = useState<boolean>(false);

  const stocks = dataset.stocks;
  const buyStocks = useMemo(
    () =>
      stocks
        .filter((s) => s.side === "BUY")
        .sort((a, b) => Math.abs(b.netFlowCr ?? b.flowStrength) - Math.abs(a.netFlowCr ?? a.flowStrength)),
    [stocks]
  );
  const sellStocks = useMemo(
    () =>
      stocks
        .filter((s) => s.side === "SELL")
        .sort((a, b) => Math.abs(b.netFlowCr ?? b.flowStrength) - Math.abs(a.netFlowCr ?? a.flowStrength)),
    [stocks]
  );

  const visibleBuys = showAllBuys ? buyStocks : buyStocks.slice(0, 5);
  const visibleSells = showAllSells ? sellStocks : sellStocks.slice(0, 5);

  const activeStock = useMemo(
    () => stocks.find((s) => s.symbol === selectedSymbol) ?? stocks[0] ?? null,
    [stocks, selectedSymbol]
  );

  const avgStrength = useMemo(() => {
    if (stocks.length === 0) return null;
    const sum = stocks.reduce((acc, s) => acc + s.flowStrength, 0);
    return sum / stocks.length;
  }, [stocks]);

  const buyFlowTotal = dataset.buyFlowCr;
  const sellFlowTotal = dataset.sellFlowCr;
  const netFlowTotal = dataset.netFlowCr;

  const dominanceSummary = useMemo(() => {
    if (buyFlowTotal === null || sellFlowTotal === null || (buyFlowTotal === 0 && sellFlowTotal === 0)) {
      return stocks.length === 0 ? "Awaiting verified flow bars" : "Balanced order flow";
    }
    if (sellFlowTotal > buyFlowTotal) {
      const pct = ((sellFlowTotal - buyFlowTotal) / Math.max(1, buyFlowTotal + sellFlowTotal)) * 100;
      return `Sell side heavier by ${pct.toFixed(1)}%`;
    }
    if (buyFlowTotal > sellFlowTotal) {
      const pct = ((buyFlowTotal - sellFlowTotal) / Math.max(1, buyFlowTotal + sellFlowTotal)) * 100;
      return `Buy side heavier by ${pct.toFixed(1)}%`;
    }
    return "Buy and sell sides balanced";
  }, [buyFlowTotal, sellFlowTotal, stocks.length]);

  const sectorTiles = useMemo(() => {
    if (stocks.length === 0) return dataset.sectors;
    const bySector = new Map<string, number>();
    for (const s of stocks) {
      const prev = bySector.get(s.sector) ?? 0;
      bySector.set(s.sector, prev + (s.netFlowCr ?? (s.side === "BUY" ? s.flowStrength : -s.flowStrength)));
    }
    return Array.from(bySector.entries())
      .map(([sector, netFlowCr]) => ({
        sector,
        netFlowCr: Number(netFlowCr.toFixed(1)),
        buyStrength: 0,
        sellStrength: 0,
        breadthPct: null,
        status: mode === "preview" ? ("ILLUSTRATIVE_FIXTURE" as const) : ("VERIFIED_LIVE" as const),
      }))
      .sort((a, b) => Math.abs(b.netFlowCr ?? 0) - Math.abs(a.netFlowCr ?? 0));
  }, [dataset.sectors, stocks, mode]);

  // Combo chart geometry for Selected Stock Flow vs Price
  const flowVsPriceChart = useMemo(() => {
    if (!activeStock || activeStock.candles.length === 0) return null;
    const candles = activeStock.candles;
    const width = 400;
    const height = 165;
    const padX = 14;
    const padTop = 14;
    const padBottom = 14;
    const chartH = height - padTop - padBottom;

    let minP = Infinity;
    let maxP = -Infinity;
    let maxVol = 1;
    for (const c of candles) {
      if (c.c < minP) minP = c.c;
      if (c.c > maxP) maxP = c.c;
      if (c.v > maxVol) maxVol = c.v;
    }
    const priceSpan = Math.max(0.01, maxP - minP);
    const stepX = (width - padX * 2) / Math.max(1, candles.length);

    const bars = candles.map((c, idx) => {
      const cx = padX + idx * stepX + stepX / 2;
      const py = padTop + ((maxP - c.c) / priceSpan) * (chartH * 0.62);
      const barH = Math.max(8, (c.v / maxVol) * (chartH * 0.52));
      const isBuyBar = c.c >= c.o;
      return {
        idx,
        t: c.t,
        price: c.c,
        vol: c.v,
        cx,
        py,
        barH,
        barY: height - padBottom - barH,
        barW: Math.max(8, Math.min(18, stepX * 0.54)),
        isBuyBar,
      };
    });

    const linePath = bars.map((b, i) => `${i === 0 ? "M" : "L"} ${b.cx.toFixed(1)} ${b.py.toFixed(1)}`).join(" ");
    const areaPath =
      bars.length > 0
        ? `${linePath} L ${bars[bars.length - 1].cx.toFixed(1)} ${height - padBottom} L ${bars[0].cx.toFixed(1)} ${height - padBottom} Z`
        : "";

    return { width, height, bars, linePath, areaPath };
  }, [activeStock]);

  const strengthRing = useMemo(() => {
    const score = activeStock ? Math.max(0, Math.min(100, activeStock.flowStrength)) : 0;
    const radius = 34;
    const circumference = 2 * Math.PI * radius;
    const offset = circumference - (score / 100) * circumference;
    return { score, radius, circumference, offset };
  }, [activeStock]);

  const activeAgree = activeStock ? getAgreementCount(activeStock) : 0;
  const activeTotalTf = activeStock ? Math.max(1, activeStock.timeframeBreakdown.length) : 5;
  const hoveredBar = flowVsPriceChart && hoverBarIdx !== null ? flowVsPriceChart.bars[hoverBarIdx] ?? null : null;

  return (
    <div data-testid="order-blocks-dashboard" className="space-y-4">
      {/* Top Order Blocks Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/[0.07] bg-[#12100e] px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-[#f48247] to-[#d95d24] flex items-center justify-center text-white shadow-[0_6px_18px_-6px_rgba(244,130,71,0.55)]">
            <BarChart3 className="w-4 h-4" />
          </div>
          <h2 className="text-base font-bold tracking-tight text-[#f5f2ef]">Order Blocks</h2>
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-mono border ${
              mode === "preview"
                ? "bg-[#e07b42]/15 border-[#e07b42]/35 text-[#f19b65]"
                : "bg-emerald-500/10 border-emerald-500/30 text-[#3ee08f]"
            }`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${mode === "preview" ? "bg-[#f19b65]" : "bg-[#3ee08f]"}`} />
            {mode === "preview" ? `Fixture ${dataset.observationTime}` : `${dataset.marketStatusLabel} ${dataset.observationTime}`}
          </span>
          <span
            data-testid="order-blocks-scale-badge"
            className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono border ${
              totalAllCount >= MIN_OPERATIONAL_FLOOR
                ? "bg-emerald-500/10 border-emerald-500/25 text-[#3ee08f]"
                : "bg-[#fbbf24]/10 border-[#fbbf24]/25 text-[#fbbf24]"
            }`}
          >
            {totalAllCount >= MIN_OPERATIONAL_FLOOR
              ? `Auto-Scaled · ${totalAllCount} Stocks (≥${MIN_OPERATIONAL_FLOOR} min)`
              : `Live: ${totalAllCount} / ${MIN_OPERATIONAL_FLOOR} min floor`}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Live vs Design Preview Switch */}
          <div className="inline-flex items-center rounded-full bg-[#0b0a09] p-0.5 border border-white/[0.08]" role="group" aria-label="Order Blocks Data Mode">
            <button
              type="button"
              onClick={() => onToggleMode("live")}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                mode === "live" ? "bg-[#1f2922] text-[#3ee08f]" : "text-[#8c857e] hover:text-white"
              }`}
            >
              Live API
            </button>
            <button
              type="button"
              onClick={() => onToggleMode("preview")}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                mode === "preview" ? "bg-[#e07b42] text-white" : "text-[#8c857e] hover:text-white"
              }`}
            >
              Design Preview (40+)
            </button>
          </div>

          {mode === "preview" && onChangeScaleLimit && (
            <select
              aria-label="Order Blocks Universe Scale"
              value={scaleLimit}
              onChange={(e) => onChangeScaleLimit(Math.max(20, Number(e.target.value)))}
              className="h-7 px-2.5 rounded-full bg-[#0b0a09] border border-white/[0.08] text-[11px] font-mono text-[#f5f2ef]"
            >
              <option value={20}>40 Blocks (Min)</option>
              <option value={30}>60 Blocks</option>
              <option value={40}>80 Blocks</option>
              <option value={50}>100 Blocks</option>
            </select>
          )}

          {/* All / Buy / Sell Filter Capsule */}
          <div className="inline-flex items-center rounded-full bg-[#0b0a09] p-0.5 border border-white/[0.08]" role="group" aria-label="Order Block Side Filter">
            <button
              type="button"
              onClick={() => onChangeSideFilter("ALL")}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                sideFilter === "ALL" ? "bg-[#e07b42] text-white" : "text-[#9c948c] hover:text-white"
              }`}
            >
              All {totalAllCount}
            </button>
            <button
              type="button"
              onClick={() => onChangeSideFilter("BUY")}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                sideFilter === "BUY" ? "bg-emerald-600 text-white" : "text-[#9c948c] hover:text-white"
              }`}
            >
              Buy {buyTotalCount}
            </button>
            <button
              type="button"
              onClick={() => onChangeSideFilter("SELL")}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                sideFilter === "SELL" ? "bg-rose-600 text-white" : "text-[#9c948c] hover:text-white"
              }`}
            >
              Sell {sellTotalCount}
            </button>
          </div>

          {/* Timeframe Selector */}
          <div className="inline-flex items-center rounded-full bg-[#0b0a09] p-0.5 border border-white/[0.08]" role="group" aria-label="Order Block Timeframe">
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => onChangeTimeframe(tf)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-mono transition-colors ${
                  timeframe === tf ? "bg-[#e07b42] text-white font-semibold" : "text-[#9c948c] hover:text-white"
                }`}
              >
                {tf}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Row 1: 4 Gradient KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="rounded-2xl p-4 bg-gradient-to-br from-[#0f5e44] via-[#0c4a36] to-[#083526] border border-[#3ee08f]/25">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-100/80">BUY BLOCKS</p>
          <p className="text-2xl font-bold text-white font-mono tabular-nums mt-1">{buyStocks.length}</p>
          <p className="text-xs text-emerald-100/85 font-mono mt-1">
            {buyFlowTotal !== null ? `${formatCr(buyFlowTotal)} inflow` : "0.0 Cr inflow"}
          </p>
        </div>

        <div className="rounded-2xl p-4 bg-gradient-to-br from-[#781b35] via-[#5e1529] to-[#440e1d] border border-[#f26b6b]/25">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-rose-100/80">SELL BLOCKS</p>
          <p className="text-2xl font-bold text-white font-mono tabular-nums mt-1">{sellStocks.length}</p>
          <p className="text-xs text-rose-100/85 font-mono mt-1">
            {sellFlowTotal !== null ? `${formatCr(-Math.abs(sellFlowTotal))} outflow` : "0.0 Cr outflow"}
          </p>
        </div>

        <div className="rounded-2xl p-4 bg-gradient-to-br from-[#9a4a1d] via-[#7b3a16] to-[#59290f] border border-[#f19b65]/25">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-amber-100/80">NET FLOW</p>
          <p className="text-2xl font-bold text-white font-mono tabular-nums mt-1">
            {netFlowTotal !== null ? formatCr(netFlowTotal) : "—"}
          </p>
          <p className="text-xs text-amber-100/85 mt-1">{dominanceSummary}</p>
        </div>

        <div className="rounded-2xl p-4 bg-gradient-to-br from-[#4d2f18] via-[#3c2412] to-[#28170b] border border-white/[0.1]">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-amber-100/75">AVG. STRENGTH</p>
          <p className="text-2xl font-bold text-white font-mono tabular-nums mt-1">
            {avgStrength !== null ? `${avgStrength.toFixed(1)} / 100` : "0.0 / 100"}
          </p>
          <p className="text-xs text-amber-100/80 mt-1">{stocks.length} unique stocks</p>
        </div>
      </div>

      {/* Row 2: Buy Top 5 + Sell Top 5 + Selected Stock Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-stretch">
        {/* Buy blocks · Top 5 / Expandable to All */}
        <section className="lg:col-span-4 rounded-2xl border border-white/[0.08] bg-[#12100e] p-4 flex flex-col">
          <div className="flex items-center justify-between gap-2 pb-2.5 border-b border-white/[0.06]">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-[#3ee08f]" />
              <h3 className="text-xs font-semibold text-[#f5f2ef]">
                {showAllBuys ? `Buy blocks · All (${buyStocks.length})` : "Buy blocks · Top 5"}
              </h3>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-[#7d766f]">{buyStocks.length} total</span>
              {buyStocks.length > 5 && (
                <button
                  type="button"
                  aria-label={showAllBuys ? "Collapse buy blocks to top 5" : `Show all ${buyStocks.length} buy blocks`}
                  onClick={() => setShowAllBuys((v) => !v)}
                  className="text-[10px] font-medium text-[#3ee08f] hover:underline"
                >
                  {showAllBuys ? "Top 5" : `Show all ${buyStocks.length}`}
                </button>
              )}
            </div>
          </div>

          {visibleBuys.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-8 text-xs text-[#7d766f]">
              0 Buy Order Blocks
            </div>
          ) : (
            <div className={`overflow-x-auto mt-2 ${showAllBuys ? "max-h-[290px] overflow-y-auto pr-1" : ""}`}>
              <table className="w-full text-[11px] font-mono">
                <thead>
                  <tr className="text-[9.5px] uppercase text-[#7d766f] border-b border-white/[0.05]">
                    <th className="py-1.5 text-left font-medium">#</th>
                    <th className="py-1.5 text-left font-medium">Ticker</th>
                    <th className="py-1.5 text-right font-medium">LTP</th>
                    <th className="py-1.5 text-right font-medium">Chg</th>
                    <th className="py-1.5 text-right font-medium">Net Flow</th>
                    <th className="py-1.5 text-right font-medium">Strength</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.04]">
                  {visibleBuys.map((s, idx) => {
                    const selected = activeStock?.symbol === s.symbol;
                    return (
                      <tr
                        key={s.symbol}
                        onClick={() => onSelectSymbol(s.symbol)}
                        className={`cursor-pointer transition-colors ${
                          selected ? "bg-emerald-500/10" : "hover:bg-white/[0.03]"
                        }`}
                      >
                        <td className="py-2 text-[#7d766f]">{idx + 1}</td>
                        <td className="py-2 font-sans font-semibold text-[#f5f2ef]">{s.symbol}</td>
                        <td className="py-2 text-right text-[#d6cfc7] tabular-nums">
                          {s.lastPrice !== null ? s.lastPrice.toLocaleString("en-IN", { minimumFractionDigits: 2 }) : "—"}
                        </td>
                        <td className="py-2 text-right text-[#3ee08f] tabular-nums">
                          {s.changePct !== null ? `+${s.changePct.toFixed(2)}%` : "—"}
                        </td>
                        <td className="py-2 text-right text-[#3ee08f] tabular-nums">
                          {s.netFlowCr !== null ? `+${s.netFlowCr.toFixed(1)} Cr` : `Str ${s.flowStrength.toFixed(0)}`}
                        </td>
                        <td className="py-2 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <span className="w-10 h-1.5 rounded-full bg-white/[0.07] overflow-hidden">
                              <span
                                className="block h-full rounded-full bg-[#3ee08f]"
                                style={{ width: `${Math.min(100, s.flowStrength)}%` }}
                              />
                            </span>
                            <span className="text-[#f5f2ef] tabular-nums">{s.flowStrength.toFixed(1)}</span>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Sell blocks · Top 5 / Expandable to All */}
        <section className="lg:col-span-4 rounded-2xl border border-white/[0.08] bg-[#12100e] p-4 flex flex-col">
          <div className="flex items-center justify-between gap-2 pb-2.5 border-b border-white/[0.06]">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-[#f26b6b]" />
              <h3 className="text-xs font-semibold text-[#f5f2ef]">
                {showAllSells ? `Sell blocks · All (${sellStocks.length})` : "Sell blocks · Top 5"}
              </h3>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-[#7d766f]">{sellStocks.length} total</span>
              {sellStocks.length > 5 && (
                <button
                  type="button"
                  aria-label={showAllSells ? "Collapse sell blocks to top 5" : `Show all ${sellStocks.length} sell blocks`}
                  onClick={() => setShowAllSells((v) => !v)}
                  className="text-[10px] font-medium text-[#f26b6b] hover:underline"
                >
                  {showAllSells ? "Top 5" : `Show all ${sellStocks.length}`}
                </button>
              )}
            </div>
          </div>

          {visibleSells.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-8 text-xs text-[#7d766f]">
              0 Sell Order Blocks
            </div>
          ) : (
            <div className={`overflow-x-auto mt-2 ${showAllSells ? "max-h-[290px] overflow-y-auto pr-1" : ""}`}>
              <table className="w-full text-[11px] font-mono">
                <thead>
                  <tr className="text-[9.5px] uppercase text-[#7d766f] border-b border-white/[0.05]">
                    <th className="py-1.5 text-left font-medium">#</th>
                    <th className="py-1.5 text-left font-medium">Ticker</th>
                    <th className="py-1.5 text-right font-medium">LTP</th>
                    <th className="py-1.5 text-right font-medium">Chg</th>
                    <th className="py-1.5 text-right font-medium">Net Flow</th>
                    <th className="py-1.5 text-right font-medium">Strength</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.04]">
                  {visibleSells.map((s, idx) => {
                    const selected = activeStock?.symbol === s.symbol;
                    return (
                      <tr
                        key={s.symbol}
                        onClick={() => onSelectSymbol(s.symbol)}
                        className={`cursor-pointer transition-colors ${
                          selected ? "bg-rose-500/10" : "hover:bg-white/[0.03]"
                        }`}
                      >
                        <td className="py-2 text-[#7d766f]">{idx + 1}</td>
                        <td className="py-2 font-sans font-semibold text-[#f5f2ef]">{s.symbol}</td>
                        <td className="py-2 text-right text-[#d6cfc7] tabular-nums">
                          {s.lastPrice !== null ? s.lastPrice.toLocaleString("en-IN", { minimumFractionDigits: 2 }) : "—"}
                        </td>
                        <td className="py-2 text-right text-[#f26b6b] tabular-nums">
                          {s.changePct !== null ? `${s.changePct.toFixed(2)}%` : "—"}
                        </td>
                        <td className="py-2 text-right text-[#f26b6b] tabular-nums">
                          {s.netFlowCr !== null ? `${s.netFlowCr.toFixed(1)} Cr` : `Str ${s.flowStrength.toFixed(0)}`}
                        </td>
                        <td className="py-2 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <span className="w-10 h-1.5 rounded-full bg-white/[0.07] overflow-hidden">
                              <span
                                className="block h-full rounded-full bg-[#f26b6b]"
                                style={{ width: `${Math.min(100, s.flowStrength)}%` }}
                              />
                            </span>
                            <span className="text-[#f5f2ef] tabular-nums">{s.flowStrength.toFixed(1)}</span>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Right: Selected Stock Inspector Card */}
        <section
          data-testid="order-block-inspector"
          className="lg:col-span-4 rounded-2xl border border-white/[0.08] bg-[#12100e] p-4 flex flex-col justify-between space-y-3"
        >
          {!activeStock ? (
            <div className="flex-1 flex items-center justify-center py-8 text-xs text-[#7d766f]">
              Select a stock block to inspect
            </div>
          ) : (
            <>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-[#f5f2ef]">{activeStock.symbol}</h3>
                    <span className="text-[11px] font-mono text-[#7d766f]">{activeStock.exchange}</span>
                  </div>
                  <div className="flex items-baseline gap-2 mt-1">
                    <span className="text-xl font-bold text-[#f5f2ef] font-mono tabular-nums">
                      {activeStock.lastPrice !== null
                        ? `₹${activeStock.lastPrice.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
                        : "Price N/A"}
                    </span>
                    {activeStock.changePct !== null && (
                      <span
                        className={`text-xs font-mono font-semibold ${
                          activeStock.changePct >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"
                        }`}
                      >
                        {activeStock.changePct >= 0 ? "+" : ""}
                        {activeStock.changePct.toFixed(2)}%
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-1.5">
                  <span
                    className={`px-2.5 py-0.5 rounded-md text-[10px] font-bold uppercase ${
                      activeStock.side === "BUY" ? "bg-[#0f5e44] text-[#3ee08f]" : "bg-[#781b35] text-[#fda4af]"
                    }`}
                  >
                    {activeStock.side}
                  </span>
                  {onOpenDrawer && (
                    <button
                      type="button"
                      onClick={() => onOpenDrawer(activeStock)}
                      className="px-2 py-0.5 rounded-md bg-white/[0.05] hover:bg-white/[0.1] text-[10px] text-[#d6cfc7]"
                    >
                      Details
                    </button>
                  )}
                </div>
              </div>

              {/* Circular Flow Strength Ring */}
              <div className="flex items-center gap-4">
                <div className="relative w-20 h-20 shrink-0">
                  <svg viewBox="0 0 84 84" className="w-full h-full -rotate-90">
                    <circle cx="42" cy="42" r={strengthRing.radius} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="7" />
                    <circle
                      cx="42"
                      cy="42"
                      r={strengthRing.radius}
                      fill="none"
                      stroke="#e07b42"
                      strokeWidth="7"
                      strokeLinecap="round"
                      strokeDasharray={strengthRing.circumference}
                      strokeDashoffset={strengthRing.offset}
                    />
                  </svg>
                  <div className="absolute inset-0 flex items-center justify-center font-mono text-sm font-bold text-[#f5f2ef]">
                    {strengthRing.score.toFixed(1)}
                  </div>
                </div>
                <div className="space-y-0.5 text-xs">
                  <p className="text-[#8c857e]">Flow strength</p>
                  <p className="font-semibold text-[#f5f2ef]">
                    TF confirmation {activeAgree}/{activeTotalTf}
                  </p>
                  <p className="text-[11px] text-[#8c857e]">
                    Pattern:{" "}
                    <span className={activeStock.side === "BUY" ? "text-[#3ee08f]" : "text-[#f26b6b]"}>
                      {activeStock.classification}
                    </span>
                  </p>
                </div>
              </div>

              {/* Compact Timeframe Strip */}
              <div className="grid grid-cols-5 gap-1.5">
                {TIMEFRAMES.map((tf) => {
                  const active = tf === timeframe;
                  return (
                    <button
                      key={tf}
                      type="button"
                      onClick={() => onChangeTimeframe(tf)}
                      className={`py-1.5 rounded-lg text-[11px] font-mono border transition-colors ${
                        active
                          ? "bg-[#0f5e44]/60 border-[#3ee08f]/40 text-[#3ee08f] font-semibold"
                          : "bg-[#171412] border-white/[0.06] text-[#9c948c] hover:text-white"
                      }`}
                    >
                      {tf}
                    </button>
                  );
                })}
              </div>

              <div className="space-y-1.5 pt-1 border-t border-white/[0.06] text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-[#8c857e]">Est. net flow</span>
                  <span className={`font-mono font-semibold ${activeStock.side === "BUY" ? "text-[#3ee08f]" : "text-[#f26b6b]"}`}>
                    {formatCr(activeStock.netFlowCr)}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[#8c857e]">Data quality</span>
                  <span className="font-mono text-[#f19b65]">
                    {activeStock.verificationStatus === "VERIFIED_LIVE"
                      ? "Verified"
                      : mode === "preview"
                        ? "Illustrative Fixture"
                        : activeStock.verificationStatus}
                  </span>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      {/* Row 3: Sector Heatmap Compact + Flow vs Price + 3 Market Insights */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-stretch">
        {/* Compact Sector Heatmap · net flow */}
        <section className="lg:col-span-4 rounded-2xl border border-white/[0.08] bg-[#12100e] p-4 flex flex-col">
          <div className="flex items-center justify-between gap-2 pb-2.5 border-b border-white/[0.06]">
            <h3 className="text-xs font-semibold text-[#f5f2ef]">Sector heatmap · net flow</h3>
            {zoomedSector && (
              <button
                type="button"
                onClick={() => setZoomedSector(null)}
                className="text-[10px] text-[#f19b65] hover:underline"
              >
                Reset
              </button>
            )}
          </div>

          {sectorTiles.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-8 text-xs text-[#7d766f]">
              0 Sector Flows Recorded
            </div>
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mt-3">
              {sectorTiles.map((sec, idx) => {
                const net = sec.netFlowCr ?? 0;
                const isPos = net >= 0;
                const isMid = isPos && net < 500;
                const isZoomed = zoomedSector?.toUpperCase() === sec.sector.toUpperCase();
                const bg = !isPos
                  ? "bg-gradient-to-br from-[#ef4444]/85 to-[#dc2626]/80 text-white"
                  : isMid
                    ? "bg-gradient-to-br from-[#fb923c]/85 to-[#ea580c]/80 text-white"
                    : "bg-gradient-to-br from-[#10b981]/90 to-[#059669]/85 text-white";

                return (
                  <button
                    key={sec.sector}
                    type="button"
                    onClick={() => setZoomedSector(isZoomed ? null : sec.sector.toUpperCase())}
                    className={`rounded-xl p-2.5 text-left transition-transform hover:scale-[1.01] ${bg} ${
                      idx < 2 ? "sm:col-span-1" : ""
                    } ${isZoomed ? "ring-2 ring-[#fbbf24]" : ""}`}
                  >
                    <p className="text-[9.5px] font-bold uppercase tracking-wider opacity-90 truncate">
                      {sec.sector}
                    </p>
                    <p className="text-sm font-bold font-mono tabular-nums mt-1">
                      {sec.netFlowCr !== null ? `${net >= 0 ? "+" : "-"}${Math.abs(net).toFixed(0)} Cr` : "—"}
                    </p>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Flow vs price (timeframe) */}
        <section className="lg:col-span-5 rounded-2xl border border-white/[0.08] bg-[#12100e] p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between gap-2 pb-2 border-b border-white/[0.06]">
            <h3 className="text-xs font-semibold text-[#f5f2ef]">
              {activeStock ? `${activeStock.symbol} · Flow vs price (${timeframe})` : `Flow vs price (${timeframe})`}
            </h3>
            {hoveredBar && (
              <span className="text-[10px] font-mono text-[#f19b65]">
                {hoveredBar.t} · ₹{hoveredBar.price.toFixed(2)} · Vol {hoveredBar.vol}
              </span>
            )}
          </div>

          {!flowVsPriceChart ? (
            <div className="flex-1 flex items-center justify-center py-10 text-xs text-[#7d766f]">
              0 Historical Intraday Candles
            </div>
          ) : (
            <div className="mt-2">
              <svg viewBox={`0 0 ${flowVsPriceChart.width} ${flowVsPriceChart.height}`} className="w-full h-44 overflow-visible">
                <defs>
                  <linearGradient id="obPriceFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#f19b65" stopOpacity="0.32" />
                    <stop offset="100%" stopColor="#f19b65" stopOpacity="0.02" />
                  </linearGradient>
                </defs>
                {flowVsPriceChart.areaPath && <path d={flowVsPriceChart.areaPath} fill="url(#obPriceFill)" />}
                {flowVsPriceChart.bars.map((bar) => (
                  <rect
                    key={bar.idx}
                    x={bar.cx - bar.barW / 2}
                    y={bar.barY}
                    width={bar.barW}
                    height={bar.barH}
                    rx={3}
                    fill={bar.isBuyBar ? "#10b981" : "#f43f5e"}
                    opacity={hoverBarIdx === bar.idx ? 1 : 0.88}
                    onMouseEnter={() => setHoverBarIdx(bar.idx)}
                    onMouseLeave={() => setHoverBarIdx(null)}
                  />
                ))}
                {flowVsPriceChart.linePath && (
                  <path
                    d={flowVsPriceChart.linePath}
                    fill="none"
                    stroke="#f19b65"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                )}
              </svg>

              <div className="flex items-center gap-4 text-[10px] text-[#9c948c] mt-1">
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-sm bg-[#10b981]" />
                  Buy flow
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-sm bg-[#f43f5e]" />
                  Sell flow
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-sm bg-[#f19b65]" />
                  Price
                </span>
              </div>
            </div>
          )}
        </section>

        {/* Right: 3 Narrative Insight Cards */}
        <section className="lg:col-span-3 flex flex-col gap-2.5 justify-between">
          <div className="rounded-2xl border border-white/[0.08] bg-[#12100e] p-3.5 flex-1">
            <h4 className="text-xs font-semibold text-[#3ee08f]">Key buy activity</h4>
            <p className="text-[11px] text-[#b5ada5] mt-1 leading-relaxed">
              {buyStocks.length > 0
                ? `${buyStocks.slice(0, 3).map((s) => s.symbol).join(", ")} lead ${buyStocks.length} buy-side blocks with institutional accumulation.`
                : "No verified buy-side accumulation detected yet."}
            </p>
          </div>

          <div className="rounded-2xl border border-white/[0.08] bg-[#12100e] p-3.5 flex-1">
            <h4 className="text-xs font-semibold text-[#f26b6b]">Key sell activity</h4>
            <p className="text-[11px] text-[#b5ada5] mt-1 leading-relaxed">
              {sellStocks.length > 0
                ? `${sellStocks.slice(0, 3).map((s) => s.symbol).join(", ")} lead ${sellStocks.length} sell-side blocks under heavy outflow.`
                : "No verified sell-side distribution detected yet."}
            </p>
          </div>

          <div className="rounded-2xl border border-white/[0.08] bg-[#12100e] p-3.5 flex-1">
            <h4 className="text-xs font-semibold text-[#f19b65]">Market insight</h4>
            <p className="text-[11px] text-[#b5ada5] mt-1 leading-relaxed">
              {netFlowTotal !== null
                ? `${stocks.length} active blocks · Net flow ${formatCr(netFlowTotal)}; ${dominanceSummary.toLowerCase()}.`
                : stocks.length > 0
                  ? `${stocks.length} live blocks detected (${stocks.length >= MIN_OPERATIONAL_FLOOR ? "≥40 minimum satisfied" : `below ${MIN_OPERATIONAL_FLOOR}-stock target`}).`
                  : "Awaiting live persisted flow trades to compute directional net imbalance."}
            </p>
          </div>
        </section>
      </div>

      {/* Row 4: Full TradingView-Style Order Block Stock Heatmap Under the Dashboard */}
      <OrderBlockHeatmap
        stocks={stocks}
        selectedSymbol={activeStock?.symbol ?? ""}
        onSelectSymbol={onSelectSymbol}
        zoomedSector={zoomedSector}
        onChangeZoomedSector={setZoomedSector}
        mode={mode}
        onRequestPreview={() => onToggleMode("preview")}
      />
    </div>
  );
};
