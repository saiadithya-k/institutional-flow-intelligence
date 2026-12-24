import React, { useEffect, useMemo, useState } from "react";
import { BarChart2, Maximize2, Star } from "lucide-react";
import { FlowDataMode, FlowTimeframe, StockFlowItem } from "./types";

const FAV_STORAGE_KEY = "ifi_flow_favorites";

type InspectorTab = "order_block" | "flow" | "trades" | "profile";

interface StockInspectorProps {
  stock: StockFlowItem | null;
  mode: FlowDataMode;
  timeframe: FlowTimeframe;
  onOpenDrawer?: (stock: StockFlowItem) => void;
}

function currencySymbol(exchange: string, market: string): string {
  const ex = exchange.toUpperCase();
  const mk = market.toUpperCase();
  if (ex === "NSE" || ex === "BSE" || mk.includes("IN")) return "₹";
  return "$";
}

function readFavorites(): string[] {
  try {
    const raw = localStorage.getItem(FAV_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

export const StockInspector: React.FC<StockInspectorProps> = ({
  stock,
  mode,
  timeframe,
  onOpenDrawer,
}) => {
  const [tab, setTab] = useState<InspectorTab>("order_block");
  const [favorites, setFavorites] = useState<string[]>(() => readFavorites());
  const [hoverCandleIdx, setHoverCandleIdx] = useState<number | null>(null);

  useEffect(() => {
    setHoverCandleIdx(null);
  }, [stock?.symbol, timeframe]);

  const isFavorite = stock ? favorites.includes(stock.symbol) : false;

  const toggleFavorite = () => {
    if (!stock) return;
    const next = isFavorite
      ? favorites.filter((s) => s !== stock.symbol)
      : [...favorites, stock.symbol];
    setFavorites(next);
    try {
      localStorage.setItem(FAV_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota errors
    }
  };

  const chartData = useMemo(() => {
    if (!stock || stock.candles.length === 0) return null;
    const candles = stock.candles;
    let minLow = Infinity;
    let maxHigh = -Infinity;
    let maxVol = 0;

    for (const c of candles) {
      if (c.l < minLow) minLow = c.l;
      if (c.h > maxHigh) maxHigh = c.h;
      if (c.v > maxVol) maxVol = c.v;
    }

    const priceRange = Math.max(0.01, maxHigh - minLow);
    const width = 320;
    const priceHeight = 82;
    const volTop = 90;
    const volHeight = 24;
    const padX = 8;
    const stepX = (width - padX * 2) / Math.max(1, candles.length);

    const mapped = candles.map((c, idx) => {
      const cx = padX + idx * stepX + stepX / 2;
      const yHigh = 8 + ((maxHigh - c.h) / priceRange) * (priceHeight - 12);
      const yLow = 8 + ((maxHigh - c.l) / priceRange) * (priceHeight - 12);
      const yOpen = 8 + ((maxHigh - c.o) / priceRange) * (priceHeight - 12);
      const yClose = 8 + ((maxHigh - c.c) / priceRange) * (priceHeight - 12);
      const barH = Math.max(2, (c.v / Math.max(1, maxVol)) * volHeight);
      const bull = c.c >= c.o;
      return {
        ...c,
        idx,
        cx,
        yHigh,
        yLow,
        yClose,
        bodyTop: Math.min(yOpen, yClose),
        bodyH: Math.max(2, Math.abs(yClose - yOpen)),
        volY: volTop + (volHeight - barH),
        volH: barH,
        bull,
      };
    });

    const closeLine = mapped
      .map((c, i) => `${i === 0 ? "M" : "L"} ${c.cx.toFixed(1)} ${c.yClose.toFixed(1)}`)
      .join(" ");
    const closeArea =
      mapped.length > 0
        ? `${closeLine} L ${mapped[mapped.length - 1].cx.toFixed(1)} ${priceHeight + 2} L ${mapped[0].cx.toFixed(1)} ${priceHeight + 2} Z`
        : "";

    return {
      width,
      height: 128,
      stepX,
      closeArea,
      candles: mapped,
    };
  }, [stock]);

  if (!stock) {
    return (
      <aside
        aria-label="Stock Inspector"
        className="flow-shaped-panel p-5 flex flex-col justify-center items-center text-center min-h-[260px]"
      >
        <div className="h-10 w-10 rounded-2xl bg-gradient-to-br from-[#e07b42]/20 to-white/[0.03] border border-[#e07b42]/25 flex items-center justify-center text-[#f19b65] mb-3 shadow-[0_8px_20px_-8px_rgba(224,123,66,0.4)]">
          <BarChart2 className="w-4 h-4" />
        </div>
        <p className="text-xs font-semibold text-[#f5f2ef]">No Stock Selected</p>
      </aside>
    );
  }

  const ccy = currencySymbol(stock.exchange, stock.market);
  const longPct = stock.longBuildPct;
  const shortPct = stock.shortBuildPct ?? (longPct !== null ? Number((100 - longPct).toFixed(0)) : null);
  const hoveredCandle =
    chartData && hoverCandleIdx !== null ? chartData.candles[hoverCandleIdx] ?? null : null;

  return (
    <aside
      aria-label="Stock Inspector"
      data-testid="stock-inspector"
      className="flow-shaped-panel p-4 flex flex-col gap-3"
    >
      {/* Symbol & Price Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <h3 className="text-sm font-semibold text-[#f5f2ef] tracking-tight truncate">
              {stock.symbol}
            </h3>
            <span className="px-2 py-0.5 rounded-full bg-white/[0.04] border border-white/[0.08] text-[9px] font-mono text-[#8c857e]">
              {stock.exchange}
            </span>
            <span
              className={`px-2 py-0.5 rounded-full text-[9px] font-mono uppercase ${
                mode === "preview"
                  ? "bg-gradient-to-r from-[#e07b42]/20 to-amber-500/10 text-[#f19b65] border border-[#e07b42]/30"
                  : stock.verificationStatus === "VERIFIED_LIVE"
                  ? "bg-emerald-500/15 text-[#3ee08f] border border-[#3ee08f]/30"
                  : "bg-white/[0.04] text-[#8c857e] border border-white/[0.08]"
              }`}
            >
              {mode === "preview" ? "FIXTURE" : stock.verificationStatus}
            </span>
          </div>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-lg font-semibold text-[#f5f2ef] font-mono tabular-nums">
              {stock.lastPrice !== null
                ? `${ccy}${stock.lastPrice.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
                : "Price N/A"}
            </span>
            {stock.changePct !== null ? (
              <span
                className={`text-xs font-mono font-semibold tabular-nums ${
                  stock.changePct >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"
                }`}
              >
                {stock.changePct >= 0 ? "+" : ""}
                {stock.changePct.toFixed(2)}%
              </span>
            ) : (
              <span className="text-[11px] font-mono text-[#7d766f]">Δ% Unavailable</span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={toggleFavorite}
            aria-label={isFavorite ? "Remove from watchlist" : "Add to watchlist"}
            className={`p-1.5 rounded-full border transition-all ${
              isFavorite
                ? "bg-[#e07b42]/20 border-[#e07b42]/45 text-[#f19b65]"
                : "bg-[#0d0c0b] border-[#26201a] text-[#857e76] hover:text-[#f5f2ef]"
            }`}
          >
            <Star className="w-3.5 h-3.5" fill={isFavorite ? "currentColor" : "none"} />
          </button>
          {onOpenDrawer && (
            <button
              type="button"
              onClick={() => onOpenDrawer(stock)}
              aria-label="Open full stock telemetry"
              className="p-1.5 rounded-full bg-[#0d0c0b] border border-[#26201a] text-[#857e76] hover:text-[#f5f2ef] hover:border-[#e07b42]/40 transition-all"
            >
              <Maximize2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* 4 Frosted Pill Tabs */}
      <div className="flow-pill-dock p-0.5 grid grid-cols-4 gap-0.5">
        {(
          [
            { id: "order_block", label: "Order Block" },
            { id: "flow", label: "Flow" },
            { id: "trades", label: "Trades" },
            { id: "profile", label: "Profile" },
          ] as Array<{ id: InspectorTab; label: string }>
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`py-1 rounded-full text-[10px] font-medium transition-all ${
              tab === item.id
                ? "bg-gradient-to-r from-[#e07b42]/25 to-[#e07b42]/10 text-[#f5f2ef] border border-[#e07b42]/35"
                : "text-[#857e76] hover:text-[#f5f2ef] border border-transparent"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      {tab === "order_block" && (
        <div className="space-y-2.5">
          <div className="bg-gradient-to-br from-[#191512] to-transparent border border-[#26201a] rounded-2xl p-3 space-y-2">
            <div className="flex items-center justify-between text-[11px]">
              <span className="font-semibold text-[#f5f2ef]">Order Block ({timeframe})</span>
              <span className="text-[10px] font-mono text-[#8c857e]">{stock.classification}</span>
            </div>
            <div className="h-2 rounded-full bg-white/[0.05] overflow-hidden">
              <div
                className="h-full rounded-full flow-shimmer-track transition-all duration-500"
                style={{
                  width: `${Math.min(100, Math.max(8, stock.flowStrength))}%`,
                  background:
                    stock.side === "BUY"
                      ? "linear-gradient(90deg, #0d9488 0%, #10b981 55%, #3ee08f 100%)"
                      : "linear-gradient(90deg, #e07b42 0%, #e11d48 55%, #f26b6b 100%)",
                }}
              />
            </div>

            <div className="grid grid-cols-3 gap-2 pt-0.5 text-[10px]">
              <div>
                <span className="text-[#7d766f] block">OB High</span>
                <span className="font-mono font-semibold text-[#f5f2ef] tabular-nums">
                  {stock.obHigh !== null ? `${ccy}${stock.obHigh.toFixed(2)}` : "Unavailable"}
                </span>
              </div>
              <div>
                <span className="text-[#7d766f] block">OB Low</span>
                <span className="font-mono font-semibold text-[#f5f2ef] tabular-nums">
                  {stock.obLow !== null ? `${ccy}${stock.obLow.toFixed(2)}` : "Unavailable"}
                </span>
              </div>
              <div className="text-right">
                <span className="text-[#7d766f] block">Strength</span>
                <span
                  className={`font-mono font-semibold tabular-nums ${
                    stock.side === "BUY" ? "text-[#3ee08f]" : "text-[#f26b6b]"
                  }`}
                >
                  {(stock.flowStrength / 100).toFixed(2)}
                </span>
              </div>
            </div>

            <div className="pt-1.5 border-t border-white/[0.06] space-y-1">
              <div className="flex items-center justify-between text-[10px] font-mono">
                <span className="text-[#3ee08f]">
                  Long ({longPct !== null ? `${longPct}%` : "N/A"})
                </span>
                <span className="text-[#f26b6b]">
                  Short ({shortPct !== null ? `${shortPct}%` : "N/A"})
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-rose-950/60 overflow-hidden flex">
                <div
                  className="h-full"
                  style={{
                    width: `${longPct ?? 50}%`,
                    background: "linear-gradient(90deg, #10b981, #2dd4bf)",
                  }}
                />
                <div
                  className="h-full"
                  style={{
                    width: `${shortPct ?? 50}%`,
                    background: "linear-gradient(90deg, #e07b42, #f26b6b)",
                  }}
                />
              </div>
            </div>
          </div>

          {/* Multi-Timeframe Flow Table */}
          <div className="bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.06] rounded-2xl p-3">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-[11px] font-semibold text-[#f5f2ef]">Multi-Timeframe Flow</span>
              <span className="text-[9px] font-mono text-[#7d766f]">1m → 1d</span>
            </div>
            <div className="grid grid-cols-4 text-[9px] font-mono uppercase text-[#7d766f] pb-1 border-b border-white/[0.06]">
              <span>TF</span>
              <span className="text-right">Flow</span>
              <span className="text-center">Bias</span>
              <span className="text-right">Strength</span>
            </div>
            <div className="divide-y divide-white/[0.04]">
              {stock.timeframeBreakdown.map((row) => (
                <div
                  key={row.tf}
                  className="grid grid-cols-4 items-center py-1.5 text-[10px] font-mono hover:bg-white/[0.025] rounded px-1 -mx-1 transition-colors"
                >
                  <span className="text-[#f5f2ef] font-semibold">{row.tf}</span>
                  <span
                    className={`text-right tabular-nums ${
                      row.flowCr === null
                        ? "text-[#7d766f]"
                        : row.flowCr >= 0
                        ? "text-[#3ee08f]"
                        : "text-[#f26b6b]"
                    }`}
                  >
                    {row.flowCr !== null ? `${row.flowCr >= 0 ? "+" : ""}${row.flowCr.toFixed(1)} Cr` : "N/A"}
                  </span>
                  <span
                    className={`text-center ${
                      row.bias === "Long"
                        ? "text-[#3ee08f]"
                        : row.bias === "Short"
                        ? "text-[#f26b6b]"
                        : "text-[#7d766f]"
                    }`}
                  >
                    {row.bias}
                  </span>
                  <span className="text-right text-[#d6cfc7] tabular-nums">
                    {row.strength !== null ? row.strength.toFixed(2) : "—"}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Intraday Candlestick + Volumetric Wash SVG Chart */}
          <div className="bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.06] rounded-2xl p-3">
            <div className="flex items-center justify-between text-[10px] mb-1">
              <span className="font-semibold text-[#f5f2ef]">Intraday Candlestick & Volume</span>
              {hoveredCandle ? (
                <span className="font-mono text-[9px] text-[#f19b65] tabular-nums">
                  {hoveredCandle.t} O:{hoveredCandle.o} H:{hoveredCandle.h} L:{hoveredCandle.l} C:{hoveredCandle.c}
                </span>
              ) : (
                <span className="font-mono text-[9px] text-[#7d766f]">Hover candle</span>
              )}
            </div>

            {chartData ? (
              <svg
                viewBox={`0 0 ${chartData.width} ${chartData.height}`}
                className="w-full h-[126px] block select-none"
                onMouseLeave={() => setHoverCandleIdx(null)}
              >
                <defs>
                  <linearGradient id="candleWashGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={stock.side === "BUY" ? "#3ee08f" : "#f26b6b"} stopOpacity="0.18" />
                    <stop offset="100%" stopColor={stock.side === "BUY" ? "#3ee08f" : "#f26b6b"} stopOpacity="0" />
                  </linearGradient>
                </defs>

                {[22, 48, 74].map((y) => (
                  <line
                    key={y}
                    x1={0}
                    x2={chartData.width}
                    y1={y}
                    y2={y}
                    stroke="rgba(255,255,255,0.045)"
                    strokeDasharray="2 3"
                  />
                ))}

                {chartData.closeArea && <path d={chartData.closeArea} fill="url(#candleWashGrad)" />}

                {hoveredCandle && (
                  <line
                    x1={hoveredCandle.cx}
                    x2={hoveredCandle.cx}
                    y1={4}
                    y2={chartData.height - 10}
                    stroke="#e07b42"
                    strokeOpacity={0.55}
                    strokeDasharray="2 2"
                  />
                )}

                {chartData.candles.map((c) => {
                  const color = c.bull ? "#3ee08f" : "#f26b6b";
                  const barW = Math.max(3, Math.min(8, chartData.stepX * 0.56));
                  return (
                    <g
                      key={`${c.t}-${c.idx}`}
                      onMouseEnter={() => setHoverCandleIdx(c.idx)}
                      className="cursor-crosshair"
                    >
                      <rect
                        x={c.cx - chartData.stepX / 2}
                        y={0}
                        width={chartData.stepX}
                        height={chartData.height}
                        fill="transparent"
                      />
                      <line x1={c.cx} x2={c.cx} y1={c.yHigh} y2={c.yLow} stroke={color} strokeWidth={1.15} />
                      <rect x={c.cx - barW / 2} y={c.bodyTop} width={barW} height={c.bodyH} fill={color} rx={1.5} />
                      <rect
                        x={c.cx - barW / 2}
                        y={c.volY}
                        width={barW}
                        height={c.volH}
                        fill={color}
                        fillOpacity={0.45}
                        rx={1}
                      />
                    </g>
                  );
                })}

                <text x={8} y={chartData.height - 1} fill="#7d766f" fontSize="8" fontFamily="monospace">
                  {chartData.candles[0]?.t ?? ""}
                </text>
                <text
                  x={chartData.width / 2}
                  y={chartData.height - 1}
                  textAnchor="middle"
                  fill="#7d766f"
                  fontSize="8"
                  fontFamily="monospace"
                >
                  {chartData.candles[Math.floor(chartData.candles.length / 2)]?.t ?? ""}
                </text>
                <text
                  x={chartData.width - 8}
                  y={chartData.height - 1}
                  textAnchor="end"
                  fill="#7d766f"
                  fontSize="8"
                  fontFamily="monospace"
                >
                  {chartData.candles[chartData.candles.length - 1]?.t ?? ""}
                </text>
              </svg>
            ) : (
              <div className="h-[118px] flex items-center justify-center text-center px-3">
                <p className="text-[11px] text-[#7d766f]">
                  OHLC candle series unavailable for {stock.symbol}.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "flow" && (
        <div className="bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.06] rounded-2xl p-3 space-y-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-[#8c857e]">Buy Flow</span>
            <span className="font-mono text-[#3ee08f]">
              {stock.buyFlowCr !== null ? `₹${stock.buyFlowCr.toFixed(1)} Cr` : "Unavailable"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#8c857e]">Sell Flow</span>
            <span className="font-mono text-[#f26b6b]">
              {stock.sellFlowCr !== null ? `₹${stock.sellFlowCr.toFixed(1)} Cr` : "Unavailable"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#8c857e]">Net Institutional Flow</span>
            <span
              className={`font-mono font-semibold ${
                stock.netFlowCr === null
                  ? "text-[#7d766f]"
                  : stock.netFlowCr >= 0
                  ? "text-[#3ee08f]"
                  : "text-[#f26b6b]"
              }`}
            >
              {stock.netFlowCr !== null ? `${stock.netFlowCr >= 0 ? "+" : ""}₹${stock.netFlowCr.toFixed(1)} Cr` : "Unavailable"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#8c857e]">Evidence Confidence</span>
            <span className="font-mono text-[#f5f2ef]">
              {stock.confidenceScore !== null ? `${stock.confidenceScore}/100` : "Unavailable"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#8c857e]">Normalized Strength</span>
            <span className="font-mono text-[#f5f2ef]">{stock.flowStrength.toFixed(1)} / 100</span>
          </div>
        </div>
      )}

      {tab === "trades" && (
        <div className="bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.06] rounded-2xl p-3 space-y-1.5 font-mono text-[10px]">
          <div className="flex justify-between">
            <span className="text-[#7d766f]">Tick Tape</span>
            <span className="text-[#f19b65]">Unavailable</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#7d766f]">Source</span>
            <span className="text-[#f5f2ef]">{stock.source}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#7d766f]">Freshness</span>
            <span className="text-[#f5f2ef]">{stock.freshness}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#7d766f]">Observed At</span>
            <span className="text-[#f5f2ef] truncate max-w-[160px]">{stock.timestamp}</span>
          </div>
        </div>
      )}

      {tab === "profile" && (
        <div className="bg-gradient-to-br from-white/[0.025] to-transparent border border-white/[0.06] rounded-2xl p-3 space-y-2 text-[11px]">
          <div className="flex justify-between gap-2">
            <span className="text-[#8c857e]">Instrument</span>
            <span className="text-[#f5f2ef] font-semibold text-right">{stock.companyName}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[#8c857e]">Symbol</span>
            <span className="font-mono text-[#f5f2ef]">{stock.symbol}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[#8c857e]">Exchange / Market</span>
            <span className="font-mono text-[#f5f2ef]">
              {stock.exchange} · {stock.market}
            </span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[#8c857e]">Sector</span>
            <span className="text-[#f5f2ef]">{stock.sector}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-[#8c857e]">Data Status</span>
            <span className="font-mono text-[#f19b65]">{stock.verificationStatus}</span>
          </div>
        </div>
      )}
    </aside>
  );
};
