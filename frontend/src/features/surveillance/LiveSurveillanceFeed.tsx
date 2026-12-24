import React, { useMemo, useState } from "react";
import { Radio, Star } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { FeedEventKind, SurveillanceFeedItem } from "./types";
import { WsConnectionState } from "./useSurveillanceData";

interface LiveSurveillanceFeedProps {
  items: SurveillanceFeedItem[];
  loading: boolean;
  wsState: WsConnectionState;
  lastProcessedAt?: string | null;
  onSelectInstrument: (instrumentKey: string) => void;
  onSelectAlert?: (alertId: string) => void;
}

type FeedTab = "ALL" | "BUYING" | "SELLING" | "MTF" | "PERSISTENT" | "RESOLVED" | "WATCHLIST";

const FEED_TABS: Array<{ id: FeedTab; label: string }> = [
  { id: "ALL", label: "ALL" },
  { id: "BUYING", label: "BUY" },
  { id: "SELLING", label: "SELL" },
  { id: "MTF", label: "MTF" },
  { id: "PERSISTENT", label: "PERSISTENT" },
  { id: "RESOLVED", label: "RESOLVED" },
  { id: "WATCHLIST", label: "WATCHLIST" },
];

const KIND_BADGE: Record<FeedEventKind, { label: string; cls: string }> = {
  NEW_BUYING: { label: "BUY FLOW", cls: "text-[#3ee08f] border-[#3ee08f]/30 bg-[#3ee08f]/10" },
  NEW_SELLING: { label: "SELL FLOW", cls: "text-[#f26b6b] border-[#f26b6b]/30 bg-[#f26b6b]/10" },
  INCREASING_ACTIVITY: { label: "SURGE", cls: "text-[#f19b65] border-[#e07b42]/30 bg-[#e07b42]/10" },
  MTF_CONFIRMATION: { label: "MTF", cls: "text-[#2dd4bf] border-[#2dd4bf]/30 bg-[#2dd4bf]/10" },
  PERSISTENT_SIGNAL: { label: "PERSISTENT", cls: "text-[#fbbf24] border-[#fbbf24]/30 bg-[#fbbf24]/10" },
  RESOLVED_ACTIVITY: { label: "RESOLVED", cls: "text-[#9c948c] border-white/15 bg-white/[0.04]" },
  WATCHLIST_ACTIVITY: { label: "WATCHLIST", cls: "text-[#f19b65] border-[#e07b42]/40 bg-[#e07b42]/15" },
};

