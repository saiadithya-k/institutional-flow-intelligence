import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Maximize2, Minimize2, Sparkles, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useMotionEnabled } from "@/lib/motion";
import { compareFlowStocks, getAgreementCount } from "./flowOrdering";
import {
  FlowCanvasMetric,
  FlowSortField,
  FlowTimeframe,
  FlowWorkstationDataset,
  StockFlowItem,
} from "./types";

interface MarketFlowCanvasProps {
  dataset: FlowWorkstationDataset;
  selectedSymbol: string;
  onSelectSymbol?: (symbol: string) => void;
  hoveredSymbol?: string | null;
  onHoverSymbol?: (symbol: string | null) => void;
  sortBy?: FlowSortField;
  timeframe: FlowTimeframe;
  onChangeTimeframe: (tf: FlowTimeframe) => void;
  metric: FlowCanvasMetric;
  onChangeMetric: (m: FlowCanvasMetric) => void;
  onRequestPreview?: () => void;
  scaleLimit?: number;
  onChangeScaleLimit?: (limit: number) => void;
  embedded?: boolean;
}

interface MappedFlowItem {
  id: string;
  rank: number;
  stock: StockFlowItem;
  val: number;
  barY: number;
  barH: number;
  barW: number;
  endY: number;
  ctrl1Y: number;
  ctrl2Y: number;
}

function cubicBezierPoint(
  t: number,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  x3: number,
  y3: number
): { x: number; y: number } {
  const mt = 1 - t;
  const x = mt * mt * mt * x0 + 3 * mt * mt * t * x1 + 3 * mt * t * t * x2 + t * t * t * x3;
  const y = mt * mt * mt * y0 + 3 * mt * mt * t * y1 + 3 * mt * t * t * y2 + t * t * t * y3;
  return { x, y };
}

function formatAxisLabel(val: number, metric: FlowCanvasMetric): string {
  if (metric === "flow_strength") return `${Math.round(val)}`;
  const rounded = Math.abs(val) >= 100 ? Math.round(val).toLocaleString() : val.toFixed(0);
  return val >= 0 ? `+${rounded} Cr` : `${rounded} Cr`;
}

function formatCompactFlow(val: number, metric: FlowCanvasMetric, isBuy: boolean): string {
  const sign = isBuy ? "+" : "-";
  if (metric === "flow_strength") return `${Math.round(val)}`;
  if (Math.abs(val) >= 1000) return `${sign}₹${(val / 1000).toFixed(1)}k Cr`;
  return `${sign}₹${Math.round(val)} Cr`;
}

