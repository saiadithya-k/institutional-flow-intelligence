import React, { useMemo, useState } from "react";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { useAuth } from "@/features/auth/AuthContext";
import { LiveQuote, useLiveQuotes } from "./useLiveQuotes";

const money = (value: number) => value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const signed = (value: number | null, suffix = "") => (value === null ? "–" : `${value > 0 ? "+" : ""}${money(value)}${suffix}`);
const tone = (value: number | null) => (value === null || value === 0 ? "#d6cfc7" : value > 0 ? "#3ee08f" : "#f26b6b");

const Status: React.FC<{ quote: LiveQuote }> = ({ quote }) => (
  <span style={{ color: quote.status === "LIVE" ? "#3ee08f" : "#9c948c" }}>
    {quote.status === "LIVE" ? "Live" : "Last price"}
  </span>
);

/** Indian and US prices on the Markets page. */
export const LivePrices: React.FC = () => {
  const { user } = useAuth();
  const quotesQ = useLiveQuotes();
  const [market, setMarket] = useState("INR");
  const items = useMemo(() => quotesQ.data?.items ?? [], [quotesQ.data]);
  if (!user?.is_super_admin) return null;

  const indices = items.filter((q) => q.kind !== "STOCK");
  const stocks = items.filter((q) => q.kind === "STOCK" && q.currency === market);
  const count = (currency: string) => items.filter((q) => q.kind === "STOCK" && q.currency === currency).length;
  const problems = (quotesQ.data?.sources ?? []).filter((s) => s.state !== "OK" || (s.provider === "UPSTOX" && s.message));

  return (
    <section aria-label="Live prices" className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-[#f5f2ef]">Live prices</h2>
        <p className="text-[13px] text-[#9c948c]">
          Indian and US stocks and indices, updated every 10 seconds. These are prices, not trades, so they are not used for buying or selling pressure.
        </p>
      </div>
      {quotesQ.isLoading && <LoadingSkeleton lines={3} />}
      {quotesQ.isError && <p className="text-[13px] text-[#f26b6b]">Prices could not be loaded.</p>}
      {problems.map((s) => (
        <p key={s.provider} role="status" className="text-[13px] text-[#fbbf24]">
          {s.covers}: {s.message}
        </p>
      ))}
      {indices.length > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3">
          {indices.map((q) => (
            <div key={`${q.exchange}:${q.symbol}`} className="terminal-panel px-4 py-3 min-w-0">
              <p className="text-xs font-semibold text-[#d6cfc7] truncate">{q.symbol}</p>
              <p className="text-[11px] text-[#8c857e] truncate">{q.kind === "INDEX_FUND" ? q.name : q.exchange}</p>
              <p className="mt-1 text-lg font-semibold text-[#f5f2ef] tabular-nums">{money(q.price)}</p>
              <p className="text-xs tabular-nums flex justify-between gap-2">
                <span style={{ color: tone(q.change_pct) }}>{signed(q.change_pct, "%")}</span>
                <Status quote={q} />
              </p>
            </div>
          ))}
        </div>
      )}
      {items.some((q) => q.kind === "STOCK") && (
        <>
          <Tabs
            activeTab={market}
            onChange={setMarket}
            tabs={[
              { id: "INR", label: "Indian stocks", count: count("INR") },
              { id: "USD", label: "US stocks", count: count("USD") },
            ]}
          />
          <div className="max-h-[420px] overflow-y-auto rounded-2xl">
            <DataTable
              columns={[
                { key: "s", header: "Stock", render: (q: LiveQuote) => <span className="font-semibold text-[#f5f2ef]">{q.symbol}</span> },
                { key: "n", header: "Company", render: (q: LiveQuote) => q.name },
                { key: "p", header: "Price", align: "right" as const, render: (q: LiveQuote) => <span className="tabular-nums">{q.currency === "INR" ? "₹" : "$"}{money(q.price)}</span> },
                { key: "c", header: "Change", align: "right" as const, render: (q: LiveQuote) => <span className="tabular-nums" style={{ color: tone(q.change) }}>{signed(q.change)}</span> },
                { key: "d", header: "Change %", align: "right" as const, render: (q: LiveQuote) => <span className="tabular-nums" style={{ color: tone(q.change_pct) }}>{signed(q.change_pct, "%")}</span> },
                { key: "t", header: "Last trade", align: "right" as const, render: (q: LiveQuote) => (q.as_of ? new Date(q.as_of).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "–") },
                { key: "x", header: "Status", align: "right" as const, render: (q: LiveQuote) => <Status quote={q} /> },
              ]}
              rows={stocks}
              rowKey={(q) => `${q.exchange}:${q.symbol}`}
              emptyTitle="No prices for this market"
              emptyDescription="The message above says what is missing."
            />
          </div>
        </>
      )}
    </section>
  );
};