export const LiveSurveillanceFeed: React.FC<LiveSurveillanceFeedProps> = ({
  items,
  loading,
  wsState,
  lastProcessedAt,
  onSelectInstrument,
  onSelectAlert,
}) => {
  const [activeTab, setActiveTab] = useState<FeedTab>("ALL");

  const filtered = useMemo(() => {
    return items.filter((item) => {
      if (activeTab === "BUYING") {
        return item.direction === "BUY" && item.kind !== "RESOLVED_ACTIVITY";
      }
      if (activeTab === "SELLING") {
        return item.direction === "SELL" && item.kind !== "RESOLVED_ACTIVITY";
      }
      if (activeTab === "MTF") return item.kind === "MTF_CONFIRMATION";
      if (activeTab === "PERSISTENT") return item.kind === "PERSISTENT_SIGNAL";
      if (activeTab === "RESOLVED") return item.kind === "RESOLVED_ACTIVITY";
      if (activeTab === "WATCHLIST") return item.watchlist_priority || item.kind === "WATCHLIST_ACTIVITY";
      return true;
    });
  }, [items, activeTab]);

  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#0c0b0a] flex flex-col overflow-hidden relative">
      {/* Header matching crisp dark Signal Intelligence feed */}
      <div className="px-4 py-3 border-b border-white/[0.07] bg-[#12100e] flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span
            className={`w-2 h-2 rounded-full ${
              wsState === "CONNECTED" ? "bg-[#3ee08f] shadow-[0_0_8px_#3ee08f]" : "bg-[#fbbf24]"
            }`}
          />
          <span className="text-xs font-semibold uppercase tracking-[0.14em] text-[#f5f2ef]">
            Signal Intelligence · Live Surveillance
          </span>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-[#8c857e] tabular-nums">
          <span>{filtered.length} signals</span>
          <Badge tone={wsState === "CONNECTED" ? "positive" : "neutral"}>
            <Radio className="w-3 h-3" />
            {wsState === "CONNECTED" ? "REALTIME" : "SYNC"}
          </Badge>
        </div>
      </div>

      {/* Category Filter Strip */}
      <div className="px-3 py-2 border-b border-white/[0.06] bg-[#100e0c] flex flex-wrap items-center gap-1">
        {FEED_TABS.map((t) => {
          const active = t.id === activeTab;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setActiveTab(t.id)}
              className={`px-2.5 py-1 rounded text-[11px] font-semibold tracking-wider transition-colors ${
                active
                  ? "bg-[#26211c] text-white border border-white/[0.12]"
                  : "text-[#8c857e] hover:text-[#e5dfd9] border border-transparent"
              }`}
            >
              {t.label}
            </button>
          );
        })}
      </div>

      {/* Chronological Feed List */}
      <div className="divide-y divide-white/[0.05] max-h-[520px] overflow-y-auto flex-1">
        {loading ? (
          <div className="p-4">
            <LoadingSkeleton lines={5} />
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title="No matching surveillance events"
              description="Triggered buy-side, sell-side, multi-timeframe, and priority watchlist events will stream here chronologically."
              kind="no_records"
            />
          </div>
        ) : (
          filtered.map((item) => {
            const badge = KIND_BADGE[item.kind] ?? KIND_BADGE.NEW_BUYING;
            const hhmm = new Date(item.timestamp).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              hour12: false,
            });
            const scoreColor =
              item.direction === "BUY"
                ? "text-[#3ee08f]"
                : item.direction === "SELL"
                  ? "text-[#f26b6b]"
                  : "text-[#9c948c]";

            return (
              <div
                key={item.event_id}
                onClick={() => {
                  if (item.alert_id && onSelectAlert) {
                    onSelectAlert(item.alert_id);
                  } else {
                    onSelectInstrument(item.instrument_key);
                  }
                }}
                className="px-4 py-3 hover:bg-white/[0.03] cursor-pointer transition-colors space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[#7d766f] tabular-nums">{hhmm}</span>
                    <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold tracking-wider ${badge.cls}`}>
                      {badge.label}
                    </span>
                    {item.watchlist_priority && (
                      <span className="inline-flex items-center gap-0.5 text-[10px] text-[#f19b65] font-medium">
                        <Star className="w-3 h-3 fill-[#e07b42]" /> PRIORITY
                      </span>
                    )}
                  </div>
                  <span className="text-[10px] uppercase tracking-wider text-[#7d766f]">
                    {item.provenance_kind.replace("_", " ")}
                  </span>
                </div>

                <div className="text-xs leading-relaxed text-[#d6d0c8]">
                  <span className="font-semibold text-[#f5f2ef]">{item.headline}</span>
                  {" — "}
                  <span className={scoreColor}>
                    {item.direction} Score {item.activity_score.toFixed(1)} · Conf {item.evidence_confidence.toFixed(0)}%
                  </span>
                  {" — "}
                  <span className="text-[#9c948c]">{item.summary}</span>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Compact System Footer Status Card inspired by reference */}
      <div className="px-4 py-2.5 border-t border-white/[0.07] bg-[#110f0d] flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-2 text-[#9c948c]">
          <span className="w-1.5 h-1.5 rounded-full bg-[#e07b42]" />
          <span className="uppercase tracking-wider text-[10px] font-semibold text-[#d6d0c8]">
            Surveillance Runtime
          </span>
          <span>· All detectors read-only · Mode: IN-APP</span>
        </div>
        <span className="text-[#7d766f] font-mono tabular-nums text-[10px]">
          {lastProcessedAt ? `Last scan ${new Date(lastProcessedAt).toLocaleTimeString()}` : "Awaiting cycle"}
        </span>
      </div>
    </div>
  );
};
