import React, { useEffect, useId, useRef, useState } from "react";
import { computeSquarifiedTreemap } from "@/features/institutional-flow/treemapLayout";
import { day, price, show } from "./format";
import type { CandlesSection, HeatSection, LinesSection } from "./types";

// Checked for colour-blind readers on this dark background. The order is fixed.
const COLORS = ["#e07b42", "#3987e5", "#199e70", "#c98500", "#d55181", "#9085e9", "#008300", "#e66767"];
const UP = "#3ee08f";
const DOWN = "#f26b6b";
const INK = "#9c948c";
const PAD = { left: 8, right: 64, top: 10, bottom: 22 };

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) => entry.contentRect.width > 50 && setWidth(Math.round(entry.contentRect.width)));
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, []);
  return [ref, width];
}

function ticks(low: number, high: number, count = 4): number[] {
  const raw = (high - low) / count || 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n >= raw) ?? raw;
  const out = [];
  for (let v = Math.ceil(low / step) * step; v <= high + step * 1e-6; v += step) out.push(Math.abs(v) < step * 1e-6 ? 0 : v);
  return out;
}

const Tip: React.FC<{ x: number; width: number; children: React.ReactNode }> = ({ x, width, children }) => (
  <div
    className="absolute top-2 z-10 pointer-events-none rounded-lg border border-white/[0.1] bg-[#1b1815]/95 px-3 py-2 text-[11px] text-[#d6cfc7] shadow-xl space-y-0.5"
    style={x > width / 2 ? { right: width - x + 12 } : { left: x + 12 }}
  >
    {children}
  </div>
);

const Key: React.FC<{ items: Array<{ label: string; color: string }> }> = ({ items }) => (
  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[#b5ada5]">
    {items.map((i) => (
      <span key={i.label} className="flex items-center gap-1.5">
        <span className="w-3 h-[2px] rounded" style={{ background: i.color }} />
        {i.label}
      </span>
    ))}
  </div>
);

export const LineChart: React.FC<{ chart: LinesSection }> = ({ chart }) => {
  const [ref, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  if (chart.series.length === 0) return null;
  const height = 210;
  const scaleX = (v: number) => (chart.x === "years" ? Math.log(v) : v);
  const points = chart.series.flatMap((s) => s.points);
  const xs = points.map((p) => scaleX(p[0]));
  const ys = points.map((p) => p[1]);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const margin = (Math.max(...ys) - Math.min(...ys)) * 0.06 || 0.5;
  const [y0, y1] = [Math.min(...ys) - margin, Math.max(...ys) + margin];
  const X = (v: number) => PAD.left + ((scaleX(v) - x0) / (x1 - x0 || 1)) * (width - PAD.left - PAD.right);
  const Y = (v: number) => PAD.top + (1 - (v - y0) / (y1 - y0)) * (height - PAD.top - PAD.bottom);
  const nameX = (v: number) => (chart.x === "time" ? day(v) : chart.x === "years" ? (v < 1 ? `${Math.round(v * 12)} months` : `${+v.toFixed(1)} years`) : Number.isInteger(v) ? show(v, "count") : price(v));
  const marks = chart.x === "years" ? [0.25, 1, 2, 5, 10, 30] : chart.x === "time" ? [0, 1, 2, 3].map((i) => x0 + ((x1 - x0) * (i + 0.5)) / 4) : ticks(x0, x1);
  const text = (v: number) => show(v, "number", chart.digits) + chart.unit;
  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const px = ((e.clientX - e.currentTarget.getBoundingClientRect().left) / e.currentTarget.getBoundingClientRect().width) * width;
    setAt(points.reduce((best, p) => (Math.abs(X(p[0]) - px) < Math.abs(X(best) - px) ? p[0] : best), points[0][0]));
  };
  const near = (s: LinesSection["series"][number]) => s.points.reduce((b, p) => (Math.abs(p[0] - at!) < Math.abs(b[0] - at!) ? p : b), s.points[0]);
  return (
    <figure className="space-y-2">
      {chart.title && <figcaption className="text-xs font-semibold text-[#d6cfc7]">{chart.title}</figcaption>}
      {chart.series.length > 1 && <Key items={chart.series.map((s, i) => ({ label: s.label, color: COLORS[i % 8] }))} />}
      <div ref={ref} className="relative">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full block" style={{ height }} role="img" aria-label={`${chart.title || "Chart"}: ${chart.series.map((s) => `${s.label} ${text(s.points[s.points.length - 1][1])}`).join(", ")}`} onPointerMove={move} onPointerLeave={() => setAt(null)}>
          {ticks(y0, y1).map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={width - PAD.right} y1={Y(v)} y2={Y(v)} stroke="rgba(255,255,255,0.06)" />
              <text x={width - PAD.right + 8} y={Y(v) + 3.5} fontSize={10.5} fill={INK}>{text(v)}</text>
            </g>
          ))}
          {marks.filter((v) => scaleX(v) >= x0 - 1e-9 && scaleX(v) <= x1 + 1e-9).map((v) => (
            <text key={v} x={Math.max(X(v), 18)} y={height - 6} fontSize={10.5} fill={INK} textAnchor="middle">
              {chart.x === "time" ? new Date(v * 1000).toLocaleDateString("en-GB", x1 - x0 < 120 * 86400 ? { day: "numeric", month: "short", timeZone: "UTC" } : { month: "short", year: "numeric", timeZone: "UTC" }) : chart.x === "years" ? (v < 1 ? "3M" : `${v}Y`) : show(v, v >= 1e4 ? "big" : Number.isInteger(v) ? "count" : "number")}
            </text>
          ))}
          {chart.series.map((s, i) => (
            <polyline key={s.label} points={s.points.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ")} fill="none" stroke={COLORS[i % 8]} strokeWidth={2} strokeLinejoin="round" />
          ))}
          {at !== null && <line x1={X(at)} x2={X(at)} y1={PAD.top} y2={height - PAD.bottom} stroke="rgba(255,255,255,0.25)" />}
          {at !== null && chart.series.map((s, i) => <circle key={s.label} cx={X(near(s)[0])} cy={Y(near(s)[1])} r={4} fill={COLORS[i % 8]} stroke="#141210" strokeWidth={2} />)}
        </svg>
        {at !== null && (
          <Tip x={X(at)} width={width}>
            <p className="text-[#9c948c]">{nameX(at)}</p>
            {chart.series.map((s) => (
              <p key={s.label}>
                {s.label}: <b className="text-[#f5f2ef] tabular-nums">{text(near(s)[1])}</b>
              </p>
            ))}
          </Tip>
        )}
      </div>
    </figure>
  );
};

