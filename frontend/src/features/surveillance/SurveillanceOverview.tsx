import React from "react";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { ageText, secondsSince } from "@/lib/labels";
import { SurveillanceStatusResponse } from "./types";
import { WsConnectionState } from "./useSurveillanceData";

interface SurveillanceOverviewProps {
  status?: SurveillanceStatusResponse;
  loading: boolean;
  wsState: WsConnectionState;
  runningCycle: boolean;
  onRunCycle: () => void;
}

const CONNECTION: Record<WsConnectionState, { text: string; dot: string }> = {
  CONNECTED: { text: "Live updates", dot: "bg-[#3ee08f]" },
  CONNECTING: { text: "Connecting", dot: "bg-[#fbbf24]" },
  POLLING: { text: "Updates every 10 s", dot: "bg-[#fbbf24]" },
  DISCONNECTED: { text: "Reconnecting", dot: "bg-[#fbbf24]" },
};

export const SurveillanceOverview: React.FC<SurveillanceOverviewProps> = ({
  status,
  loading,
  wsState,
  runningCycle,
  onRunCycle,
}) => {
  const connection = CONNECTION[wsState];
  const figures: Array<{ label: string; value: number; color?: string }> = [
    { label: "Stocks watched", value: status?.priority_watchlist_instruments ?? 0 },
    { label: "Buying alerts", value: status?.active_buying_alerts ?? 0, color: "#3ee08f" },
    { label: "Selling alerts", value: status?.active_selling_alerts ?? 0, color: "#f26b6b" },
    { label: "Being checked", value: status?.validating_alerts ?? 0, color: "#fbbf24" },
    { label: "Unread", value: status?.unread_alerts ?? 0, color: "#f19b65" },
  ];
  return (
    <section aria-label="Surveillance Overview" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#f5f2ef]">Institutional Activity</h1>
          <p className="text-[13px] text-[#9c948c] mt-0.5">
            Unusual buying and selling in your watchlist, with the evidence behind each result.
          </p>
        </div>
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-2 text-xs text-[#b5ada5]">
            <span className={`w-1.5 h-1.5 rounded-full ${connection.dot}`} />
            {connection.text}
            {status?.last_processed_at && (
              <span className="text-[#8c857e]">· checked {ageText(secondsSince(status.last_processed_at))}</span>
            )}
          </span>
          <Button variant="secondary" size="sm" disabled={runningCycle} onClick={onRunCycle}>
            <RefreshCw className={`w-3.5 h-3.5 ${runningCycle ? "animate-spin" : ""}`} />
            {runningCycle ? "Checking" : "Check now"}
          </Button>
        </div>
      </div>

      <dl className="flex flex-wrap items-baseline gap-x-8 gap-y-2 py-3 border-y border-white/[0.07]">
        {figures.map((f) => (
          <div key={f.label} className="flex items-baseline gap-2">
            <dd
              className="text-lg font-semibold tabular-nums"
              style={{ color: !loading && f.value > 0 && f.color ? f.color : "#f5f2ef" }}
            >
              {loading ? "–" : f.value}
            </dd>
            <dt className="text-xs text-[#9c948c]">{f.label}</dt>
          </div>
        ))}
        {status?.health_status === "DEGRADED" && (
          <div className="text-xs text-[#f26b6b]">The last check had errors. See Pipeline Monitoring.</div>
        )}
      </dl>
      {(status?.coverage_notes?.length ?? 0) > 0 && (
        <p className="text-xs text-[#fbbf24]">{status?.coverage_notes.join(" ")}</p>
      )}
    </section>
  );
};
