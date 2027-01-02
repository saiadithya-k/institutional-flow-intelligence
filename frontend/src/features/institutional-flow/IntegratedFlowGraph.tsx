import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Minimize2, Sparkles, X } from "lucide-react";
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

interface IntegratedFlowGraphProps {
  dataset: FlowWorkstationDataset;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  hoveredSymbol: string | null;
  onHoverSymbol: (symbol: string | null) => void;
  sortBy: FlowSortField;
  timeframe: FlowTimeframe;
  metric: FlowCanvasMetric;
  onRequestPreview: () => void;
  fullscreen: boolean;
  onCloseFullscreen: () => void;
}

interface Pt {
  x: number;
  y: number;
}

interface MappedFlowNode {
  id: string;
  rank: number;
  stock: StockFlowItem;
  val: number;
  barY: number;
  barH: number;
  barW: number;
  endY: number;
  waypoints: Pt[];
  pathD: string;
  speedMul: number;
  phaseOffsets: [number, number];
}

function formatAxisLabel(val: number, metric: FlowCanvasMetric): string {
  if (metric === "flow_strength") return `${Math.round(Math.abs(val))}`;
  const rounded = Math.abs(val) >= 100 ? Math.round(val).toLocaleString() : val.toFixed(0);
  return val >= 0 ? `+${rounded} Cr` : `${rounded} Cr`;
}

function formatShortFlow(val: number, metric: FlowCanvasMetric, isBuy: boolean): string {
  const sign = isBuy ? "+" : "-";
  if (metric === "flow_strength") return `${Math.round(val)}`;
  if (Math.abs(val) >= 1000) return `${sign}₹${(val / 1000).toFixed(1)}k`;
  return `${sign}₹${Math.round(val)}`;
}

function symbolHash(sym: string): number {
  let h = 2166136261;
  for (let i = 0; i < sym.length; i++) {
    h ^= sym.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

/**
 * Generates an organic multi-waypoint trajectory path (subtle intraday waviness matching fluid flow strands)
 * starting strictly horizontal from (x0, y0) and arriving smoothly at (xEnd, yEnd).
 */
function buildOrganicWaypoints(
  x0: number,
  y0: number,
  xEnd: number,
  yEnd: number,
  seed: number,
  amplitude: number,
  steps = 11
): Pt[] {
  const pts: Pt[] = [];
  const dy = yEnd - y0;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const x = x0 + t * (xEnd - x0);
    // Horizontal-tangent S-bloom envelope (t^2.15 * (1 + ...)) so streams merge tightly out of center-left origin
    const envelope = Math.pow(t, 2.05);
    // Zero perturbation at endpoints (t=0 and t=1), organic market jitter in middle
    const bell = Math.sin(Math.PI * t);
    const wave1 = Math.sin(t * 11.5 + (seed % 31) * 0.43);
    const wave2 = Math.cos(t * 19.3 + ((seed >> 3) % 23) * 0.61);
    const stepShift = ((seed >> (i % 8)) % 5) - 2;
    const wobble = (wave1 * 0.55 + wave2 * 0.3 + stepShift * 0.15) * amplitude * bell * (0.35 + 0.65 * t);
    const y = y0 + dy * envelope + wobble;
    pts.push({ x, y });
  }
  return pts;
}

function waypointsToSmoothSvgPath(pts: Pt[]): string {
  if (pts.length < 2) return "";
  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const midX = (pts[i].x + pts[i + 1].x) / 2;
    const midY = (pts[i].y + pts[i + 1].y) / 2;
    d += ` Q ${pts[i].x.toFixed(1)} ${pts[i].y.toFixed(1)}, ${midX.toFixed(1)} ${midY.toFixed(1)}`;
  }
  const last = pts[pts.length - 1];
  d += ` L ${last.x.toFixed(1)} ${last.y.toFixed(1)}`;
  return d;
}

function sampleWaypoints(pts: Pt[], t: number): Pt {
  if (pts.length === 0) return { x: 0, y: 0 };
  if (pts.length === 1) return pts[0];
  const clamped = Math.max(0, Math.min(0.9999, t));
  const scaled = clamped * (pts.length - 1);
  const i = Math.floor(scaled);
  const frac = scaled - i;
  const a = pts[i];
  const b = pts[Math.min(i + 1, pts.length - 1)];
  return {
    x: a.x + (b.x - a.x) * frac,
    y: a.y + (b.y - a.y) * frac,
  };
}

