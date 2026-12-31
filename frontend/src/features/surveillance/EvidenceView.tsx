import React from "react";
import { Check, CircleAlert, CircleHelp, Ruler, X } from "lucide-react";
import { ageText, secondsSince, sentence } from "@/lib/labels";
import {
  AlertHistoryEntry,
  AlertLifecycleState,
  EvidenceDetail,
  ProvenanceKind,
  SurveillanceDirection,
  TimeframeConfirmationItem,
} from "./types";

const BUY = "#3ee08f";
const SELL = "#f26b6b";

export function directionColor(direction: SurveillanceDirection): string {
  return direction === "BUY" ? BUY : direction === "SELL" ? SELL : "#8c857e";
}

export function directionText(direction: SurveillanceDirection): string {
  return { BUY: "Buying", SELL: "Selling", NEUTRAL: "Balanced", UNKNOWN: "No data" }[direction];
}

/** Buying and selling strength on one line: selling grows to the left, buying to the right. */
export const PressureBar: React.FC<{ buying: number; selling: number; className?: string }> = ({
  buying,
  selling,
  className = "",
}) => (
  <div
    className={`flex items-center h-1.5 ${className}`}
    role="img"
    aria-label={`Selling ${selling.toFixed(0)}, buying ${buying.toFixed(0)} out of 100`}
  >
    <div className="flex-1 h-full rounded-l-full bg-white/[0.05] flex justify-end overflow-hidden">
      <div className="h-full rounded-l-full transition-[width] duration-500" style={{ width: `${selling}%`, background: SELL }} />
    </div>
    <div className="w-px h-3 bg-white/25" />
    <div className="flex-1 h-full rounded-r-full bg-white/[0.05] overflow-hidden">
      <div className="h-full rounded-r-full transition-[width] duration-500" style={{ width: `${buying}%`, background: BUY }} />
    </div>
  </div>
);

const TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d"];

/** One cell per timeframe: green for buying, red for selling, hollow when it has no clear result. */
export const TimeframeStrip: React.FC<{ items: TimeframeConfirmationItem[]; labels?: boolean }> = ({
  items,
  labels = false,
}) => {
  const byName = new Map(items.map((i) => [i.timeframe, i]));
  return (
    <div className="flex gap-1">
      {TIMEFRAMES.map((tf) => {
        const item = byName.get(tf);
        const clear = Boolean(item?.confirmed) && (item?.direction === "BUY" || item?.direction === "SELL");
        return (
          <div key={tf} className="flex flex-col items-center gap-1" title={`${tf}: ${item && clear ? directionText(item.direction) : "no clear result"}`}>
            <span
              className={`block rounded-[3px] ${labels ? "w-9 h-2" : "w-3 h-3"} ${clear ? "" : "border border-white/[0.14]"}`}
              style={clear && item ? { background: directionColor(item.direction) } : undefined}
            />
            {labels && <span className="text-[10px] font-mono text-[#8c857e]">{tf}</span>}
          </div>
        );
      })}
    </div>
  );
};

const STEPS: AlertLifecycleState[] = ["DETECTED", "VALIDATING", "CONFIRMED", "ACTIVE", "RESOLVED"];

