import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, Lock, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { Input } from "@/components/ui/Input";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/ToastProvider";
import { formatTimestamp } from "@/lib/format";
import { PAPER_EXCHANGES } from "@/lib/paperExchanges";
import { apiRequest } from "@/services/apiClient";
import { ApiError, PaperAccountItem } from "@/types/api";

// The server checks waiting orders and position values every 30 seconds.
const REFRESH_MS = 30_000;
const WAITING = ["PENDING_TRIGGER", "PARTIALLY_FILLED"];

export const PaperTradingPage: React.FC = () => {
  const qc = useQueryClient();
  const { pushToast } = useToast();
  const [selectedAcct, setSelectedAcct] = useState<string>("");
  const [tab, setTab] = useState("positions");
  const [lastOrderOutcome, setLastOrderOutcome] = useState<Record<string, unknown> | null>(null);

  const [newName, setNewName] = useState("Quantitative Research Desk");
  const [newCap, setNewCap] = useState("1000000");

  const [orderSymbol, setOrderSymbol] = useState("RELIANCE");
  const [orderSide, setOrderSide] = useState<"BUY" | "SELL">("BUY");
  const [orderQty, setOrderQty] = useState("5");
  const [orderExchange, setOrderExchange] = useState("NSE");
  const [limitPrice, setLimitPrice] = useState("");

  const accountsQ = useQuery({
    queryKey: ["paper-accounts"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: PaperAccountItem[]; total: number }>("/paper/accounts", { signal }),
  });

  const accounts = accountsQ.data?.items ?? [];
  const activeAccount = accounts.find((a) => a.account_id === selectedAcct) ?? accounts[0];
  const activeId = activeAccount?.account_id ?? "";

  const perfQ = useQuery({
    queryKey: ["paper-perf", activeId],
    queryFn: ({ signal }) => apiRequest<Record<string, unknown>>(`/paper/accounts/${activeId}/performance`, { signal }),
    enabled: Boolean(activeId),
    refetchInterval: REFRESH_MS,
  });

  const positionsQ = useQuery({
    queryKey: ["paper-positions", activeId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>(`/paper/accounts/${activeId}/positions`, { signal }),
    enabled: Boolean(activeId),
    refetchInterval: REFRESH_MS,
  });

  const ordersQ = useQuery({
    queryKey: ["paper-orders", activeId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>(`/paper/accounts/${activeId}/orders`, { signal }),
    enabled: Boolean(activeId),
    refetchInterval: REFRESH_MS,
  });
  const orders = ordersQ.data?.items ?? [];
  const waitingOrders = orders.filter((o) => WAITING.includes(String(o.status)));

  const tradesQ = useQuery({
    queryKey: ["paper-trades", activeId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>(`/paper/accounts/${activeId}/trades`, { signal }),
    enabled: Boolean(activeId),
    refetchInterval: REFRESH_MS,
  });

  const ledgerQ = useQuery({
    queryKey: ["paper-ledger", activeId],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>(`/paper/accounts/${activeId}/ledger`, { signal }),
    enabled: Boolean(activeId),
    refetchInterval: REFRESH_MS,
  });

  const reconstructQ = useQuery({
    queryKey: ["paper-reconstruct", activeId],
    queryFn: ({ signal }) => apiRequest<Record<string, unknown>>(`/paper/accounts/${activeId}/reconstruct`, { signal }),
    enabled: Boolean(activeId),
  });

  const createAcctMut = useMutation({
    mutationFn: () =>
      apiRequest("/paper/accounts", {
        method: "POST",
        body: { name: newName.trim() || "Research Desk", base_currency: "INR", initial_capital: Number(newCap) || 1000000 },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["paper-accounts"] });
      pushToast({ title: "Simulated Account Created", description: "Initialized virtual capital ledger in PostgreSQL." });
    },
    onError: (err) => pushToast({ title: "Failed", description: err instanceof ApiError ? err.message : "Error" }),
  });

  const refreshAccount = () => {
    void qc.invalidateQueries({ queryKey: ["paper-accounts"] });
    for (const key of ["perf", "orders", "positions", "trades", "ledger", "reconstruct"]) {
      void qc.invalidateQueries({ queryKey: [`paper-${key}`, activeId] });
    }
  };

  const cancelMut = useMutation({
    mutationFn: (orderId: string) => apiRequest(`/paper/orders/${orderId}/cancel`, { method: "POST" }),
    onSuccess: () => {
      refreshAccount();
      pushToast({ title: "Order Cancelled", description: "The rest of this order will not be filled." });
    },
    onError: (err) => {
      refreshAccount();
      pushToast({ title: "Order Not Cancelled", description: err instanceof ApiError ? err.message : "Failed" });
    },
  });

  const orderMut = useMutation({
    // The server sets the market price. A new key per click stops a resent request from filling twice.
    mutationFn: (idempotencyKey: string) =>
      apiRequest<Record<string, unknown>>("/paper/orders", {
        method: "POST",
        body: {
          account_id: activeId,
          idempotency_key: idempotencyKey,
          symbol: orderSymbol.trim().toUpperCase(),
          exchange: orderExchange,
          side: orderSide,
          order_type: limitPrice.trim() ? "LIMIT" : "MARKET",
          quantity: orderQty,
          limit_price: limitPrice.trim() || null,
        },
      }),
    onSuccess: (res) => {
      setLastOrderOutcome(res);
      refreshAccount();
      pushToast({ title: "Simulated Order Processed", description: `Lifecycle: ${String(res.status ?? "RECORDED")}` });
    },
    onError: (err) => pushToast({ title: "Order Not Placed", description: err instanceof ApiError ? err.message : "Failed" }),
  });

  const acctCols: ColumnDef<PaperAccountItem>[] = [
    { key: "name", header: "Account", render: (r) => <span className="font-semibold text-[#f5f2ef]">{r.name}</span> },
    { key: "ccy", header: "Currency", render: (r) => <span className="font-mono">{r.base_currency}</span> },
    { key: "cash", header: "Virtual Cash", align: "right", render: (r) => <span className="font-semibold">{Number(r.cash_balance).toLocaleString(undefined, { minimumFractionDigits: 2 })}</span> },
    { key: "pnl", header: "Realized P&L", align: "right", render: (r) => <span className={Number(r.realized_pnl) >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"}>{Number(r.realized_pnl).toFixed(2)}</span> },
  ];

  const equityVal = perfQ.data?.total_equity ?? activeAccount?.cash_balance;

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Simulated Paper Trading Workstation"
        subtitle="Virtual accounts, simulated order routing, risk-gate results, fills & PostgreSQL cash ledger reconstruction"
        action={<Badge tone="positive"><ShieldCheck className="w-3 h-3" /> PAPER ONLY · LIVE OFF</Badge>}
      />

      <div className="rounded-xl border border-[#2dd4bf]/30 bg-[#2dd4bf]/10 px-4 py-2.5 flex items-center gap-2.5 text-xs text-[#99f6e4]">
        <Lock className="w-4 h-4 text-[#2dd4bf] shrink-0" />
        <span>
          <strong>PAPER ONLY EXECUTION MODE:</strong> <code className="font-mono">ENABLE_LIVE_TRADING=false</code> is locked in backend configuration. Brokerage order execution is impossible.
        </span>
      </div>

      {accountsQ.isError && <ErrorState message="Failed to query /api/v1/paper/accounts." />}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Paper Accounts" value={accounts.length} numericValue={accounts.length} icon={<Briefcase className="w-4 h-4" />} loading={accountsQ.isLoading} />
        <MetricCard
          label="Virtual Cash / Equity"
          value={activeAccount ? `${activeAccount.base_currency} ${Number(equityVal ?? activeAccount.cash_balance).toLocaleString()}` : "—"}
          tone="accent"
        />
        <MetricCard label="Open Positions" value={positionsQ.data?.items.length ?? 0} tone="cyan" />
        <MetricCard label="Ledger Entries" value={ledgerQ.data?.items.length ?? 0} subtext={reconstructQ.data?.integrity_ok ? "Ledger Verified" : undefined} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 space-y-4">
          <DataTable
            columns={acctCols}
            rows={accounts}
            rowKey={(r) => r.account_id}
            loading={accountsQ.isLoading}
            onRowClick={(r) => setSelectedAcct(r.account_id)}
            selectedKey={activeId}
            emptyKind="zero"
            emptyTitle="0 Paper Accounts Created"
            emptyDescription="Initialize your first simulated paper trading account using the panel on the right."
          />

          <Tabs
            activeTab={tab}
            onChange={setTab}
            tabs={[
              { id: "positions", label: "Positions", count: positionsQ.data?.items.length ?? 0 },
              { id: "orders", label: "Waiting Orders", count: waitingOrders.length },
              { id: "trades", label: "Simulated Fills", count: tradesQ.data?.items.length ?? 0 },
              { id: "ledger", label: "Cash Ledger", count: ledgerQ.data?.items.length ?? 0 },
              { id: "reconstruct", label: "Integrity & Performance" },
            ]}
          />

          {!activeId ? (
            <EmptyState kind="no_records" title="Select or Create Account" description="Positions, fills, and cash ledger populate once an account exists." />
          ) : tab === "positions" ? (
            <DataTable
              columns={[
                { key: "sym", header: "Symbol", render: (r) => <span className="font-mono text-[#f19b65]">{String(r.symbol ?? "—")}</span> },
                { key: "qty", header: "Qty", align: "right", render: (r) => <span>{String(r.quantity ?? 0)}</span> },
                { key: "avg", header: "Avg Entry", align: "right", render: (r) => <span>{String(r.avg_entry_price ?? "—")}</span> },
                { key: "last", header: "Last Price", align: "right", render: (r) => <span>{String(r.last_reference_price ?? "—")}</span> },
                { key: "upnl", header: "Unrealized P&L", align: "right", render: (r) => <span className={Number(r.unrealized_pnl) >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"}>{Number(r.unrealized_pnl ?? 0).toFixed(2)}</span> },
              ]}
              rows={positionsQ.data?.items ?? []}
              rowKey={(r) => String(r.symbol ?? Math.random())}
              emptyKind="zero"
              emptyTitle="0 Open Positions"
              emptyDescription="No simulated positions held in this paper account."
            />
          ) : tab === "orders" ? (
            <DataTable
              columns={[
                { key: "sym", header: "Symbol", render: (r) => <span className="font-mono">{String(r.symbol ?? "—")}</span> },
                { key: "side", header: "Side", render: (r) => <Badge tone={r.side === "BUY" ? "positive" : "negative"}>{String(r.side ?? "—")}</Badge> },
                { key: "type", header: "Type", render: (r) => <span>{r.order_type === "STOP_LOSS" ? "Stop-loss" : "Limit"}</span> },
                { key: "px", header: "Waiting For", align: "right", render: (r) => <span>{String(r.limit_price ?? r.stop_price ?? "—")}</span> },
                { key: "qty", header: "Filled", align: "right", render: (r) => <span>{Number(r.filled_quantity ?? 0)} / {Number(r.quantity ?? 0)}</span> },
                {
                  key: "cancel",
                  header: "",
                  align: "right",
                  render: (r) => (
                    <Button size="sm" variant="secondary" disabled={cancelMut.isPending} onClick={() => cancelMut.mutate(String(r.order_id))}>
                      Cancel
                    </Button>
                  ),
                },
              ]}
              rows={waitingOrders}
              rowKey={(r) => String(r.order_id)}
              emptyKind="zero"
              emptyTitle="0 Waiting Orders"
              emptyDescription="Limit and stop-loss orders wait here until the market reaches their price."
            />
          ) : tab === "trades" ? (
            <DataTable
              columns={[
                { key: "sym", header: "Symbol", render: (r) => <span className="font-mono">{String(r.symbol ?? "—")}</span> },
                { key: "side", header: "Side", render: (r) => <Badge tone={r.side === "BUY" ? "positive" : "negative"}>{String(r.side ?? "—")}</Badge> },
                { key: "qty", header: "Qty", align: "right", render: (r) => <span>{String(r.quantity ?? 0)}</span> },
                { key: "px", header: "Fill Price", align: "right", render: (r) => <span>{String(r.fill_price ?? "—")}</span> },
              ]}
              rows={tradesQ.data?.items ?? []}
              rowKey={(r) => String(r.trade_id ?? Math.random())}
              emptyKind="zero"
              emptyTitle="0 Simulated Fills"
              emptyDescription="Submit a simulated order using the ticket to inspect fills."
            />
          ) : tab === "ledger" ? (
            <DataTable
              columns={[
                { key: "type", header: "Entry Type", render: (r) => <span className="font-mono">{String(r.entry_type ?? "—")}</span> },
                { key: "amt", header: "Amount", align: "right", render: (r) => <span>{(Number(r.cash_after) - Number(r.cash_before)).toFixed(2)}</span> },
                { key: "bal", header: "Balance After", align: "right", render: (r) => <span>{String(r.cash_after ?? "—")}</span> },
                { key: "ts", header: "Timestamp", align: "right", render: (r) => <span>{formatTimestamp(String(r.executed_at ?? ""))}</span> },
              ]}
              rows={ledgerQ.data?.items ?? []}
              rowKey={(r) => String(r.entry_id ?? Math.random())}
              emptyKind="zero"
              emptyTitle="0 Ledger Entries"
              emptyDescription="Account cash movements appear here."
            />
          ) : (
            <div className="terminal-panel p-4 grid grid-cols-2 gap-3 text-xs font-mono">
              <div>Performance Return: <span className="text-[#3ee08f]">{String(perfQ.data?.total_return_pct ?? "—")}%</span></div>
              <div>Total Trades: <span className="text-white">{String(perfQ.data?.trades_count ?? tradesQ.data?.items.length ?? 0)}</span></div>
              <div>Reconstructed Cash: <span className="text-[#2dd4bf]">{String(reconstructQ.data?.reconstructed_cash ?? "—")}</span></div>
              <div>Audit Consistent: <span className={reconstructQ.data?.integrity_ok ? "text-[#3ee08f]" : "text-[#f26b6b]"}>{reconstructQ.data ? (reconstructQ.data.integrity_ok ? "Yes" : "No") : "Not checked"}</span></div>
            </div>
          )}
        </div>

        <div className="lg:col-span-5 space-y-4">
          <div className="terminal-panel p-5 space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
              Create Simulated Paper Account
            </h3>
            <Input label="Account Name" value={newName} onChange={(e) => setNewName(e.target.value)} />
            <Input label="Initial Virtual Capital (INR)" type="number" min={1000} value={newCap} onChange={(e) => setNewCap(e.target.value)} />
            <Button onClick={() => createAcctMut.mutate()} disabled={createAcctMut.isPending} className="w-full">
              {createAcctMut.isPending ? "Initializing..." : "Initialize Paper Account"}
            </Button>
          </div>

          <div className="terminal-panel p-5 space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
              Simulated Order Ticket (PAPER ONLY)
            </h3>
            {!activeId ? (
              <p className="text-xs text-[#857e76]">Create or select an account to unlock order simulation.</p>
            ) : (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <Input label="Symbol" value={orderSymbol} onChange={(e) => setOrderSymbol(e.target.value)} />
                  <div>
                    <label className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c] mb-1.5">Side</label>
                    <select
                      value={orderSide}
                      onChange={(e) => setOrderSide(e.target.value as "BUY" | "SELL")}
                      className="w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
                    >
                      <option value="BUY">BUY (Simulated)</option>
                      <option value="SELL">SELL (Simulated)</option>
                    </select>
                  </div>
                  <Input label="Quantity" type="number" min={1} value={orderQty} onChange={(e) => setOrderQty(e.target.value)} />
                  <div>
                    <label htmlFor="paper-exchange" className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c] mb-1.5">Exchange</label>
                    <select
                      id="paper-exchange"
                      value={orderExchange}
                      onChange={(e) => setOrderExchange(e.target.value)}
                      className="w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
                    >
                      {PAPER_EXCHANGES.map((x) => <option key={x} value={x}>{x}</option>)}
                    </select>
                  </div>
                  <Input label="Limit Price (optional)" type="number" min={0} placeholder="Market order" value={limitPrice} onChange={(e) => setLimitPrice(e.target.value)} />
                </div>
                <p className="text-[11px] text-[#857e76]">
                  Orders fill at the latest market price saved by the server. Without a recent price, the order is not placed. A limit order waits until the market reaches its price.
                </p>
                <Button onClick={() => orderMut.mutate(crypto.randomUUID())} disabled={orderMut.isPending || !(Number(orderQty) > 0)} className="w-full">
                  {orderMut.isPending ? "Simulating..." : "Submit Simulated Paper Order"}
                </Button>
                {lastOrderOutcome && (
                  <div className="rounded-lg bg-[#0b0a09] border border-white/[0.07] p-3 text-[11px] font-mono text-[#d6cfc7] overflow-x-auto">
                    Order Status: <strong className="text-[#3ee08f]">{String(lastOrderOutcome.status ?? "RECORDED")}</strong> · Risk: {String(lastOrderOutcome.risk_decision ?? "—")} · Market price: {String(lastOrderOutcome.reference_price ?? "—")}
                    {lastOrderOutcome.rejection_reason ? <div>{String(lastOrderOutcome.rejection_reason)}</div> : null}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
