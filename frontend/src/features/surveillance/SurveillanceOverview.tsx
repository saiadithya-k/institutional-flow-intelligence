import React from "react";
import {
  Activity,
  AlertTriangle,
  Bell,
  CheckCircle2,
  Eye,
  Radio,
  RefreshCw,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { MetricCard } from "@/components/ui/MetricCard";
import { SurveillanceStatusResponse } from "./types";
import { WsConnectionState } from "./useSurveillanceData";

interface SurveillanceOverviewProps {
  status?: SurveillanceStatusResponse;
  loading: boolean;
  wsState: WsConnectionState;
  runningCycle: boolean;
  onRunCycle: () => void;
}

export const SurveillanceOverview: React.FC<SurveillanceOverviewProps> = ({
  status,
  loading,
  wsState,
  runningCycle,
  onRunCycle,
}) => {
  const health = status?.health_status ?? "IDLE";
  const healthTone =
    health === "HEALTHY"
      ? "positive"
      : health === "DEGRADED"
        ? "negative"
        : health === "PARTIAL_COVERAGE"
          ? "warning"
          : "default";

  const wsBadgeTone =
    wsState === "CONNECTED" ? "positive" : wsState === "POLLING" ? "warning" : "neutral";

  const lastTs = status?.last_processed_at
    ? new Date(status.last_processed_at).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "Not yet run";

  return (
    <section className="space-y-3" aria-label="Surveillance Overview">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-[#e07b42]/15 border border-[#e07b42]/30 flex items-center justify-center text-[#f19b65]">
            <ShieldCheck className="w-4 h-4" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-[#f5f2ef] tracking-tight">
              Institutional Activity Surveillance
            </h1>
            <p className="text-xs text-[#8c857e]">
              Continuous universe & priority watchlist monitoring · Last cycle:{" "}
              <span className="text-[#d6d0c8] tabular-nums">{lastTs}</span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={wsBadgeTone}>
            <Radio className="w-3 h-3" />
            {wsState === "CONNECTED" ? "WS LIVE" : wsState === "POLLING" ? "POLLING" : wsState}
          </Badge>
          <Badge tone={status?.live_trading_enabled ? "warning" : "neutral"}>
            IN-APP ONLY · LIVE TRADING OFF
          </Badge>
          <Button
            variant="secondary"
            size="sm"
            disabled={runningCycle}
            onClick={onRunCycle}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${runningCycle ? "animate-spin" : ""}`} />
            {runningCycle ? "Running..." : "Run Surveillance Cycle"}
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2.5">
        <MetricCard
          label="Engine Health"
          value={health}
          tone={healthTone}
          subtext={`${status?.cycles_completed ?? 0} cycles`}
          loading={loading}
          icon={<Activity className="w-3.5 h-3.5" />}
        />
        <MetricCard
          label="Universe"
          value={status?.monitored_instruments ?? 0}
          numericValue={status?.monitored_instruments ?? 0}
          subtext="monitored symbols"
          loading={loading}
          icon={<Eye className="w-3.5 h-3.5" />}
        />
        <MetricCard
          label="Watchlist Priority"
          value={status?.priority_watchlist_instruments ?? 0}
          numericValue={status?.priority_watchlist_instruments ?? 0}
          tone="accent"
          subtext="priority scheduled"
          loading={loading}
        />
        <MetricCard
          label="Active Buy Alerts"
          value={status?.active_buying_alerts ?? 0}
          numericValue={status?.active_buying_alerts ?? 0}
          tone="positive"
          subtext="buy-side signals"
          loading={loading}
          icon={<TrendingUp className="w-3.5 h-3.5 text-[#3ee08f]" />}
        />
        <MetricCard
          label="Active Sell Alerts"
          value={status?.active_selling_alerts ?? 0}
          numericValue={status?.active_selling_alerts ?? 0}
          tone="negative"
          subtext="sell-side signals"
          loading={loading}
          icon={<TrendingDown className="w-3.5 h-3.5 text-[#f26b6b]" />}
        />
        <MetricCard
          label="Validating"
          value={status?.validating_alerts ?? 0}
          numericValue={status?.validating_alerts ?? 0}
          tone="warning"
          subtext="awaiting confirmation"
          loading={loading}
          icon={<AlertTriangle className="w-3.5 h-3.5" />}
        />
        <MetricCard
          label="Resolved"
          value={status?.resolved_alerts ?? 0}
          numericValue={status?.resolved_alerts ?? 0}
          tone="cyan"
          subtext="completed lifecycle"
          loading={loading}
          icon={<CheckCircle2 className="w-3.5 h-3.5" />}
        />
        <MetricCard
          label="Unread"
          value={status?.unread_alerts ?? 0}
          numericValue={status?.unread_alerts ?? 0}
          tone={(status?.unread_alerts ?? 0) > 0 ? "accent" : "default"}
          subtext="in-app inbox"
          loading={loading}
          icon={<Bell className="w-3.5 h-3.5" />}
        />
      </div>

      {status && status.coverage_notes.length > 0 && (
        <div className="rounded-xl border border-white/[0.07] bg-[#12100e] px-3.5 py-2 flex flex-wrap items-center gap-3 text-xs text-[#9c948c]">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-[#f19b65]">
            Telemetry Notice
          </span>
          {status.coverage_notes.map((n, i) => (
            <span key={i}>{n}</span>
          ))}
        </div>
      )}
    </section>
  );
};