export const MarketFlowCanvas: React.FC<MarketFlowCanvasProps> = ({
  dataset,
  selectedSymbol,
  onSelectSymbol,
  hoveredSymbol = null,
  onHoverSymbol,
  sortBy = "agreement",
  timeframe,
  onChangeTimeframe,
  metric,
  onChangeMetric,
  onRequestPreview,
  scaleLimit = 20,
  onChangeScaleLimit,
  embedded = false,
}) => {
  const navigate = useNavigate();
  const motionEnabled = useMotionEnabled();
  const [fullscreen, setFullscreen] = useState(false);
  const [crosshairX, setCrosshairX] = useState<number | null>(null);
  const [particlePhase, setParticlePhase] = useState(0);
  const rafRef = useRef<number | null>(null);

  // Dynamic coordinate space expanding proportionally with rendered company rows (100% 1:1 unclipped!)
  const W = 860;
  const rawBuysCount = dataset.stocks.filter((s) => s.side === "BUY" && metric !== "sell_flow").slice(0, 50).length;
  const rawSellsCount = dataset.stocks.filter((s) => s.side === "SELL" && metric !== "buy_flow").slice(0, 50).length;
  const estBuyRows = Math.ceil(rawBuysCount / 4);
  const estSellRows = Math.ceil(rawSellsCount / 4);
  const H = rawBuysCount + rawSellsCount === 0
    ? 400
    : Math.max(520, (estBuyRows + estSellRows) * 84 + 120);
  const midY = Math.round(H / 2);
  const topPad = 24;
  const bottomPad = H - 24;
  const barLeftX = 52;
  const maxBarW = 104;
  const originX = 178;
  const rightX = 684;

  const { buyItems, sellItems, maxVal } = useMemo(() => {
    const valFn = (st: StockFlowItem) => {
      if (metric === "flow_strength") return st.flowStrength;
      if (metric === "buy_flow") return Math.abs(st.buyFlowCr ?? st.netFlowCr ?? st.flowStrength);
      if (metric === "sell_flow") return Math.abs(st.sellFlowCr ?? st.netFlowCr ?? st.flowStrength);
      return Math.abs(st.netFlowCr ?? st.flowStrength);
    };

    const buys = dataset.stocks
      .filter((s) => s.side === "BUY" && metric !== "sell_flow")
      .sort((a, b) => compareFlowStocks(a, b, sortBy))
      .slice(0, 50);

    const sells = dataset.stocks
      .filter((s) => s.side === "SELL" && metric !== "buy_flow")
      .sort((a, b) => compareFlowStocks(a, b, sortBy))
      .slice(0, 50);

    const peak = Math.max(1, ...buys.map(valFn), ...sells.map(valFn));

    const upperSpan = midY - 10 - topPad; // 186px
    const lowerSpan = bottomPad - (midY + 10); // 186px

    const buyBand = upperSpan / Math.max(1, buys.length);
    const buyBarH = Math.max(1.8, Math.min(9.5, buyBand * 0.78));

    const sellBand = lowerSpan / Math.max(1, sells.length);
    const sellBarH = Math.max(1.8, Math.min(9.5, sellBand * 0.78));

    const mappedBuys: MappedFlowItem[] = buys.map((st, idx) => {
      const v = valFn(st);
      const ratio = buys.length === 1 ? 0 : idx / Math.max(1, buys.length - 1);
      const endY = topPad + ratio * (upperSpan - 8);
      const barY = topPad + idx * buyBand + (buyBand - buyBarH) / 2;
      const barW = Math.max(8, (v / peak) * maxBarW);
      return {
        id: `b-${st.symbol}`,
        rank: idx + 1,
        stock: st,
        val: v,
        barY,
        barH: buyBarH,
        barW,
        endY,
        ctrl1Y: midY,
        ctrl2Y: midY - (midY - endY) * 0.28,
      };
    });

    const mappedSells: MappedFlowItem[] = sells.map((st, idx) => {
      const v = valFn(st);
      const ratio = sells.length === 1 ? 0 : idx / Math.max(1, sells.length - 1);
      const endY = bottomPad - ratio * (lowerSpan - 8);
      const barY = bottomPad - (idx + 1) * sellBand + (sellBand - sellBarH) / 2;
      const barW = Math.max(8, (v / peak) * maxBarW);
      return {
        id: `s-${st.symbol}`,
        rank: idx + 1,
        stock: st,
        val: v,
        barY,
        barH: sellBarH,
        barW,
        endY,
        ctrl1Y: midY,
        ctrl2Y: midY + (endY - midY) * 0.28,
      };
    });

    return { buyItems: mappedBuys, sellItems: mappedSells, maxVal: peak };
  }, [dataset.stocks, metric, sortBy]);

  const allMapped = useMemo(() => [...buyItems, ...sellItems], [buyItems, sellItems]);
  const hasFlowData = allMapped.length > 0;

  useEffect(() => {
    if (!motionEnabled || !hasFlowData) {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      return;
    }
    let last = performance.now();
    const tick = (now: number) => {
      if (now - last >= 33) {
        setParticlePhase((p) => (p + 0.0085) % 1);
        last = now;
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, [motionEnabled, hasFlowData]);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  // Prioritize hovered stock first, otherwise selected stock, for collaborative callout
  const focusItem =
    allMapped.find((m) => m.stock.symbol === hoveredSymbol) ??
    allMapped.find((m) => m.stock.symbol === selectedSymbol) ??
    allMapped[0] ??
    null;

  // Place crisp non-overlapping endpoint labels for EVERY curve given expanded canvas height
  const labelCandidates = useMemo(() => {
    const picked: MappedFlowItem[] = [];
    const checkAndPush = (item: MappedFlowItem) => {
      if (picked.some((p) => p.stock.symbol === item.stock.symbol)) return;
      if (picked.some((p) => Math.abs(p.endY - item.endY) < 11.5 && item.stock.symbol !== focusItem?.stock.symbol)) return;
      picked.push(item);
    };
    if (focusItem) checkAndPush(focusItem);
    for (const b of buyItems) checkAndPush(b);
    for (const s of sellItems) checkAndPush(s);
    return picked;
  }, [buyItems, sellItems, focusItem]);

  const topBuyEnvelope = buyItems[0];
  const bottomSellEnvelope = sellItems[0];

  const yAxisTicks = [
    { y: topPad + 6, val: maxVal },
    { y: topPad + (midY - topPad) * 0.5, val: maxVal * 0.5 },
    { y: midY, val: 0 },
    { y: midY + (bottomPad - midY) * 0.5, val: -maxVal * 0.5 },
    { y: bottomPad - 4, val: -maxVal },
  ];

  const baseLineOpacity = Math.max(0.28, Math.min(0.75, 16 / Math.max(12, Math.max(buyItems.length, sellItems.length))));
  const baseLineWidth = Math.max(0.85, Math.min(1.65, 28 / Math.max(14, Math.max(buyItems.length, sellItems.length))));

  const canvasCard = (
    <section
      className={`${embedded && !fullscreen ? "bg-transparent" : "flow-hero-shell"} p-4 flex flex-col justify-between ${
        fullscreen ? "w-full h-full" : hasFlowData ? "h-full" : "h-full min-h-[380px]"
      }`}
    >
      {/* Header + Scale / Metric / Timeframe Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-white/[0.065]">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-semibold tracking-wide text-[#f5f2ef]">
            Live Market-Flow Canvas
          </h2>
          {hasFlowData && (
            <span className="px-2 py-0.5 rounded-full bg-white/[0.04] border border-white/[0.08] text-[9px] font-mono text-[#b5ada5]">
              {buyItems.length}+{sellItems.length} Scaled 1:1
            </span>
          )}
          {dataset.mode === "preview" && onChangeScaleLimit && (
            <div className="flow-pill-dock p-0.5 inline-flex items-center text-[9px] font-mono" aria-label="Scale Companies">
              {[20, 25, 35, 50].map((n) => (
                <button
                  key={n}
                  type="button"
                  onClick={() => onChangeScaleLimit(n)}
                  className={`px-2 py-0.5 rounded-full transition-all ${
                    scaleLimit === n
                      ? "bg-[#e07b42]/25 text-[#f19b65] border border-[#e07b42]/40 font-semibold"
                      : "text-[#857e76] hover:text-[#f5f2ef] border border-transparent"
                  }`}
                >
                  Top {n}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <div className="flow-pill-dock p-0.5 inline-flex text-[10px]">
            {(
              [
                ["net_flow", "Net Flow"],
                ["buy_flow", "Buy Flow"],
                ["sell_flow", "Sell Flow"],
                ["flow_strength", "Strength"],
              ] as const
            ).map(([id, lbl]) => (
              <button
                key={id}
                type="button"
                onClick={() => onChangeMetric(id)}
                className={`px-2.5 py-0.5 rounded-full transition-all duration-200 ${
                  metric === id
                    ? "bg-[#221e1a] text-[#f5f2ef] font-semibold"
                    : "text-[#857e76] hover:text-[#f5f2ef]"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div className="flow-pill-dock p-0.5 inline-flex text-[10px] font-mono">
            {(["1m", "5m", "15m", "1h", "1d"] as const).map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => onChangeTimeframe(tf)}
                className={`px-1.5 py-0.5 rounded-full transition-all ${
                  timeframe === tf
                    ? "bg-[#e07b42]/25 text-[#f19b65] font-semibold border border-[#e07b42]/35"
                    : "text-[#857e76] hover:text-[#f5f2ef] border border-transparent"
                }`}
              >
                {tf}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            aria-label={fullscreen ? "Exit canvas fullscreen" : "Expand canvas fullscreen"}
            className="h-6 px-2.5 rounded-full bg-[#0d0c0b]/90 border border-white/[0.09] text-[#b5ada5] hover:text-[#f5f2ef] hover:border-[#e07b42]/40 flex items-center gap-1 text-[10px]"
          >
            {fullscreen ? <Minimize2 className="w-3 h-3" /> : <Maximize2 className="w-3 h-3" />}
            <span>{fullscreen ? "Exit" : "Fullscreen"}</span>
          </button>
        </div>
      </div>

      {/* Main SVG Synchronized Visualization */}
      <div className="relative flex-1 my-2 rounded-2xl bg-[#0b0a09]/95 border border-white/[0.05] overflow-hidden min-h-0">
        <div className="pointer-events-none absolute -top-16 left-[18%] w-64 h-64 rounded-full bg-emerald-500/[0.05] blur-3xl flow-ambient-aura" />
        <div className="pointer-events-none absolute -bottom-16 left-[24%] w-64 h-64 rounded-full bg-rose-500/[0.05] blur-3xl flow-ambient-aura" />

        {!hasFlowData ? (
          <div className="relative w-full h-full flex flex-col items-center justify-center text-center px-6 py-8">
            <svg
              viewBox="0 0 800 220"
              preserveAspectRatio="none"
              className="absolute inset-0 w-full h-full opacity-30 pointer-events-none"
            >
              <defs>
                <linearGradient id="emptyBuyArcGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#e07b42" stopOpacity="0.25" />
                  <stop offset="100%" stopColor="#3ee08f" stopOpacity="0.55" />
                </linearGradient>
                <linearGradient id="emptySellArcGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#e07b42" stopOpacity="0.25" />
                  <stop offset="100%" stopColor="#f26b6b" stopOpacity="0.55" />
                </linearGradient>
              </defs>
              {[1, 2, 3, 4].map((k) => (
                <path
                  key={`eb-${k}`}
                  d={`M 155 110 C 310 110, 520 ${95 - k * 14}, 775 ${92 - k * 20}`}
                  fill="none"
                  stroke="url(#emptyBuyArcGrad)"
                  strokeWidth="1.2"
                  strokeDasharray="5 5"
                />
              ))}
              {[1, 2, 3, 4].map((k) => (
                <path
                  key={`es-${k}`}
                  d={`M 155 110 C 310 110, 520 ${125 + k * 14}, 775 ${128 + k * 20}`}
                  fill="none"
                  stroke="url(#emptySellArcGrad)"
                  strokeWidth="1.2"
                  strokeDasharray="5 5"
                />
              ))}
              <circle cx="155" cy="110" r="4" fill="#e07b42" opacity="0.7" />
            </svg>

            <div className="relative z-10 max-w-sm space-y-3">
              <h3 className="text-sm font-semibold text-[#f5f2ef] tracking-tight">
                0 Intraday Flow Streams
              </h3>
              <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1">
                {onRequestPreview && (
                  <button
                    type="button"
                    onClick={onRequestPreview}
                    className="flow-cta-glow inline-flex items-center gap-1.5 px-4 py-1.5 rounded-full text-[#0b0a09] font-semibold text-xs"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    Preview 20+20
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => navigate("/providers")}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#161412]/90 border border-white/[0.11] text-[#d6cfc7] hover:text-[#f5f2ef] text-xs font-medium transition-all"
                >
                  Ingestion <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* Interactive Synchronized Focus Telemetry Pill (Links Active Stock Card <-> Graph) */}
            {focusItem && (
              <div className="absolute top-3 left-[24%] z-10 bg-[#141210]/90 backdrop-blur-xl border border-white/[0.12] rounded-2xl px-3.5 py-2 text-[10px] font-mono space-y-1 min-w-[215px] shadow-[0_14px_34px_-10px_rgba(0,0,0,0.85),inset_0_1px_0_rgba(255,255,255,0.08)]">
                <div className="flex items-center justify-between gap-3 border-b border-white/[0.08] pb-1">
                  <span className="font-sans font-semibold text-[#f5f2ef] text-[11px]">
                    #{focusItem.rank} {focusItem.stock.symbol}
                  </span>
                  <span
                    className={`px-1.5 py-0.5 rounded-full text-[9px] font-semibold ${
                      focusItem.stock.side === "BUY"
                        ? "bg-emerald-500/15 text-[#3ee08f]"
                        : "bg-rose-500/15 text-[#f26b6b]"
                    }`}
                  >
                    {focusItem.stock.side === "BUY" ? "PROFIT FLOW" : "LOSS FLOW"}
                  </span>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-[#857e76]">Capital Flow</span>
                  <span className={focusItem.stock.side === "BUY" ? "text-[#3ee08f] font-semibold" : "text-[#f26b6b] font-semibold"}>
                    {formatAxisLabel(focusItem.stock.side === "BUY" ? focusItem.val : -focusItem.val, metric)}
                  </span>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-[#857e76]">Move / MTF</span>
                  <span className="text-[#f5f2ef]">
                    {focusItem.stock.changePct !== null ? `${focusItem.stock.changePct >= 0 ? "+" : ""}${focusItem.stock.changePct}%` : "—"} ·{" "}
                    {getAgreementCount(focusItem.stock)}/{Math.max(1, focusItem.stock.timeframeBreakdown.length)} TF
                  </span>
                </div>
              </div>
            )}

            {/* Dynamic Capital Flow Summary Pills Matched to Filtered Universe */}
            {buyItems.length > 0 && (
              <div className="pointer-events-none absolute left-[24%] bottom-[52%] z-10 px-3 py-1.5 rounded-2xl bg-gradient-to-br from-emerald-500/18 via-teal-500/5 to-transparent backdrop-blur-md border border-[#3ee08f]/30 text-[10px] shadow-lg">
                <span className="text-[#f5f2ef] font-semibold block">
                  {buyItems.length} Profit · {dataset.buyFlowCr !== null ? `+₹${Math.round(dataset.buyFlowCr).toLocaleString()} Cr` : ""}
                </span>
                <span className="text-[#3ee08f] font-mono">
                  {dataset.flowBalanceBuyPct !== null ? `${dataset.flowBalanceBuyPct}%` : "—"}
                </span>
              </div>
            )}

            {sellItems.length > 0 && (
              <div className="pointer-events-none absolute left-[24%] bottom-6 z-10 px-3 py-1.5 rounded-2xl bg-gradient-to-br from-rose-500/18 via-[#e07b42]/5 to-transparent backdrop-blur-md border border-[#f26b6b]/30 text-[10px] shadow-lg">
                <span className="text-[#f5f2ef] font-semibold block">
                  {sellItems.length} Loss · {dataset.sellFlowCr !== null ? `-₹${Math.round(dataset.sellFlowCr).toLocaleString()} Cr` : ""}
                </span>
                <span className="text-[#f26b6b] font-mono">
                  {dataset.flowBalanceBuyPct !== null ? `${(100 - dataset.flowBalanceBuyPct).toFixed(1)}%` : "—"}
                </span>
              </div>
            )}

            <svg
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="xMidYMid meet"
              className="w-full h-full"
              style={!fullscreen && hasFlowData ? { minHeight: `${Math.min(1800, H * 0.9)}px` } : undefined}
              onMouseMove={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                const pctX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                setCrosshairX(pctX);
              }}
              onMouseLeave={() => {
                setCrosshairX(null);
                onHoverSymbol?.(null);
              }}
            >
              <defs>
                <linearGradient id="buyDepthGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#0f766e" stopOpacity="0.7" />
                  <stop offset="60%" stopColor="#10b981" stopOpacity="0.88" />
                  <stop offset="100%" stopColor="#6ee7b7" stopOpacity="0.98" />
                </linearGradient>
                <linearGradient id="sellDepthGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#9f1239" stopOpacity="0.7" />
                  <stop offset="60%" stopColor="#f43f5e" stopOpacity="0.88" />
                  <stop offset="100%" stopColor="#fda4af" stopOpacity="0.98" />
                </linearGradient>

                <linearGradient id="buyFanWash" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#e07b42" stopOpacity="0.06" />
                  <stop offset="45%" stopColor="#2dd4bf" stopOpacity="0.16" />
                  <stop offset="100%" stopColor="#3ee08f" stopOpacity="0.24" />
                </linearGradient>
                <linearGradient id="sellFanWash" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#e07b42" stopOpacity="0.06" />
                  <stop offset="45%" stopColor="#fb7185" stopOpacity="0.16" />
                  <stop offset="100%" stopColor="#f43f5e" stopOpacity="0.24" />
                </linearGradient>

                <linearGradient id="buyStreamGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#f19b65" stopOpacity="0.55" />
                  <stop offset="32%" stopColor="#2dd4bf" stopOpacity="0.72" />
                  <stop offset="100%" stopColor="#3ee08f" stopOpacity="0.82" />
                </linearGradient>
                <linearGradient id="sellStreamGrad" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#f19b65" stopOpacity="0.55" />
                  <stop offset="32%" stopColor="#fb7185" stopOpacity="0.72" />
                  <stop offset="100%" stopColor="#f43f5e" stopOpacity="0.82" />
                </linearGradient>

                <filter id="particleGlow" x="-60%" y="-60%" width="220%" height="220%">
                  <feGaussianBlur stdDeviation="2.4" result="blur" />
                  <feMerge>
                    <feMergeNode in="blur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              </defs>

              {/* Dynamic Auto-Scaled Y-Axis Gridlines */}
              {yAxisTicks.map((tick, idx) => (
                <g key={`ytick-${idx}`}>
                  <line
                    x1={50}
                    x2={rightX}
                    y1={tick.y}
                    y2={tick.y}
                    stroke={idx === 2 ? "rgba(255,255,255,0.16)" : "rgba(255,255,255,0.045)"}
                    strokeDasharray={idx === 2 ? "3 3" : "2 4"}
                  />
                  <text x={4} y={tick.y + 3} fill="#7d766f" fontSize="8.5" fontFamily="monospace">
                    {tick.val === 0 ? "0" : formatAxisLabel(tick.val, metric)}
                  </text>
                </g>
              ))}

              {/* Vertical Inflection Crosshair at originX (10:30 mark) */}
              <line
                x1={originX}
                x2={originX}
                y1={14}
                y2={H - 12}
                stroke="rgba(255,255,255,0.14)"
                strokeDasharray="3 3"
              />

              {/* Volumetric Fan Canopy Washes */}
              {topBuyEnvelope && (
                <path
                  d={`M ${originX} ${midY} C ${originX + 165} ${midY}, ${originX + 345} ${topBuyEnvelope.ctrl2Y}, ${rightX} ${topBuyEnvelope.endY} L ${rightX} ${midY} Z`}
                  fill="url(#buyFanWash)"
                  className="pointer-events-none"
                />
              )}
              {bottomSellEnvelope && (
                <path
                  d={`M ${originX} ${midY} C ${originX + 165} ${midY}, ${originX + 345} ${bottomSellEnvelope.ctrl2Y}, ${rightX} ${bottomSellEnvelope.endY} L ${rightX} ${midY} Z`}
                  fill="url(#sellFanWash)"
                  className="pointer-events-none"
                />
              )}

              {/* 1:1 Paired Left Volume Bars + Sweeping Curves */}
              {allMapped.map((item, idx) => {
                const isBuy = item.stock.side === "BUY";
                const isFocused = focusItem?.stock.symbol === item.stock.symbol;
                const isHovered = hoveredSymbol === item.stock.symbol;
                const hasHover = hoveredSymbol !== null;

                const curveOpacity = hasHover
                  ? isHovered
                    ? 1
                    : 0.14
                  : isFocused
                    ? 0.98
                    : baseLineOpacity;

                const barOpacity = hasHover
                  ? isHovered
                    ? 1
                    : 0.25
                  : isFocused
                    ? 1
                    : 0.86;

                const d = `M ${originX} ${midY} C ${originX + 165} ${item.ctrl1Y}, ${originX + 345} ${item.ctrl2Y}, ${rightX} ${item.endY}`;
                const strokeColor = isBuy
                  ? isFocused
                    ? "#6ee7b7"
                    : "url(#buyStreamGrad)"
                  : isFocused
                    ? "#fda4af"
                    : "url(#sellStreamGrad)";

                const showParticle = motionEnabled && (isFocused || idx % 3 === 0);
                const pt = showParticle
                  ? cubicBezierPoint(
                      (particlePhase + idx * 0.065) % 1,
                      originX,
                      midY,
                      originX + 165,
                      item.ctrl1Y,
                      originX + 345,
                      item.ctrl2Y,
                      rightX,
                      item.endY
                    )
                  : null;

                return (
                  <g
                    key={item.id}
                    data-symbol={item.stock.symbol}
                    onMouseEnter={() => onHoverSymbol?.(item.stock.symbol)}
                    onClick={() => onSelectSymbol?.(item.stock.symbol)}
                    className="cursor-pointer"
                  >
                    <rect
                      data-testid="flow-depth-bar"
                      x={barLeftX}
                      y={item.barY}
                      width={item.barW}
                      height={item.barH}
                      rx={Math.min(3, item.barH / 2)}
                      fill={isBuy ? "url(#buyDepthGrad)" : "url(#sellDepthGrad)"}
                      fillOpacity={barOpacity}
                      stroke={isFocused ? "#f5f2ef" : "none"}
                      strokeWidth={isFocused ? 0.9 : 0}
                    />

                    {/* Focused Bar Active Beacon Pin */}
                    {isFocused && (
                      <circle
                        cx={barLeftX + item.barW + 5}
                        cy={item.barY + item.barH / 2}
                        r={2.5}
                        fill="#f19b65"
                      />
                    )}

                    <path
                      data-testid="flow-curve-line"
                      d={d}
                      fill="none"
                      stroke={strokeColor}
                      strokeWidth={isFocused ? 2.8 : baseLineWidth}
                      strokeOpacity={curveOpacity}
                    />

                    {pt && (
                      <circle
                        cx={pt.x}
                        cy={pt.y}
                        r={isFocused ? 3.4 : 2.0}
                        fill={isBuy ? "#6ee7b7" : "#fda4af"}
                        filter="url(#particleGlow)"
                        opacity={0.92}
                      />
                    )}
                  </g>
                );
              })}

              {/* Direct On-Canvas Endpoint Ticker & Capital Badges (Linking Graph Right Into Grid!) */}
              {labelCandidates.map((item) => {
                const isBuy = item.stock.side === "BUY";
                const isFocused = focusItem?.stock.symbol === item.stock.symbol;
                const fillText = isFocused
                  ? "#f5f2ef"
                  : isBuy
                    ? "#6ee7b7"
                    : "#fda4af";

                return (
                  <g
                    key={`lbl-${item.id}`}
                    onMouseEnter={() => onHoverSymbol?.(item.stock.symbol)}
                    onClick={() => onSelectSymbol?.(item.stock.symbol)}
                    className="cursor-pointer"
                  >
                    <circle
                      cx={rightX}
                      cy={item.endY}
                      r={isFocused ? 3.8 : 2.2}
                      fill={isFocused ? "#f19b65" : fillText}
                    />
                    {isFocused && (
                      <line
                        x1={rightX + 4}
                        x2={W - 6}
                        y1={item.endY}
                        y2={item.endY}
                        stroke={isBuy ? "#3ee08f" : "#f26b6b"}
                        strokeOpacity={0.35}
                        strokeDasharray="2 2"
                      />
                    )}
                    <text
                      x={rightX + 7}
                      y={item.endY + 3}
                      fill={fillText}
                      fontSize={isFocused ? "9.5" : "8.5"}
                      fontWeight={isFocused ? "700" : "500"}
                      fontFamily="monospace"
                    >
                      #{item.rank} {item.stock.symbol} {formatCompactFlow(item.val, metric, isBuy)}
                    </text>
                  </g>
                );
              })}

              {/* Glowing Inflection Node */}
              {motionEnabled && (
                <circle
                  cx={originX}
                  cy={midY}
                  r={11}
                  fill="none"
                  stroke="#e07b42"
                  strokeWidth={1.3}
                  className="flow-origin-pulse"
                />
              )}
              <circle cx={originX} cy={midY} r={5} fill="#f5f2ef" fillOpacity={0.95} />
              <circle cx={originX} cy={midY} r={9} fill="none" stroke="#e07b42" strokeOpacity={0.55} strokeWidth={1.2} />

              {/* Crosshair */}
              {crosshairX !== null && crosshairX >= 50 && crosshairX <= rightX && (
                <line
                  x1={crosshairX}
                  x2={crosshairX}
                  y1={14}
                  y2={H - 12}
                  stroke="#e07b42"
                  strokeOpacity={0.42}
                  strokeDasharray="3 3"
                />
              )}
            </svg>
          </>
        )}
      </div>

      {/* Bottom Time-Axis */}
      <div className="flex items-center justify-between text-[10px] font-mono text-[#7d766f] px-1">
        <span>09:15</span>
        <span>10:30</span>
        <span>11:45</span>
        <span>13:00</span>
        <span>14:15</span>
        <span>15:30</span>
      </div>
    </section>
  );

  if (fullscreen) {
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Fullscreen Market-Flow Canvas"
        className="fixed inset-0 z-50 bg-black/92 backdrop-blur-md p-4 flex flex-col"
      >
        <button
          type="button"
          onClick={() => setFullscreen(false)}
          aria-label="Close fullscreen canvas"
          className="self-end mb-2 px-3.5 py-1.5 rounded-full bg-[#141210] border border-white/[0.14] text-xs text-[#f5f2ef] flex items-center gap-1.5 hover:border-[#e07b42]"
        >
          <X className="w-3.5 h-3.5" /> Close (ESC)
        </button>
        <div className="flex-1 min-h-0">{canvasCard}</div>
      </div>
    );
  }

  return canvasCard;
};
