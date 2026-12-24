import React from "react";
import { ShieldAlert, Star } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { StockInvestigationResponse, SurveillanceStockState } from "./types";

interface StockInvestigationPanelProps {
  universe: SurveillanceStockState[];
  selectedInstrumentKey: string | null;
  investigation?: StockInvestigationResponse;
  loading: boolean;
  onSelectInstrument: (key: string) => void;
}

export const StockInvestigationPanel: React.FC<StockInvestigationPanelProps> = ({
  universe,
  selectedInstrumentKey,
  investigation,
  loading,
  onSelectInstrument,
}) => {
  const stock = investigation?.stock;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {/* Left Universe List */}
      <div className="lg:col-span-4 rounded-xl border border-white/[0.08] bg-[#12100e] overflow-hidden flex flex-col max-h-[600px]">
        <div className="px-4 py-3 border-b border-white/[0.07]">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#f5f2ef]">
            Monitored Universe ({universe.length})
          </h2>
          <p className="text-[11px] text-[#8c857e]">Select an instrument to inspect detector & MTF evidence</p>
        </div>

        <div className="divide-y divide-white/[0.05] overflow-y-auto flex-1">
          {universe.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No universe stocks evaluated yet"
                description="Add a watchlist symbol or wait for flow candidates/scores to populate the surveillance ledger."
                kind="zero"
              />
            </div>
          ) : (
            universe.map((item) => {
              const active = item.instrument_key === selectedInstrumentKey;
              return (
                <button
                  key={item.instrument_key}
                  type="button"
                  onClick={() => onSelectInstrument(item.instrument_key)}
                  className={`w-full text-left px-4 py-2.5 flex items-center justify-between gap-2 transition-colors ${
                    active ? "bg-[#221d18] border-l-2 border-[#e07b42]" : "hover:bg-white/[0.025]"
                  }`}
                >
                  <div>
                    <div className="text-xs font-semibold text-[#f5f2ef] flex items-center gap-1.5">
                      {item.symbol}
                      {item.watchlist_priority && (
                        <Star className="w-3 h-3 text-[#f19b65] fill-[#e07b42]" />
                      )}
                    </div>
                    <div className="text-[10px] text-[#8c857e]">
                      {item.exchange} · {item.provenance_kind}
                    </div>
                  </div>
                  <div className="text-right tabular-nums">
                    <div
                      className={`text-xs font-semibold ${
                        item.direction === "BUY"
                          ? "text-[#3ee08f]"
                          : item.direction === "SELL"
                            ? "text-[#f26b6b]"
                            : "text-[#9c948c]"
                      }`}
                    >
                      {item.direction}
                    </div>
                    <div className="text-[10px] text-[#8c857e]">
                      B {item.buying_score.toFixed(0)} / S {item.selling_score.toFixed(0)}
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* Right Deep Investigation Panel */}
      <div className="lg:col-span-8 rounded-xl border border-white/[0.08] bg-[#12100e] p-5 space-y-5">
        {loading ? (
          <LoadingSkeleton lines={8} />
        ) : !stock ? (
          <EmptyState
            title="Select a stock to investigate"
            description="Choose an instrument from the monitored universe, Priority Watchlist, or Live Surveillance Feed."
            kind="no_records"
          />
        ) : (
          <>
            <div className="flex flex-wrap items-start justify-between gap-3 pb-4 border-b border-white/[0.07]">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-semibold text-[#f5f2ef]">{stock.symbol}</h2>
                  <Badge tone="neutral">{stock.exchange}</Badge>
                  <Badge tone="neutral">{stock.market}</Badge>
                  <Badge
                    tone={
                      stock.direction === "BUY"
                        ? "positive"
                        : stock.direction === "SELL"
                          ? "negative"
                          : "neutral"
                    }
                  >
                    {stock.direction}
                  </Badge>
                </div>
                <p className="text-xs text-[#8c857e] mt-1">
                  Provider: {stock.provider_code} · Coverage: {stock.coverage_status} · Persistence:{" "}
                  {stock.persistence_windows} windows
                </p>
              </div>
              {investigation && investigation.watchlist_memberships.length > 0 && (
                <Badge tone="accent">
                  Watchlist: {investigation.watchlist_memberships.join(", ")}
                </Badge>
              )}
            </div>

            {/* Independent Score Gauges (preserving BUY/SELL separation) */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3 rounded-lg bg-[#0b0a09] border border-[#3ee08f]/25">
                <div className="text-[10px] uppercase text-[#8c857e]">Buying Score</div>
                <div className="text-xl font-semibold text-[#3ee08f] tabular-nums mt-0.5">
                  {stock.buying_score.toFixed(1)}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-[#0b0a09] border border-[#f26b6b]/25">
                <div className="text-[10px] uppercase text-[#8c857e]">Selling Score</div>
                <div className="text-xl font-semibold text-[#f26b6b] tabular-nums mt-0.5">
                  {stock.selling_score.toFixed(1)}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-[#0b0a09] border border-white/[0.08]">
                <div className="text-[10px] uppercase text-[#8c857e]">Activity Intensity</div>
                <div className="text-xl font-semibold text-[#f19b65] tabular-nums mt-0.5">
                  {stock.activity_intensity.toFixed(1)}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-[#0b0a09] border border-white/[0.08]">
                <div className="text-[10px] uppercase text-[#8c857e]">Evidence Confidence</div>
                <div className="text-xl font-semibold text-[#2dd4bf] tabular-nums mt-0.5">
                  {stock.evidence_confidence.toFixed(1)}%
                </div>
              </div>
            </div>

            {/* Provenance Box */}
            <div className="p-3.5 rounded-lg bg-[#0e0c0b] border border-white/[0.07] flex items-start gap-2.5 text-xs">
              <ShieldAlert className="w-4 h-4 text-[#fbbf24] shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-[#f5f2ef]">
                  Data Provenance: {stock.provenance_kind}
                </div>
                <p className="text-[#9c948c] mt-0.5">{stock.data_provenance.note}</p>
              </div>
            </div>

            {/* Detector Contributions + MTF Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                  Detector Contributions
                </h3>
                {stock.detector_contributions.length === 0 ? (
                  <p className="text-xs text-[#7d766f]">No active detector contributions recorded.</p>
                ) : (
                  stock.detector_contributions.map((d) => (
                    <div
                      key={d.detector_name}
                      className="p-2.5 rounded-lg bg-white/[0.025] border border-white/[0.06] flex items-center justify-between text-xs"
                    >
                      <div>
                        <div className="font-medium text-[#f5f2ef]">{d.detector_name}</div>
                        <div className="text-[10px] text-[#8c857e]">{d.status}</div>
                      </div>
                      <span className="font-mono text-[#3ee08f] tabular-nums">
                        {d.confidence_score.toFixed(0)}%
                      </span>
                    </div>
                  ))
                )}
              </div>

              <div className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                  Multi-Timeframe Confirmations
                </h3>
                {stock.timeframe_confirmations.length === 0 ? (
                  <p className="text-xs text-[#7d766f]">No multi-timeframe evaluations available.</p>
                ) : (
                  <div className="grid grid-cols-3 gap-2">
                    {stock.timeframe_confirmations.map((tf) => (
                      <div
                        key={tf.timeframe}
                        className="p-2.5 rounded-lg bg-white/[0.025] border border-white/[0.06] text-center text-xs"
                      >
                        <div className="font-mono font-semibold text-[#f5f2ef]">{tf.timeframe}</div>
                        <div
                          className={`text-[11px] font-semibold mt-0.5 ${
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
                )}
              </div>
            </div>

            {/* Alert History */}
            <div className="space-y-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e]">
                Stock Alert History ({investigation?.alert_history.length ?? 0})
              </h3>
              {!investigation || investigation.alert_history.length === 0 ? (
                <p className="text-xs text-[#7d766f]">No alert transitions recorded for this instrument.</p>
              ) : (
                <div className="space-y-1.5 max-h-48 overflow-y-auto">
                  {investigation.alert_history.map((h) => (
                    <div
                      key={h.history_id}
                      className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.05] flex items-center justify-between gap-2 text-xs"
                    >
                      <div>
                        <span className="font-semibold text-[#f5f2ef]">
                          {h.previous_state ? `${h.previous_state} → ${h.new_state}` : h.new_state}
                        </span>
                        <p className="text-[11px] text-[#9c948c]">{h.reason}</p>
                      </div>
                      <span className="text-[10px] font-mono text-[#7d766f] shrink-0">
                        {new Date(h.recorded_at).toLocaleTimeString()}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
};
