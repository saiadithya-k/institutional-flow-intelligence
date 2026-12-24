import React, { useMemo, useState } from "react";
import { Check, CheckCircle2, Eye, Search, ShieldAlert, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { AlertHistoryEntry, SurveillanceAlert } from "./types";

interface AlertCenterPanelProps {
  alerts: SurveillanceAlert[];
  loading: boolean;
  selectedAlert: SurveillanceAlert | null;
  history: AlertHistoryEntry[];
  onSelectAlert: (alert: SurveillanceAlert | null) => void;
  onAlertAction: (args: {
    alertId: string;
    action: "read" | "acknowledge" | "dismiss" | "resolve";
    note?: string;
  }) => Promise<unknown>;
  onInvestigateStock: (instrumentKey: string) => void;
}

type AlertFilter =
  | "ALL"
  | "ACTIVE"
  | "UNREAD"
  | "ACKNOWLEDGED"
  | "RESOLVED"
  | "BUY"
  | "SELL"
  | "WATCHLIST";

const FILTERS: Array<{ id: AlertFilter; label: string }> = [
  { id: "ALL", label: "All Alerts" },
  { id: "ACTIVE", label: "Active" },
  { id: "UNREAD", label: "Unread" },
  { id: "ACKNOWLEDGED", label: "Acknowledged" },
  { id: "RESOLVED", label: "Resolved" },
  { id: "BUY", label: "Buy-Side" },
  { id: "SELL", label: "Sell-Side" },
  { id: "WATCHLIST", label: "Watchlist Only" },
];

export const AlertCenterPanel: React.FC<AlertCenterPanelProps> = ({
  alerts,
  loading,
  selectedAlert,
  history,
  onSelectAlert,
  onAlertAction,
  onInvestigateStock,
}) => {
  const [filter, setFilter] = useState<AlertFilter>("ALL");
  const [symbolSearch, setSymbolSearch] = useState("");

  const filtered = useMemo(() => {
    const q = symbolSearch.trim().toUpperCase();
    return alerts.filter((a) => {
      if (q && !a.symbol.toUpperCase().includes(q) && !a.instrument_key.toUpperCase().includes(q)) {
        return false;
      }
      if (filter === "ACTIVE") {
        return ["DETECTED", "VALIDATING", "CONFIRMED", "ACTIVE"].includes(a.lifecycle_state);
      }
      if (filter === "UNREAD") return !a.is_read;
      if (filter === "ACKNOWLEDGED") return Boolean(a.acknowledged_at);
      if (filter === "RESOLVED") return a.lifecycle_state === "RESOLVED";
      if (filter === "BUY") return a.direction === "BUY";
      if (filter === "SELL") return a.direction === "SELL";
      if (filter === "WATCHLIST") return a.watchlist_priority;
      return true;
    });
  }, [alerts, filter, symbolSearch]);

  const stateTone = (st: string) => {
    if (st === "ACTIVE" || st === "CONFIRMED") return "accent";
    if (st === "VALIDATING" || st === "DETECTED") return "warning";
    if (st === "RESOLVED") return "cyan";
    return "neutral";
  };

  return (
    <>
      <div className="rounded-xl border border-white/[0.08] bg-[#12100e] overflow-hidden">
        {/* Filter Bar */}
        <div className="px-4 py-3 border-b border-white/[0.07] flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {FILTERS.map((f) => {
              const active = f.id === filter;
              return (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setFilter(f.id)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                    active
                      ? "bg-[#e07b42]/20 text-[#f19b65] border border-[#e07b42]/35"
                      : "text-[#8c857e] hover:text-[#f5f2ef] bg-white/[0.03] border border-white/[0.06]"
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[#7d766f] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={symbolSearch}
              onChange={(e) => setSymbolSearch(e.target.value)}
              placeholder="Search alert symbol..."
              aria-label="Search alerts"
              className="pl-8 pr-3 py-1.5 text-xs rounded-lg bg-[#0b0a09] border border-white/[0.09] text-[#f5f2ef] placeholder-[#6b655e] focus:outline-none focus:border-[#e07b42]"
            />
          </div>
        </div>

        {/* Alerts Table */}
        {loading ? (
          <div className="p-5">
            <LoadingSkeleton lines={5} />
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-6">
            <EmptyState
              title="No surveillance alerts match this filter"
              description="Alerts only activate when validated multi-detector institutional activity evidence clears configured thresholds."
              kind="no_records"
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.07] text-[10px] font-semibold uppercase tracking-wider text-[#8c857e] bg-[#0e0c0b]">
                  <th className="py-2.5 px-4">Symbol</th>
                  <th className="py-2.5 px-3">Direction</th>
                  <th className="py-2.5 px-3">State</th>
                  <th className="py-2.5 px-3">Score / Conf</th>
                  <th className="py-2.5 px-3">Trigger & Reason</th>
                  <th className="py-2.5 px-3">Provenance</th>
                  <th className="py-2.5 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05] text-xs">
                {filtered.map((a) => (
                  <tr
                    key={a.alert_id}
                    onClick={() => {
                      onSelectAlert(a);
                      if (!a.is_read) {
                        void onAlertAction({ alertId: a.alert_id, action: "read" });
                      }
                    }}
                    className={`cursor-pointer transition-colors hover:bg-white/[0.03] ${
                      !a.is_read ? "bg-[#e07b42]/[0.03]" : ""
                    }`}
                  >
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-2">
                        {!a.is_read && (
                          <span
                            className="w-2 h-2 rounded-full bg-[#e07b42] shrink-0"
                            title="Unread"
                          />
                        )}
                        <div>
                          <div className="font-semibold text-[#f5f2ef] flex items-center gap-1.5">
                            {a.symbol}
                            {a.watchlist_priority && (
                              <span className="text-[10px] text-[#f19b65] border border-[#e07b42]/30 px-1 rounded">
                                WL
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] text-[#8c857e]">{a.exchange}</div>
                        </div>
                      </div>
                    </td>
                    <td className="py-3 px-3">
                      <Badge
                        tone={
                          a.direction === "BUY"
                            ? "positive"
                            : a.direction === "SELL"
                              ? "negative"
                              : "neutral"
                        }
                      >
                        {a.direction}
                      </Badge>
                    </td>
                    <td className="py-3 px-3">
                      <Badge tone={stateTone(a.lifecycle_state)}>{a.lifecycle_state}</Badge>
                    </td>
                    <td className="py-3 px-3 tabular-nums">
                      <span className="font-semibold text-[#f5f2ef]">{a.activity_score.toFixed(1)}</span>
                      <span className="text-[#8c857e]"> / {a.evidence_confidence.toFixed(0)}%</span>
                    </td>
                    <td className="py-3 px-3 max-w-xs">
                      <div className="text-[#e5dfd9] font-medium truncate">
                        {a.category.replace(/_/g, " ")}
                      </div>
                      <div className="text-[11px] text-[#8c857e] truncate">{a.activation_reason}</div>
                    </td>
                    <td className="py-3 px-3">
                      <span className="text-[10px] uppercase tracking-wider text-[#9c948c]">
                        {a.provenance_kind.replace(/_/g, " ")}
                      </span>
                    </td>
                    <td
                      className="py-3 px-4 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="inline-flex items-center gap-1">
                        {!a.acknowledged_at && (
                          <button
                            type="button"
                            title="Acknowledge"
                            onClick={() => void onAlertAction({ alertId: a.alert_id, action: "acknowledge" })}
                            className="p-1.5 rounded-lg text-[#9c948c] hover:text-[#3ee08f] hover:bg-[#3ee08f]/10"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                        )}
                        {a.lifecycle_state !== "DISMISSED" && a.lifecycle_state !== "RESOLVED" && (
                          <button
                            type="button"
                            title="Dismiss"
                            onClick={() => void onAlertAction({ alertId: a.alert_id, action: "dismiss" })}
                            className="p-1.5 rounded-lg text-[#9c948c] hover:text-[#f26b6b] hover:bg-[#f26b6b]/10"
                          >
                            <XCircle className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Explainability Inspection Drawer */}
      <DrawerPanel
        open={Boolean(selectedAlert)}
        onClose={() => onSelectAlert(null)}
        title={selectedAlert ? `${selectedAlert.symbol} (${selectedAlert.exchange}) — Explainability` : ""}
        subtitle={selectedAlert ? `${selectedAlert.category.replace(/_/g, " ")} · Policy v${selectedAlert.policy_version}` : undefined}
      >
        {selectedAlert && (
          <div className="space-y-5 text-xs">
            {/* Summary metrics */}
            <div className="grid grid-cols-3 gap-2">
              <div className="p-3 rounded-lg bg-white/[0.03] border border-white/[0.06]">
                <div className="text-[10px] uppercase text-[#8c857e]">Activity Score</div>
                <div className="text-base font-semibold text-[#f5f2ef] tabular-nums mt-0.5">
                  {selectedAlert.activity_score.toFixed(1)}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-white/[0.03] border border-white/[0.06]">
                <div className="text-[10px] uppercase text-[#8c857e]">Confidence</div>
                <div className="text-base font-semibold text-[#2dd4bf] tabular-nums mt-0.5">
                  {selectedAlert.evidence_confidence.toFixed(1)}%
                </div>
              </div>
              <div className="p-3 rounded-lg bg-white/[0.03] border border-white/[0.06]">
                <div className="text-[10px] uppercase text-[#8c857e]">Intensity</div>
                <div className="text-base font-semibold text-[#f19b65] tabular-nums mt-0.5">
                  {selectedAlert.activity_intensity.toFixed(1)}
                </div>
              </div>
            </div>

            {/* Activation reason + Provenance guard */}
            <div className="p-3.5 rounded-lg bg-[#0b0a09] border border-white/[0.08] space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-[#f19b65]">
                  Activation Evidence
                </span>
                <Badge tone={stateTone(selectedAlert.lifecycle_state)}>{selectedAlert.lifecycle_state}</Badge>
              </div>
              <p className="text-[#e5dfd9] leading-relaxed">{selectedAlert.activation_reason}</p>
              {selectedAlert.resolution_reason && (
                <p className="text-[#9c948c]">Resolution: {selectedAlert.resolution_reason}</p>
              )}
              <div className="pt-2 border-t border-white/[0.06] flex items-start gap-2 text-[11px] text-[#9c948c]">
                <ShieldAlert className="w-4 h-4 text-[#fbbf24] shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold text-[#d6d0c8]">
                    Provenance: {selectedAlert.provenance_kind} ({selectedAlert.data_provenance.provider_code})
                  </span>
                  <p className="mt-0.5">{selectedAlert.data_provenance.note}</p>
                </div>
              </div>
            </div>

            {/* Detector Contributions */}
            <div className="space-y-2">
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                Detector Contributions ({selectedAlert.detector_contributions.length})
              </h4>
              {selectedAlert.detector_contributions.length === 0 ? (
                <p className="text-[#7d766f]">Triggered via flow strength threshold metrics.</p>
              ) : (
                <div className="space-y-1.5">
                  {selectedAlert.detector_contributions.map((d) => (
                    <div
                      key={d.detector_name}
                      className="p-2.5 rounded-lg bg-white/[0.025] border border-white/[0.06] flex items-center justify-between gap-2"
                    >
                      <div>
                        <div className="font-medium text-[#f5f2ef]">{d.detector_name}</div>
                        <div className="text-[10px] text-[#8c857e]">
                          {d.reason_codes.join(", ") || d.status}
                        </div>
                      </div>
                      <span className="font-mono text-[#3ee08f] tabular-nums">
                        {d.confidence_score.toFixed(0)}%
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Timeframe Confirmations */}
            {selectedAlert.timeframe_confirmations.length > 0 && (
              <div className="space-y-2">
                <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                  Timeframe Confirmations
                </h4>
                <div className="grid grid-cols-3 gap-2">
                  {selectedAlert.timeframe_confirmations.map((tf) => (
                    <div
                      key={tf.timeframe}
                      className="p-2 rounded-lg bg-white/[0.025] border border-white/[0.06] text-center"
                    >
                      <div className="font-mono font-semibold text-[#f5f2ef]">{tf.timeframe}</div>
                      <div
                        className={`text-[10px] font-semibold ${
                          tf.direction === "BUY"
                            ? "text-[#3ee08f]"
                            : tf.direction === "SELL"
                              ? "text-[#f26b6b]"
                              : "text-[#8c857e]"
                        }`}
                      >
                        {tf.direction} {tf.confirmed ? "✓" : ""}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Lifecycle History */}
            <div className="space-y-2">
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                Lifecycle Audit Trail
              </h4>
              <div className="space-y-2">
                {history.map((h) => (
                  <div
                    key={h.history_id}
                    className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06] space-y-0.5"
                  >
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-[#f5f2ef]">
                        {h.previous_state ? `${h.previous_state} → ${h.new_state}` : h.new_state}
                      </span>
                      <span className="font-mono text-[#7d766f]">
                        {new Date(h.recorded_at).toLocaleTimeString()}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#9c948c]">{h.reason}</p>
                    <div className="text-[10px] text-[#6b655e]">Actor: {h.actor}</div>
                  </div>
                ))}
              </div>
            </div>

            {/* Action Buttons */}
            <div className="pt-2 border-t border-white/[0.08] flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  onInvestigateStock(selectedAlert.instrument_key);
                  onSelectAlert(null);
                }}
              >
                <Eye className="w-3.5 h-3.5" />
                Investigate Stock
              </Button>
              {!selectedAlert.acknowledged_at && (
                <Button
                  size="sm"
                  onClick={() =>
                    void onAlertAction({ alertId: selectedAlert.alert_id, action: "acknowledge" })
                  }
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Acknowledge
                </Button>
              )}
              {selectedAlert.lifecycle_state !== "RESOLVED" &&
                selectedAlert.lifecycle_state !== "DISMISSED" && (
                  <>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        void onAlertAction({ alertId: selectedAlert.alert_id, action: "resolve" })
                      }
                    >
                      Resolve
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      onClick={() =>
                        void onAlertAction({ alertId: selectedAlert.alert_id, action: "dismiss" })
                      }
                    >
                      Dismiss
                    </Button>
                  </>
                )}
            </div>
          </div>
        )}
      </DrawerPanel>
    </>
  );
};