export const IntegratedFlowGraph: React.FC<IntegratedFlowGraphProps> = ({
  dataset,
  selectedSymbol,
  onSelectSymbol,
  hoveredSymbol,
  onHoverSymbol,
  sortBy,
  metric,
  onRequestPreview,
  fullscreen,
  onCloseFullscreen,
}) => {
  const navigate = useNavigate();
  const isLive = dataset.mode === "live";
  // Live data has strength scores and no money amounts, so the scale must not say Cr.
  const scaleMetric: FlowCanvasMetric = dataset.stocks.some((s) => s.netFlowCr !== null) ? metric : "flow_strength";
  const motionEnabled = useMotionEnabled();
  const [crosshairX, setCrosshairX] = useState<number | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const rafRef = useRef<number | null>(null);

  // Origin anchored strictly at the left end of the center baseline (x = 56)
  // Depth bars occupy [56..148], wavy curves sweep [56..584], vertical 1-by-1 stock stack [588..990]
  const W = 1000;
  const originX = 56;
  const barLeftX = 56;
  const maxBarW = 92;
  const curveEndX = 584;

  const buysRaw = useMemo(
    () =>
      dataset.stocks
        .filter((s) => s.side === "BUY" && metric !== "sell_flow")
        .sort((a, b) => compareFlowStocks(a, b, sortBy))
        .slice(0, 50),
    [dataset.stocks, metric, sortBy]
  );

  const sellsRaw = useMemo(
    () =>
      dataset.stocks
        .filter((s) => s.side === "SELL" && metric !== "buy_flow")
        .sort((a, b) => compareFlowStocks(a, b, sortBy))
        .slice(0, 50),
    [dataset.stocks, metric, sortBy]
  );

  // Compact vertical pitch so 1-by-1 ordered stack stays streamlined (~820px for 20+20)
  const totalRendered = buysRaw.length + sellsRaw.length;
  const rowPitch = totalRendered > 65 ? 18 : 20.5;
  const H =
    totalRendered === 0
      ? 360
      : Math.max(460, totalRendered * rowPitch + (buysRaw.length > 0 && sellsRaw.length > 0 ? 54 : 36));

  const topPad = 18;
  const bottomPad = H - 18;

  const midY = useMemo(() => {
    if (buysRaw.length > 0 && sellsRaw.length === 0) return bottomPad - 10;
    if (sellsRaw.length > 0 && buysRaw.length === 0) return topPad + 10;
    if (buysRaw.length === 0 && sellsRaw.length === 0) return Math.round(H / 2);
    const ratio = buysRaw.length / Math.max(1, totalRendered);
    return Math.round(topPad + ratio * (bottomPad - topPad));
  }, [buysRaw.length, sellsRaw.length, totalRendered, topPad, bottomPad, H]);

  const { buyItems, sellItems, ambientFilaments, maxVal } = useMemo(() => {
    const valFn = (st: StockFlowItem) => {
      if (metric === "flow_strength") return st.flowStrength;
      if (metric === "buy_flow") return Math.abs(st.buyFlowCr ?? st.netFlowCr ?? st.flowStrength);
      if (metric === "sell_flow") return Math.abs(st.sellFlowCr ?? st.netFlowCr ?? st.flowStrength);
      return Math.abs(st.netFlowCr ?? st.flowStrength);
    };

    const peak = Math.max(1, ...buysRaw.map(valFn), ...sellsRaw.map(valFn));

    const upperSpan = Math.max(40, midY - 12 - topPad);
    const lowerSpan = Math.max(40, bottomPad - (midY + 12));

    const buyBand = upperSpan / Math.max(1, buysRaw.length);
    const buyBarH = Math.max(1.8, Math.min(9.5, buyBand * 0.72));

    const sellBand = lowerSpan / Math.max(1, sellsRaw.length);
    const sellBarH = Math.max(1.8, Math.min(9.5, sellBand * 0.72));

    const mappedBuys: MappedFlowNode[] = buysRaw.map((st, idx) => {
      const v = valFn(st);
      const yPos = topPad + (idx + 0.5) * buyBand;
      const barW = Math.max(8, (v / peak) * maxBarW);
      const h = symbolHash(st.symbol);
      const waypoints = buildOrganicWaypoints(originX, midY, curveEndX, yPos, h, isLive ? 0 : 8.5, 11);
      // Calm, restrained 30-40% electron drift speed
      const speedMul = 0.085 + (h % 13) * 0.006;
      const baseOff = ((h >> 4) % 100) / 100;
      return {
        id: `b-${st.symbol}`,
        rank: idx + 1,
        stock: st,
        val: v,
        barY: yPos - buyBarH / 2,
        barH: buyBarH,
        barW,
        endY: yPos,
        waypoints,
        pathD: waypointsToSmoothSvgPath(waypoints),
        speedMul,
        phaseOffsets: [baseOff, (baseOff + 0.48) % 1],
      };
    });

    const mappedSells: MappedFlowNode[] = sellsRaw.map((st, idx) => {
      const v = valFn(st);
      const yPos = bottomPad - (idx + 0.5) * sellBand;
      const barW = Math.max(8, (v / peak) * maxBarW);
      const h = symbolHash(st.symbol);
      const waypoints = buildOrganicWaypoints(originX, midY, curveEndX, yPos, h, isLive ? 0 : 8.5, 11);
      const speedMul = 0.085 + (h % 13) * 0.006;
      const baseOff = ((h >> 5) % 100) / 100;
      return {
        id: `s-${st.symbol}`,
        rank: idx + 1,
        stock: st,
        val: v,
        barY: yPos - sellBarH / 2,
        barH: sellBarH,
        barW,
        endY: yPos,
        waypoints,
        pathD: waypointsToSmoothSvgPath(waypoints),
        speedMul,
        phaseOffsets: [baseOff, (baseOff + 0.51) % 1],
      };
    });

    // Random organic light-green / soft rose trajectory filaments weaving across the canvas (inspired by fluid texture)
    const filaments: Array<{ id: string; side: "BUY" | "SELL"; d: string; opacity: number }> = [];
    if (!isLive && mappedBuys.length > 0) {
      for (let k = 0; k < 14; k++) {
        const yEnd = topPad + ((k + 0.35) / 14) * upperSpan;
        const pts = buildOrganicWaypoints(originX, midY, curveEndX - 10, yEnd, 9137 + k * 7919, 13.5, 13);
        filaments.push({
          id: `amb-b-${k}`,
          side: "BUY",
          d: waypointsToSmoothSvgPath(pts),
          opacity: 0.14 + (k % 4) * 0.04,
        });
      }
    }
    if (!isLive && mappedSells.length > 0) {
      for (let k = 0; k < 14; k++) {
        const yEnd = bottomPad - ((k + 0.35) / 14) * lowerSpan;
        const pts = buildOrganicWaypoints(originX, midY, curveEndX - 10, yEnd, 5413 + k * 6131, 13.5, 13);
        filaments.push({
          id: `amb-s-${k}`,
          side: "SELL",
          d: waypointsToSmoothSvgPath(pts),
          opacity: 0.12 + (k % 4) * 0.035,
        });
      }
    }

    return { buyItems: mappedBuys, sellItems: mappedSells, ambientFilaments: filaments, maxVal: peak };
  }, [buysRaw, sellsRaw, metric, midY, topPad, bottomPad, isLive]);

  const allMapped = useMemo(() => [...buyItems, ...sellItems], [buyItems, sellItems]);
  const hasFlowData = allMapped.length > 0;

  useEffect(() => {
    if (!motionEnabled || !hasFlowData) {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      return;
    }
    const start = performance.now();
    let lastDraw = start;
    const tick = (now: number) => {
      if (now - lastDraw >= 36) {
        setElapsedSec((now - start) / 1000);
        lastDraw = now;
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
      if (e.key === "Escape") onCloseFullscreen();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen, onCloseFullscreen]);

  const focusItem =
    allMapped.find((m) => m.stock.symbol === hoveredSymbol) ??
    allMapped.find((m) => m.stock.symbol === selectedSymbol) ??
    allMapped[0] ??
    null;

  const yTicks = [
    ...(buysRaw.length > 0
      ? [
          { y: topPad + 6, val: maxVal },
          { y: Math.round((topPad + midY) / 2), val: maxVal * 0.5 },
        ]
      : []),
    { y: midY, val: 0 },
    ...(sellsRaw.length > 0
      ? [
          { y: Math.round((midY + bottomPad) / 2), val: -maxVal * 0.5 },
          { y: bottomPad - 6, val: -maxVal },
        ]
      : []),
  ];

  const baseLineOpacity = Math.max(0.24, Math.min(0.55, 14 / Math.max(12, Math.max(buyItems.length, sellItems.length))));
  const baseLineWidth = Math.max(0.8, Math.min(1.3, 22 / Math.max(14, Math.max(buyItems.length, sellItems.length))));

  const graphSurface = (
    <div
      data-testid="stock-activity-grid"
      className={`relative w-full overflow-hidden rounded-2xl bg-[#0b0a09] ${fullscreen ? "flex-1 overflow-y-auto" : ""}`}
      style={{ height: `${H}px` }}
    >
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
                <stop offset="100%" stopColor="#86efac" stopOpacity="0.55" />
              </linearGradient>
              <linearGradient id="emptySellArcGrad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stopColor="#e07b42" stopOpacity="0.25" />
                <stop offset="100%" stopColor="#f26b6b" stopOpacity="0.55" />
              </linearGradient>
            </defs>
            {[1, 2, 3, 4].map((k) => (
              <path
                key={`eb-${k}`}
                d={`M 56 110 C 240 110, 480 ${95 - k * 14}, 775 ${92 - k * 20}`}
                fill="none"
                stroke="url(#emptyBuyArcGrad)"
                strokeWidth="1.2"
                strokeDasharray="5 5"
              />
            ))}
            {[1, 2, 3, 4].map((k) => (
              <path
                key={`es-${k}`}
                d={`M 56 110 C 240 110, 480 ${125 + k * 14}, 775 ${128 + k * 20}`}
                fill="none"
                stroke="url(#emptySellArcGrad)"
                strokeWidth="1.2"
                strokeDasharray="5 5"
              />
            ))}
            <circle cx="56" cy="110" r="4" fill="#e07b42" opacity="0.7" />
          </svg>

          <div className="relative z-10 max-w-sm space-y-3">
            <h3 className="text-sm font-semibold text-[#f5f2ef] tracking-tight">
              0 Intraday Flow Streams
            </h3>
            <p className="text-xs font-medium text-[#7d766f]">0 Stock Activity Blocks</p>
            <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1">
              <button
                type="button"
                onClick={onRequestPreview}
                className="flow-cta-glow inline-flex items-center gap-1.5 px-4 py-1.5 rounded-full text-[#0b0a09] font-semibold text-xs"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Preview 20+20
              </button>
              <button
                type="button"
                onClick={() => navigate("/providers")}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#161412]/90 border border-[#2a241e] text-[#d6cfc7] hover:text-[#f5f2ef] text-xs font-medium transition-all"
              >
                Ingestion <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      ) : (
        <>
          <svg
            viewBox={`0 0 ${W} ${H}`}
            preserveAspectRatio="none"
            className="absolute inset-0 w-full h-full block"
            onMouseMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const pctX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
              setCrosshairX(pctX);
            }}
            onMouseLeave={() => {
              setCrosshairX(null);
              onHoverSymbol(null);
            }}
          >
            <defs>
              <linearGradient id="buyDepthGrad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stopColor="#082f27" stopOpacity="0.24" />
                <stop offset="55%" stopColor="#0f766e" stopOpacity="0.62" />
                <stop offset="100%" stopColor="#3ee08f" stopOpacity="0.95" />
              </linearGradient>
              <linearGradient id="sellDepthGrad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stopColor="#3b0d19" stopOpacity="0.24" />
                <stop offset="55%" stopColor="#9f1239" stopOpacity="0.62" />
                <stop offset="100%" stopColor="#fb7185" stopOpacity="0.95" />
              </linearGradient>

              <linearGradient id="buyStreamGrad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stopColor="#f19b65" stopOpacity="0.45" />
                <stop offset="35%" stopColor="#6ee7b7" stopOpacity="0.62" />
                <stop offset="100%" stopColor="#86efac" stopOpacity="0.78" />
              </linearGradient>
              <linearGradient id="sellStreamGrad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stopColor="#f19b65" stopOpacity="0.45" />
                <stop offset="35%" stopColor="#fb7185" stopOpacity="0.62" />
                <stop offset="100%" stopColor="#fda4af" stopOpacity="0.78" />
              </linearGradient>
            </defs>

            {/* Horizontal Y-Axis Reference Lines starting cleanly at center-left originX */}
            {yTicks.map((tick, idx) => (
              <line
                key={`grid-${idx}`}
                x1={originX}
                x2={curveEndX}
                y1={tick.y}
                y2={tick.y}
                stroke={tick.val === 0 ? "rgba(255,255,255,0.22)" : "rgba(255,255,255,0.04)"}
                strokeDasharray={tick.val === 0 ? "3 3" : "2 4"}
              />
            ))}

            {/* Left Center-End Origin Axis Spine */}
            <line
              x1={originX}
              x2={originX}
              y1={12}
              y2={H - 18}
              stroke="#e07b42"
              strokeOpacity={0.32}
              strokeDasharray="3 3"
            />

            {/* Random Organic Light-Green & Soft Rose Hairline Trajectory Filaments */}
            {ambientFilaments.map((f) => (
              <path
                key={f.id}
                d={f.d}
                fill="none"
                stroke={f.side === "BUY" ? "#86efac" : "#fda4af"}
                strokeWidth={0.7}
                strokeOpacity={f.opacity}
                className="pointer-events-none"
              />
            ))}

            {/* 1:1 Bars + Wavy Organic Curves + Restrained 35% Electron Flow on EVERY Line */}
            {allMapped.map((item) => {
              const isBuy = item.stock.side === "BUY";
              const isFocused = focusItem?.stock.symbol === item.stock.symbol;
              const isHovered = hoveredSymbol === item.stock.symbol;
              const hasHover = hoveredSymbol !== null;

              const curveOpacity = hasHover
                ? isHovered
                  ? 0.96
                  : 0.14
                : isFocused
                  ? 0.94
                  : Math.min(0.32, baseLineOpacity);

              const barOpacity = hasHover
                ? isHovered
                  ? 0.96
                  : 0.22
                : isFocused
                  ? 0.95
                  : 0.34;

              const strokeColor = isBuy
                ? isFocused
                  ? "#86efac"
                  : "url(#buyStreamGrad)"
                : isFocused
                  ? "#fda4af"
                  : "url(#sellStreamGrad)";

              return (
                <g
                  key={item.id}
                  data-symbol={item.stock.symbol}
                  onMouseEnter={() => onHoverSymbol(item.stock.symbol)}
                  onClick={() => onSelectSymbol(item.stock.symbol)}
                  className="cursor-pointer"
                >
                  <rect
                    data-testid="flow-depth-bar"
                    x={barLeftX}
                    y={item.barY}
                    width={item.barW}
                    height={item.barH}
                    rx={1.5}
                    fill={isBuy ? "url(#buyDepthGrad)" : "url(#sellDepthGrad)"}
                    fillOpacity={barOpacity}
                  />

                  <path
                    data-testid="flow-curve-line"
                    d={item.pathD}
                    fill="none"
                    stroke={strokeColor}
                    strokeWidth={isFocused ? 2.1 : baseLineWidth}
                    strokeOpacity={curveOpacity}
                  />

                  {/* Minimal ~35% Intensity Flowing Electrons on Every Organic Trajectory Line */}
                  {motionEnabled &&
                    item.phaseOffsets.map((offset, eIdx) => {
                      const t = (elapsedSec * item.speedMul + offset) % 1;
                      const pt = sampleWaypoints(item.waypoints, t);
                      const electronColor = isBuy ? "#86efac" : "#fda4af";

                      return (
                        <circle
                          key={`el-${eIdx}`}
                          cx={pt.x}
                          cy={pt.y}
                          r={isFocused ? 2.2 : eIdx === 0 ? 1.45 : 1.15}
                          fill={electronColor}
                          fillOpacity={
                            hasHover && !isHovered
                              ? 0.1
                              : isFocused
                                ? 0.85
                                : eIdx === 0
                                  ? 0.38
                                  : 0.28
                          }
                        />
                      );
                    })}
                </g>
              );
            })}

            {/* Starting Origin Node Anchored Directly at Left End of Center 0 Line */}
            <circle cx={originX} cy={midY} r={4} fill="#f5f2ef" fillOpacity={0.92} />
            <circle cx={originX} cy={midY} r={7.5} fill="none" stroke="#e07b42" strokeOpacity={0.6} strokeWidth={1.1} />

            {/* Crosshair */}
            {crosshairX !== null && crosshairX >= originX && crosshairX <= curveEndX && (
              <line
                x1={crosshairX}
                x2={crosshairX}
                y1={12}
                y2={H - 18}
                stroke="#e07b42"
                strokeOpacity={0.35}
                strokeDasharray="3 3"
              />
            )}
          </svg>

          {/* Left Y-Axis Scale Ticks */}
          {yTicks.map((tick, idx) => (
            <span
              key={`ylabel-${idx}`}
              style={{ top: `${(tick.y / H) * 100}%` }}
              className="pointer-events-none absolute left-1 -translate-y-1/2 text-[9px] font-mono text-[#7d766f] tabular-nums"
            >
              {tick.val === 0 ? "0" : formatAxisLabel(tick.val, scaleMetric)}
            </span>
          ))}

          {/* Compact Profit & Loss Badges */}
          {buyItems.length > 0 && (
            <div
              style={{ top: `${Math.max(10, ((midY - 58) / H) * 100)}%` }}
              className="pointer-events-none absolute left-[10%] z-10 px-2.5 py-1 rounded-xl bg-[#141210]/85 backdrop-blur-md border border-[#3ee08f]/25 text-[10px]"
            >
              <span className="text-[#f5f2ef] font-semibold block">
                {buyItems.length} Buying {dataset.buyFlowCr !== null ? `+₹${Math.round(dataset.buyFlowCr).toLocaleString()} Cr` : ""}
              </span>
              <span className="text-[#3ee08f] font-mono">
                {dataset.flowBalanceBuyPct !== null ? `${dataset.flowBalanceBuyPct}%` : "—"}
              </span>
            </div>
          )}

          {sellItems.length > 0 && (
            <div
              style={{ top: `${Math.min(86, ((midY + 14) / H) * 100)}%` }}
              className="pointer-events-none absolute left-[10%] z-10 px-2.5 py-1 rounded-xl bg-[#141210]/85 backdrop-blur-md border border-[#f26b6b]/25 text-[10px]"
            >
              <span className="text-[#f5f2ef] font-semibold block">
                {sellItems.length} Selling {dataset.sellFlowCr !== null ? `-₹${Math.round(dataset.sellFlowCr).toLocaleString()} Cr` : ""}
              </span>
              <span className="text-[#f26b6b] font-mono">
                {dataset.flowBalanceBuyPct !== null ? `${(100 - dataset.flowBalanceBuyPct).toFixed(1)}%` : "—"}
              </span>
            </div>
          )}

          {/* SINGLE VERTICAL 1-BY-1 ORDERED STACK OF STOCK NODES AT EXACT CURVE ENDPOINTS */}
          {allMapped.map((item) => {
            const stock = item.stock;
            const isBuy = stock.side === "BUY";
            const isSelected = selectedSymbol === stock.symbol;
            const isHovered = hoveredSymbol === stock.symbol;
            const agree = getAgreementCount(stock);
            const totalTf = Math.max(1, stock.timeframeBreakdown.length);

            const coords = stock.miniHistogram.map((v, i) => {
              const x = (i / Math.max(1, stock.miniHistogram.length - 1)) * 28;
              const y = 11 - Math.min(9, Math.max(1, (v / 100) * 9));
              return `${x.toFixed(1)},${y.toFixed(1)}`;
            });

            return (
              <button
                key={`node-${item.id}`}
                type="button"
                aria-label={`${stock.symbol} ${stock.classification} ${agree}/${totalTf} TF`}
                data-selected={isSelected ? "true" : "false"}
                data-hovered={isHovered ? "true" : "false"}
                onMouseEnter={() => onHoverSymbol(stock.symbol)}
                onMouseLeave={() => onHoverSymbol(null)}
                onClick={() => onSelectSymbol(stock.symbol)}
                style={{
                  top: `${(item.endY / H) * 100}%`,
                  left: "58.4%",
                  right: "8px",
                }}
                className={`flow-stock-card ${
                  isBuy ? "flow-stock-card-buy" : "flow-stock-card-sell"
                } absolute -translate-y-1/2 h-[18px] px-2 flex items-center justify-between gap-2 text-left z-10`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    isSelected || isHovered
                      ? "bg-[#f19b65] scale-125"
                      : isBuy
                        ? "bg-[#86efac]"
                        : "bg-[#f26b6b]"
                  }`}
                />

                <span className="text-[10px] font-semibold text-[#f5f2ef] min-w-[92px] truncate">
                  <span className="text-[#7d766f] font-mono text-[8.5px] mr-1">#{item.rank}</span>
                  {stock.symbol}
                </span>

                <span className="hidden md:inline text-[8.5px] uppercase tracking-wide text-[#9c948c] truncate min-w-[80px]">
                  {stock.classification}
                </span>

                <span className="hidden sm:inline text-[8.5px] font-mono text-[#b5ada5] shrink-0">
                  {agree}/{totalTf} TF
                </span>

                <svg viewBox="0 0 28 12" className="hidden xl:block w-7 h-2.5 overflow-visible shrink-0">
                  {coords.length > 0 && (
                    <polyline
                      fill="none"
                      stroke={isBuy ? "#86efac" : "#f26b6b"}
                      strokeWidth="1.2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      points={coords.join(" ")}
                    />
                  )}
                </svg>

                <div className="flex items-center gap-2 font-mono text-[9.5px] shrink-0 tabular-nums ml-auto">
                  <span className={isBuy ? "text-[#3ee08f] font-semibold" : "text-[#f26b6b] font-semibold"}>
                    {stock.changePct !== null
                      ? `${stock.changePct >= 0 ? "+" : ""}${stock.changePct.toFixed(2)}%`
                      : `${stock.flowStrength.toFixed(0)}`}
                  </span>
                  <span className="text-[#f5f2ef] min-w-[54px] text-right">
                    {stock.netFlowCr !== null
                      ? formatShortFlow(Math.abs(stock.netFlowCr), metric, isBuy)
                      : `${agree}/${totalTf}`}
                  </span>
                </div>
              </button>
            );
          })}

          {/* Bottom bar. Live scores are one moment, so they get no time axis. */}
          {isLive ? (
            <p className="pointer-events-none absolute bottom-0.5 left-[5.6%] right-[42%] text-[10px] text-[#8c857e]">
              Newest score per stock, 0 to 100. The lines only link each score to its name; they are not history.
            </p>
          ) : <div className="pointer-events-none absolute bottom-0.5 left-[5.6%] right-[42%] flex items-center justify-between text-[9px] font-mono text-[#7d766f]">
            <span>09:15</span>
            <span>10:30</span>
            <span>11:45</span>
            <span>13:00</span>
            <span>14:15</span>
            <span>15:30</span>
          </div>}
        </>
      )}
    </div>
  );

  if (fullscreen) {
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Fullscreen Market-Flow Canvas"
        className="fixed inset-0 z-50 bg-black/95 backdrop-blur-md p-4 flex flex-col gap-2"
      >
        <button
          type="button"
          onClick={onCloseFullscreen}
          aria-label="Exit canvas fullscreen"
          className="self-end px-3.5 py-1.5 rounded-full bg-[#141210] border border-[#2e261f] text-xs text-[#f5f2ef] flex items-center gap-1.5 hover:border-[#e07b42]"
        >
          <Minimize2 className="w-3.5 h-3.5" /> Exit (ESC)
          <X className="w-3 h-3 ml-1 text-[#7d766f]" />
        </button>
        {graphSurface}
      </div>
    );
  }

  return graphSurface;
};
