import React, { useMemo, useState } from "react";
import { BellRing, Plus, Search, Star, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { directionText } from "./EvidenceView";
import { SurveillanceWatchlist } from "./types";

interface PriorityWatchlistPanelProps {
  watchlists: SurveillanceWatchlist[];
  loading: boolean;
  mutating: boolean;
  onAddStock: (args: {
    watchlistId: string;
    symbol: string;
    exchange: string;
    market: string;
    priorityLevel: number;
  }) => Promise<unknown>;
  onRemoveStock: (args: { watchlistId: string; itemId: string }) => Promise<unknown>;
  onInvestigate: (instrumentKey: string) => void;
}

const EXCHANGE_MARKET_MAP: Record<string, string> = {
  NSE: "INDIA",
  BSE: "INDIA",
  NASDAQ: "UNITED_STATES",
  NYSE: "UNITED_STATES",
  BINANCE: "CRYPTO",
  COINBASE: "CRYPTO",
  KRAKEN: "CRYPTO",
};

export const PriorityWatchlistPanel: React.FC<PriorityWatchlistPanelProps> = ({
  watchlists,
  loading,
  mutating,
  onAddStock,
  onRemoveStock,
  onInvestigate,
}) => {
  // The stocks you add must go into your own list, not into a team list that happens to come first.
  const activeWatchlist = watchlists.find((w) => w.access_scope === "PERSONAL") ?? watchlists[0] ?? null;
  const [symbol, setSymbol] = useState("");
  const [exchange, setExchange] = useState("NSE");
  const [priorityLevel, setPriorityLevel] = useState(1);
  const [searchTerm, setSearchTerm] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const items = useMemo(() => {
    const raw = activeWatchlist?.items ?? [];
    if (!searchTerm.trim()) return raw;
    const q = searchTerm.trim().toUpperCase();
    return raw.filter(
      (i) => i.symbol.toUpperCase().includes(q) || i.exchange.toUpperCase().includes(q)
    );
  }, [activeWatchlist, searchTerm]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const clean = symbol.trim().toUpperCase();
    if (!clean || !activeWatchlist) return;
    try {
      await onAddStock({
        watchlistId: activeWatchlist.id,
        symbol: clean,
        exchange,
        market: EXCHANGE_MARKET_MAP[exchange] ?? "INDIA",
        priorityLevel,
      });
      setSymbol("");
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to add instrument.");
    }
  };

  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#12100e] flex flex-col overflow-hidden">
      <div className="px-4 py-3 border-b border-white/[0.07] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Star className="w-4 h-4 text-[#f19b65] fill-[#e07b42]/40" />
          <div>
            <h2 className="text-sm font-semibold text-[#f5f2ef]">Watchlist</h2>
            <p className="text-[11px] text-[#8c857e]">Only these stocks are monitored</p>
          </div>
        </div>
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#7d766f] absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Filter watchlist..."
            aria-label="Filter watchlist"
            className="pl-8 pr-3 py-1.5 text-xs rounded-lg bg-[#0b0a09] border border-white/[0.09] text-[#f5f2ef] placeholder-[#6b655e] focus:outline-none focus:border-[#e07b42]"
          />
        </div>
      </div>

      {/* Add Instrument Form */}
      <form
        onSubmit={handleSubmit}
        className="px-4 py-3 border-b border-white/[0.06] bg-[#0e0c0b] flex flex-wrap items-center gap-2"
      >
        <input
          type="text"
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          placeholder="Symbol (e.g. HDFCBANK)"
          aria-label="Watchlist stock symbol"
          className="flex-1 min-w-[140px] px-3 py-1.5 text-xs rounded-lg bg-[#161311] border border-white/[0.1] text-[#f5f2ef] placeholder-[#6b655e] focus:outline-none focus:border-[#e07b42]"
        />
        <select
          value={exchange}
          onChange={(e) => setExchange(e.target.value)}
          aria-label="Select exchange"
          className="px-2.5 py-1.5 text-xs rounded-lg bg-[#161311] border border-white/[0.1] text-[#f5f2ef] focus:outline-none focus:border-[#e07b42]"
        >
          {Object.keys(EXCHANGE_MARKET_MAP).map((ex) => (
            <option key={ex} value={ex}>
              {ex}
            </option>
          ))}
        </select>
        <select
          value={priorityLevel}
          onChange={(e) => setPriorityLevel(Number(e.target.value))}
          aria-label="Monitoring priority"
          className="px-2.5 py-1.5 text-xs rounded-lg bg-[#161311] border border-white/[0.1] text-[#f5f2ef] focus:outline-none focus:border-[#e07b42]"
        >
          <option value={1}>High priority</option>
          <option value={2}>Medium priority</option>
          <option value={3}>Low priority</option>
        </select>
        <Button type="submit" size="sm" disabled={mutating || !symbol.trim() || !activeWatchlist}>
          <Plus className="w-3.5 h-3.5" />
          {mutating ? "Adding..." : "Add Stock"}
        </Button>
        {formError && <span className="text-[11px] text-[#f26b6b] w-full">{formError}</span>}
      </form>

      {/* Watchlist Items List */}
      <div className="divide-y divide-white/[0.05] max-h-[460px] overflow-y-auto flex-1">
        {loading ? (
          <div className="p-4">
            <LoadingSkeleton lines={4} />
          </div>
        ) : items.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title="No stocks on the watchlist"
              description="Add a symbol above, for example AAPL on NASDAQ or HDFCBANK on NSE."
              kind="no_records"
            />
          </div>
        ) : (
          items.map((item) => {
            const dirTone =
              item.direction === "BUY"
                ? "positive"
                : item.direction === "SELL"
                  ? "negative"
                  : "neutral";

            return (
              <div
                key={item.id}
                className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-white/[0.025] transition-colors"
              >
                <button
                  type="button"
                  onClick={() => onInvestigate(item.instrument_key)}
                  className="text-left min-w-0 flex-1"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-[#f5f2ef]">{item.symbol}</span>
                    <span className="text-[10px] px-1.5 py-0.2 rounded bg-white/[0.05] text-[#9c948c]">
                      {item.exchange}
                    </span>
                    <span className="text-[10px] text-[#f19b65] font-mono">P{item.priority_level}</span>
                  </div>
                  <div className="mt-1 flex items-center gap-3 text-[11px] text-[#8c857e] tabular-nums">
                    <span>Score: {item.latest_activity_score.toFixed(1)}</span>
                    <span>Conf: {item.evidence_confidence.toFixed(0)}%</span>
                  </div>
                </button>

                <div className="flex items-center gap-2 shrink-0">
                  <Badge tone={dirTone}>{directionText(item.direction)}</Badge>
                  {item.active_alert_count > 0 && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#e07b42]/15 border border-[#e07b42]/30 text-[10px] font-semibold text-[#f19b65] tabular-nums">
                      <BellRing className="w-3 h-3" />
                      {item.active_alert_count}
                    </span>
                  )}
                  <button
                    type="button"
                    aria-label={`Remove ${item.symbol} from watchlist`}
                    onClick={() =>
                      activeWatchlist &&
                      onRemoveStock({ watchlistId: activeWatchlist.id, itemId: item.id })
                    }
                    className="p-1.5 rounded-lg text-[#7d766f] hover:text-[#f26b6b] hover:bg-[#f26b6b]/10 transition-colors"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