export const CandleChart: React.FC<{ chart: CandlesSection }> = ({ chart }) => {
  const [ref, width] = useWidth();
  const clip = `clip${useId().replace(/[^A-Za-z0-9]/g, "")}`;
  const [count, setCount] = useState(120);
  const [at, setAt] = useState<number | null>(null);
  const total = chart.bars.length;
  if (total < 2) return <p className="text-xs text-[#9c948c]">This source has no price history for this symbol.</p>;
  const start = Math.max(0, total - count);
  const bars = chart.bars.slice(start);
  const over = chart.over.map((o) => ({ ...o, values: o.values.slice(start) }));
  const under = chart.under.map((o) => ({ ...o, values: o.values.slice(start) }));
  const main = 270;
  const lower = under.length ? 90 : 0;
  const height = main + lower + PAD.bottom;
  const prices = [...bars.flatMap((b) => (chart.line_only ? [b[4]] : [b[2], b[3]])), ...over.flatMap((o) => o.values.filter((v): v is number => v !== null))];
  const margin = (Math.max(...prices) - Math.min(...prices)) * 0.05 || 1;
  const [low, high] = [Math.min(...prices) - margin, Math.max(...prices) + margin];
  const step = (width - PAD.left - PAD.right) / bars.length;
  const X = (i: number) => PAD.left + (i + 0.5) * step;
  const Y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * (main - PAD.top - 8);
  const volume = Math.max(...bars.map((b) => b[5]), 0);
  const rest = under.flatMap((o) => o.values.filter((v): v is number => v !== null));
  const [u0, u1] = chart.under_kind === "rsi" ? [0, 100] : [Math.min(...rest, 0), Math.max(...rest, 0.0001)];
  const U = (v: number) => main + 8 + (1 - (v - u0) / (u1 - u0 || 1)) * (lower - 14);
  const path = (values: Array<number | null>, y: (v: number) => number) =>
    values.reduce((d, v, i) => (v === null ? d : `${d}${d && values[i - 1] !== null ? "L" : "M"}${X(i).toFixed(1)} ${y(v).toFixed(1)}`), "");
  const shown = at === null || at >= bars.length ? null : bars[at];
  const shortBars = bars[bars.length - 1][0] - bars[bars.length - 2][0] < 86400;
  const when = (t: number) => (shortBars ? new Date(t * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : day(t));
  const colors = [COLORS[3], COLORS[1]];
  const last = bars[bars.length - 1][4];
  return (
    <figure className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <figcaption className="text-xs font-semibold text-[#d6cfc7]">{chart.title}</figcaption>
        <div className="flex items-center gap-1">
          {[60, 120, 300].filter((n, i) => i === 0 || total > n / 2).map((n) => (
            <button key={n} type="button" onClick={() => setCount(n)} aria-pressed={count === n} className={`px-2 py-1 rounded text-[11px] ${count === n ? "bg-[#221e1a] text-white" : "text-[#8c857e] hover:text-white"}`}>
              {Math.min(n, total)} bars
            </button>
          ))}
        </div>
      </div>
      {(over.length > 0 || under.length > 1) && <Key items={[...over.map((o, i) => ({ label: o.label, color: colors[i] })), ...(under.length > 1 ? under.map((o, i) => ({ label: o.label, color: colors[i] })) : [])]} />}
      <div ref={ref} className="relative">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full block"
          style={{ height }}
          role="img"
          aria-label={`${chart.title}, last price ${chart.unit}${price(last)}`}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            setAt(Math.max(0, Math.min(bars.length - 1, Math.floor((((e.clientX - box.left) / box.width) * width - PAD.left) / step))));
          }}
          onPointerLeave={() => setAt(null)}
        >
          <clipPath id={clip}>
            <rect x={PAD.left} y={0} width={width - PAD.left - PAD.right} height={height} />
          </clipPath>
          {ticks(low, high, 5).map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={width - PAD.right} y1={Y(v)} y2={Y(v)} stroke="rgba(255,255,255,0.06)" />
              <text x={width - PAD.right + 8} y={Y(v) + 3.5} fontSize={10.5} fill={INK}>{price(v)}</text>
            </g>
          ))}
          <g clipPath={`url(#${clip})`}>
            {volume > 0 && bars.map((b, i) => <rect key={`v${b[0]}`} x={X(i) - step * 0.32} width={Math.max(0.8, step * 0.64)} y={main - 8 - (b[5] / volume) * 42} height={(b[5] / volume) * 42} fill="rgba(255,255,255,0.09)" />)}
            {chart.line_only ? (
              <path d={path(bars.map((b) => b[4]), Y)} fill="none" stroke={COLORS[0]} strokeWidth={2} />
            ) : (
              bars.map((b, i) => {
                const color = b[4] >= b[1] ? UP : DOWN;
                const top = Y(Math.max(b[1], b[4]));
                return (
                  <g key={b[0]}>
                    <line x1={X(i)} x2={X(i)} y1={Y(b[2])} y2={Y(b[3])} stroke={color} strokeWidth={1} />
                    {/* A rise is hollow and a fall is solid, so colour is not the only sign. */}
                    <rect x={X(i) - step * 0.32} width={Math.max(1, step * 0.64)} y={top} height={Math.max(1, Y(Math.min(b[1], b[4])) - top)} fill={b[4] >= b[1] ? "#141210" : color} stroke={color} strokeWidth={1} />
                  </g>
                );
              })
            )}
            {over.map((o, i) => <path key={o.label} d={path(o.values, Y)} fill="none" stroke={colors[i]} strokeWidth={1.6} />)}
            {under.map((o, i) => <path key={o.label} d={path(o.values, U)} fill="none" stroke={colors[i]} strokeWidth={1.6} />)}
          </g>
          {lower > 0 && <line x1={PAD.left} x2={width - PAD.right} y1={main} y2={main} stroke="rgba(255,255,255,0.12)" />}
          {(chart.under_kind === "rsi" ? [30, 70] : chart.under_kind === "macd" ? [0] : []).map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={width - PAD.right} y1={U(v)} y2={U(v)} stroke="rgba(255,255,255,0.14)" strokeDasharray="3 4" />
              <text x={width - PAD.right + 8} y={U(v) + 3.5} fontSize={10.5} fill={INK}>{chart.under_kind === "rsi" ? `RSI ${v}` : "0"}</text>
            </g>
          ))}
          {[0.1, 0.37, 0.63, 0.9].map((f) => Math.floor(bars.length * f)).map((i) => (
            <text key={i} x={X(i)} y={height - 6} fontSize={10.5} fill={INK} textAnchor="middle">{when(bars[i][0])}</text>
          ))}
          {at !== null && shown && <line x1={X(at)} x2={X(at)} y1={PAD.top} y2={height - PAD.bottom} stroke="rgba(255,255,255,0.25)" />}
        </svg>
        {shown && (
          <Tip x={X(at!)} width={width}>
            <p className="text-[#9c948c]">{when(shown[0])}</p>
            {(chart.line_only ? [["Rate", 4]] : [["Open", 1], ["High", 2], ["Low", 3], ["Close", 4]]).map(([name, i]) => (
              <p key={name}>
                {name}: <b className="text-[#f5f2ef] tabular-nums">{chart.unit}{price(shown[i as number])}</b>
              </p>
            ))}
            {[...over, ...under].map((o) => o.values[at!] !== null && (
              <p key={o.label}>
                {o.label}: <b className="text-[#f5f2ef] tabular-nums">{price(o.values[at!]!)}</b>
              </p>
            ))}
          </Tip>
        )}
      </div>
    </figure>
  );
};

