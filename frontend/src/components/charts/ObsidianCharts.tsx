import React, { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { useMotionEnabled } from "@/lib/motion";

export interface AreaPoint {
  label: string;
  value: number;
  sublabel?: string;
}

function formatAxisTick(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (abs >= 1_000) return `${(v / 1_000).toFixed(0)}k`;
  return v.toFixed(abs < 10 && abs > 0 ? 1 : 0);
}

export const ObsidianAreaChart: React.FC<{
  points: AreaPoint[];
  emptyAction?: React.ReactNode;
  emptyMessage?: string;
  unitPrefix?: string;
  unitSuffix?: string;
  tone?: "copper" | "coral" | "cyan";
}> = ({
  points,
  emptyAction,
  emptyMessage = "No equity curve observations persisted yet.",
  unitPrefix = "",
  unitSuffix = "",
  tone = "copper",
}) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const motionEnabled = useMotionEnabled();
  const [drawDone, setDrawDone] = useState(true);
  const seriesSignature = points.length > 0 ? `${points.length}:${points[0].value}:${points[points.length - 1].value}` : "";

  useEffect(() => {
    if (!motionEnabled || !seriesSignature) {
      setDrawDone(true);
      return;
    }
    setDrawDone(false);
    const raf = requestAnimationFrame(() => setDrawDone(true));
    return () => cancelAnimationFrame(raf);
  }, [seriesSignature, motionEnabled]);

  if (points.length === 0) {
    return (
      <div className="h-[220px] rounded-xl bg-[#0e0c0b]/90 border border-white/[0.05] flex flex-col items-center justify-center text-center px-6 relative overflow-hidden">
        <svg viewBox="0 0 600 120" className="w-full h-24 opacity-20 pointer-events-none" preserveAspectRatio="none">
          <path
            d="M0 95 L60 88 L120 75 L180 82 L240 60 L300 68 L360 45 L420 58 L480 42 L540 50 L600 30"
            fill="none"
            stroke="#e07b42"
            strokeWidth="2"
            strokeDasharray="4 4"
          />
        </svg>
        <p className="text-xs text-[#a89f96] mb-3">{emptyMessage}</p>
        {emptyAction}
      </div>
    );
  }

  const strokeColor = tone === "coral" ? "#f26b6b" : tone === "cyan" ? "#2dd4bf" : "#e07b42";
  const gradStart = tone === "coral" ? "#f26b6b" : tone === "cyan" ? "#2dd4bf" : "#e07b42";
  const gradMid = tone === "coral" ? "#991b1b" : tone === "cyan" ? "#0f766e" : "#9c4a1f";
  const gradId = `obsidianAreaFill-${tone}`;

  const width = 1000;
  const height = 200;
  const padLeft = 4;
  const padRight = 4;
  const padTop = 52;
  const padBottom = 16;

  const vals = points.map((p) => p.value);
  const rawMin = Math.min(...vals);
  const rawMax = Math.max(...vals);
  const isFlat = Math.abs(rawMax - rawMin) < 1e-6;
  const minV = isFlat ? (rawMin === 0 ? -100 : rawMin * 0.96) : rawMin;
  const maxV = isFlat ? (rawMax === 0 ? 100 : rawMax * 1.04) : rawMax;
  const span = maxV - minV || 1;

  const coords = points.map((p, idx) => {
    const x = padLeft + (idx / Math.max(1, points.length - 1)) * (width - padLeft - padRight);
    const y = isFlat
      ? padTop + (height - padTop - padBottom) * 0.5
      : height - padBottom - ((p.value - minV) / span) * (height - padTop - padBottom);
    return { x, y, ...p };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${height - padBottom} L ${coords[0].x.toFixed(1)} ${height - padBottom} Z`;

  const activeIdx = hoverIdx !== null ? hoverIdx : Math.floor(coords.length * 0.72);
  const active = coords[Math.min(activeIdx, coords.length - 1)];

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => {
    const val = minV + ratio * span;
    const y = height - padBottom - ratio * (height - padTop - padBottom);
    const topPct = (y / height) * 100;
    return { val, y, topPct };
  });

  const tickCount = Math.min(6, coords.length);
  const xTicks =
    tickCount <= 1
      ? coords
      : Array.from({ length: tickCount }, (_, i) =>
          coords[Math.round((i / (tickCount - 1)) * (coords.length - 1))]
        );

  const scrubPct = active ? ((active.x - padLeft) / (width - padLeft - padRight)) * 100 : 70;
  const activeLeftPct = active ? (active.x / width) * 100 : 70;
  const activeTopPct = active ? (active.y / height) * 100 : 50;
  const tooltipLeftPct = Math.min(86, Math.max(14, activeLeftPct));

  return (
    <div className="relative select-none pt-1">
      <div className="flex items-stretch gap-3">
        <div className="relative flex-1 min-w-0 h-[196px]">
          {active && (
            <>
              <div
                className="pointer-events-none absolute z-20 -translate-x-1/2 -translate-y-full px-3.5 py-2 rounded-xl bg-white text-[#12100e] shadow-[0_14px_34px_rgba(0,0,0,0.65)] tabular-nums transition-all duration-150"
                style={{
                  left: `${tooltipLeftPct}%`,
                  top: `${Math.max(24, ((active.y - 14) / height) * 100)}%`,
                }}
              >
                <div className="text-[10px] font-medium text-neutral-500 flex items-center gap-1 whitespace-nowrap">
                  <span>{active.sublabel ?? active.label}</span>
                  <ArrowUpRight className="w-2.5 h-2.5" />
                </div>
                <div className="text-xs font-bold tracking-tight whitespace-nowrap mt-0.5">
                  {unitPrefix}
                  {active.value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  {unitSuffix}
                </div>
              </div>

              <div
                className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2 h-3.5 w-3.5 rounded-full bg-white ring-4 ring-white/25 shadow-[0_0_16px_rgba(255,255,255,0.85)]"
                style={{ left: `${activeLeftPct}%`, top: `${activeTopPct}%` }}
              />
            </>
          )}

          <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="w-full h-full overflow-visible">
            <defs>
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={gradStart} stopOpacity="0.44" />
                <stop offset="55%" stopColor={gradMid} stopOpacity="0.16" />
                <stop offset="100%" stopColor="#141210" stopOpacity="0.0" />
              </linearGradient>
            </defs>

            {yTicks.map((t, i) => (
              <line
                key={i}
                x1={padLeft}
                y1={t.y}
                x2={width - padRight}
                y2={t.y}
                stroke="rgba(255,255,255,0.045)"
                strokeWidth="1"
                vectorEffect="non-scaling-stroke"
              />
            ))}

            <path d={areaPath} fill={`url(#${gradId})`} />
            <path
              d={linePath}
              fill="none"
              stroke={strokeColor}
              strokeWidth="2.2"
              vectorEffect="non-scaling-stroke"
              strokeLinecap="round"
              strokeLinejoin="round"
              style={
                motionEnabled
                  ? {
                      clipPath: drawDone ? "inset(0 0 0 0)" : "inset(0 100% 0 0)",
                      transition: "clip-path 380ms cubic-bezier(0.16, 1, 0.3, 1)",
                    }
                  : undefined
              }
            />

            {active && hoverIdx !== null && (
              <line
                x1={active.x}
                y1={padTop - 8}
                x2={active.x}
                y2={height - padBottom}
                stroke="rgba(255,255,255,0.18)"
                strokeDasharray="3 3"
                strokeWidth="1"
                vectorEffect="non-scaling-stroke"
              />
            )}

            {coords.map((c, idx) => (
              <rect
                key={idx}
                x={c.x - (width / Math.max(1, coords.length)) * 0.5}
                y={0}
                width={width / Math.max(1, coords.length)}
                height={height}
                fill="transparent"
                className="cursor-crosshair"
                onMouseEnter={() => setHoverIdx(idx)}
              />
            ))}
          </svg>
        </div>

        <div className="relative w-14 shrink-0 h-[196px] text-[10px] text-[#7d766f] tabular-nums">
          {yTicks.map((t, i) => (
            <span
              key={i}
              className="absolute right-0 -translate-y-1/2 whitespace-nowrap"
              style={{ top: `${t.topPct}%` }}
            >
              {unitPrefix}
              {formatAxisTick(t.val)}
              {unitSuffix}
            </span>
          ))}
        </div>
      </div>

      <div className="pr-16">
        <div className="relative h-1.5 rounded-full bg-white/[0.06] flex items-center">
          <div
            className="h-1.5 rounded-full bg-gradient-to-r from-[#3ee08f]/25 via-[#3ee08f] to-[#3ee08f]"
            style={{ width: `${Math.min(100, Math.max(10, scrubPct))}%` }}
          />
          <span
            className="absolute h-2.5 w-2.5 rounded-full bg-[#3ee08f] shadow-[0_0_12px_rgba(62,224,143,0.9)] -translate-x-1/2"
            style={{ left: `${Math.min(100, Math.max(4, scrubPct))}%` }}
          />
        </div>
        <div className="mt-2.5 flex justify-between text-[11px] text-[#857e76] tabular-nums">
          {xTicks.map((c, idx) => (
            <span key={idx}>{c.label}</span>
          ))}
        </div>
      </div>
    </div>
  );
};

export interface BarItem {
  label: string;
  value: number;
  highlight?: boolean;
}

export const ObsidianBarChart: React.FC<{
  bars: BarItem[];
  emptyMessage?: string;
}> = ({ bars, emptyMessage = "No activity recorded yet" }) => {
  if (bars.length === 0) {
    return (
      <div className="h-[190px] rounded-xl bg-[#0e0c0b]/80 border border-white/[0.05] flex items-center justify-center text-xs text-[#8c857e]">
        {emptyMessage}
      </div>
    );
  }

  const maxV = Math.max(...bars.map((b) => b.value), 1);

  return (
    <div className="h-[175px] flex items-end justify-between gap-2.5 pt-3">
      {bars.map((bar) => {
        const pct = bar.value === 0 ? 6 : Math.max(18, Math.round((bar.value / maxV) * 100));
        return (
          <div key={bar.label} className="flex-1 flex flex-col items-center h-full justify-end min-w-0">
            <span
              className={`mb-2 text-[10px] tabular-nums px-2.5 py-0.5 rounded-full whitespace-nowrap transition-all ${
                bar.highlight
                  ? "bg-[#4ade80] text-[#052e16] font-bold shadow-[0_0_20px_rgba(74,222,128,0.55)]"
                  : "text-[#9c948c] font-medium"
              }`}
            >
              {bar.value}
            </span>
            <div
              className={`w-full max-w-[44px] rounded-t-xl transition-all duration-300 ${
                bar.highlight
                  ? "bg-gradient-to-b from-[#4ade80] via-[#22c55e]/45 to-transparent shadow-[0_-6px_24px_rgba(74,222,128,0.28)]"
                  : "bg-gradient-to-b from-[#3b3028] via-[#251f1a]/65 to-transparent"
              }`}
              style={{ height: `${Math.min(72, pct * 0.72)}%` }}
            />
            <span className="mt-2 text-[10px] text-[#857e76] truncate max-w-full" title={bar.label}>
              {bar.label}
            </span>
          </div>
        );
      })}
    </div>
  );
};