/** Detected → Validating → Confirmed → Active → Resolved, with the reason for each step that was reached. */
export const LifecycleSteps: React.FC<{ state: AlertLifecycleState; history?: AlertHistoryEntry[] }> = ({
  state,
  history = [],
}) => {
  const reached = new Map<AlertLifecycleState, AlertHistoryEntry>();
  for (const h of history) if (h.previous_state !== h.new_state && !reached.has(h.new_state)) reached.set(h.new_state, h);
  const closed = state === "RESOLVED" || state === "DISMISSED";
  const current = closed ? STEPS.length - 1 : STEPS.indexOf(state);
  return (
    <ol className="grid grid-cols-5 gap-1.5" aria-label={`Alert state: ${sentence(state)}`}>
      {STEPS.map((step, i) => {
        const skipped = closed && i < current && history.length > 0 && !reached.has(step);
        const done = i <= current && !skipped;
        const label = step === "RESOLVED" && state === "DISMISSED" ? "Dismissed" : sentence(step);
        const entry = reached.get(step);
        return (
          <li key={step} title={entry?.reason} aria-current={i === current ? "step" : undefined}>
            <span className={`block h-1 rounded-full ${done ? (closed ? "bg-[#8c857e]" : "bg-[#e07b42]") : "bg-white/[0.08]"}`} />
            <span className={`mt-1.5 block text-[11px] ${i === current ? "text-[#f5f2ef] font-semibold" : done ? "text-[#b5ada5]" : "text-[#7d766f]"}`}>
              {label}
            </span>
            {entry && (
              <span className="block text-[10px] font-mono text-[#7d766f]">
                {new Date(entry.recorded_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
};

const SOURCE_TEXT: Record<ProvenanceKind, string> = {
  VERIFIED_EXECUTION: "Real trades",
  INFERRED_ACTIVITY: "No single trades",
  DELAYED: "Delayed data",
  SYNTHETIC: "Test data",
  UNAVAILABLE: "No data",
};

/** Says how far the data can be trusted. It never says that an institution was identified. */
export const SourceTag: React.FC<{ kind: ProvenanceKind; evidence?: EvidenceDetail }> = ({ kind, evidence }) => {
  const stale = evidence?.freshness === "STALE";
  const good = kind === "VERIFIED_EXECUTION" && !stale;
  const color = good ? "text-[#3ee08f]" : kind === "UNAVAILABLE" ? "text-[#8c857e]" : "text-[#fbbf24]";
  return (
    <span className={`text-[11px] whitespace-nowrap ${color}`} title={evidence?.source_reliability_reason}>
      {stale ? "Old data" : SOURCE_TEXT[kind]}
      {evidence?.as_of && <span className="text-[#8c857e]"> · {ageText(secondsSince(evidence.as_of))}</span>}
    </span>
  );
};

const List: React.FC<{ title: string; icon: React.ReactNode; items: string[]; tone: string }> = ({ title, icon, items, tone }) =>
  items.length === 0 ? null : (
    <div className="space-y-1.5 min-w-0">
      <h4 className={`text-xs font-semibold flex items-center gap-1.5 ${tone}`}>
        {icon}
        {title}
      </h4>
      <ul className="space-y-1 text-xs text-[#b5ada5] leading-relaxed">
        {items.map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
    </div>
  );

export const EvidenceDetailView: React.FC<{ evidence?: EvidenceDetail; flagged?: boolean }> = ({
  evidence,
  flagged = true,
}) => {
  if (!evidence || (evidence.why.length === 0 && evidence.missing.length === 0)) {
    return <p className="text-xs text-[#8c857e]">No explanation is stored for this result.</p>;
  }
  const icon = "w-3.5 h-3.5 shrink-0";
  return (
    <div className="space-y-4">
      {evidence.why.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-xs font-semibold text-[#f5f2ef]">{flagged ? "Why it was flagged" : "What the data shows"}</h4>
          <ul className="space-y-1.5 text-[13px] text-[#e5dfd9] leading-relaxed">
            {evidence.why.map((t) => {
              const against = /^(Against|These timeframes point the other)/.test(t);
              return (
                <li key={t} className="flex gap-2">
                  {!flagged ? <span className="w-1 h-1 mt-2 mx-[5px] rounded-full shrink-0 bg-[#8c857e]" /> : against ? <X className="w-3.5 h-3.5 mt-1 shrink-0 text-[#f26b6b]" /> : <Check className="w-3.5 h-3.5 mt-1 shrink-0 text-[#e07b42]" />}
                  <span>{t}</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-4 border-t border-white/[0.07]">
        <List title="Measured" icon={<Ruler className={icon} />} items={evidence.measured} tone="text-[#3ee08f]" />
        <List title="Inferred, not proven" icon={<CircleHelp className={icon} />} items={evidence.inferred} tone="text-[#fbbf24]" />
      </div>
      <List title="Missing or weak" icon={<CircleAlert className={icon} />} items={evidence.missing} tone="text-[#f19b65]" />
      {evidence.notice && <p className="text-[11px] text-[#8c857e] leading-relaxed">{evidence.notice}</p>}
    </div>
  );
};