export const HeatMap: React.FC<{ chart: HeatSection; onGo: (command: string) => void }> = ({ chart, onGo }) => {
  const [ref, width] = useWidth();
  const height = 420;
  const boxes = computeSquarifiedTreemap(chart.items.map((i) => ({ id: i.label, weight: i.size })), { x: 0, y: 0, width, height });
  const byName = new Map(chart.items.map((i) => [i.label, i]));
  return (
    <div ref={ref} className="relative w-full overflow-hidden rounded-xl" style={{ height: chart.items.length ? height : undefined }}>
      {chart.items.length === 0 && <p className="py-6 text-center text-xs text-[#9c948c]">{chart.empty}</p>}
      {boxes.map((b) => {
        const item = byName.get(b.id)!;
        const strength = Math.min(1, Math.abs(item.value) / 4);
        return (
          <button
            key={b.id}
            type="button"
            title={`${item.name}: ${show(item.value, "pct")}`}
            aria-label={`${item.name}, ${show(item.value, "pct")}`}
            onClick={() => onGo(item.go)}
            className="absolute flex flex-col items-center justify-center overflow-hidden rounded-[4px] text-white leading-tight hover:brightness-125 focus-visible:outline focus-visible:outline-2 focus-visible:outline-white"
            style={{
              left: b.x + 1, top: b.y + 1, width: Math.max(0, b.width - 2), height: Math.max(0, b.height - 2),
              background: item.value >= 0 ? `rgba(24, 121, 78, ${0.28 + strength * 0.72})` : `rgba(168, 47, 47, ${0.28 + strength * 0.72})`,
            }}
          >
            {b.width > 44 && b.height > 20 && <b className="text-[11px]">{item.label}</b>}
            {b.width > 50 && b.height > 36 && <span className="text-[10.5px] tabular-nums">{show(item.value, "pct")}</span>}
          </button>
        );
      })}
    </div>
  );
};

export const Spark: React.FC<{ values: number[] }> = ({ values }) => {
  if (values.length < 2) return null;
  const [low, high] = [Math.min(...values), Math.max(...values)];
  return (
    <svg viewBox="0 0 90 22" width={90} height={22} aria-hidden="true">
      <polyline points={values.map((v, i) => `${2 + (i / (values.length - 1)) * 86},${20 - ((v - low) / (high - low || 1)) * 18}`).join(" ")} fill="none" stroke="#b5ada5" strokeWidth={1.5} />
    </svg>
  );
};
