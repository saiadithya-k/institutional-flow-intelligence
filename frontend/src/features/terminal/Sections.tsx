import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, ExternalLink, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest } from "@/services/apiClient";
import { CandleChart, HeatMap, LineChart, Spark } from "./charts";
import { alertText, download, isNumeric, price, safeLink, show, toCsv, tone } from "./format";
import type { CardsSection, Cell, Column, Layout, PriceAlert, Row, Section, TableSection } from "./types";

const STATE: Record<string, [string, string]> = {
  open: ["Open", "#3ee08f"], lunch: ["Lunch break", "#fbbf24"], closed: ["Closed", "#9c948c"], weekend: ["Weekend", "#9c948c"], holiday: ["Holiday", "#9c948c"],
  ok: ["Working", "#3ee08f"], error: ["Not answering", "#f26b6b"], off: ["Off", "#fbbf24"], unused: ["Not used yet", "#9c948c"],
  risk: ["Possible risk", "#f26b6b"], results: ["Results", "#fbbf24"], money: ["Dividends and capital", "#3ee08f"], business: ["Business", "#60a5fa"], other: ["Other", "#9c948c"],
};
const field = "h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] placeholder:text-[#7d766f] focus:outline-none focus:border-[#e07b42]/70";

const TableCell: React.FC<{ row: Row; column: Column; onGo: (command: string) => void }> = ({ row, column, onGo }) => {
  const value: Cell = row[column.key];
  const text = show(value, column.kind, column.digits);
  if (column.kind === "go" && row.go && text !== "–") {
    return (
      <button type="button" onClick={() => onGo(String(row.go))} className="font-semibold text-[#f5f2ef] hover:text-[#f19b65] hover:underline">
        {text}
      </button>
    );
  }
  const link = column.kind === "link" ? safeLink(row.url) : undefined;
  if (link) {
    return (
      <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex items-start gap-1.5 whitespace-normal min-w-[220px] text-[#e6dfd7] hover:text-[#f19b65]">
        {text}
        <ExternalLink className="w-3 h-3 mt-0.5 shrink-0 text-[#7d766f]" aria-label="opens another site" />
      </a>
    );
  }
  if (column.kind === "state") {
    const [name, color] = STATE[String(value)] ?? [text, "#9c948c"];
    return (
      <span className="inline-flex items-center gap-1.5">
        <span className="w-1.5 h-1.5 rounded-full" style={{ background: color }} />
        {name}
      </span>
    );
  }
  if (column.kind === "spark") return Array.isArray(value) ? <Spark values={value} /> : null;
  if (column.kind === "corr" && typeof value === "number") {
    const strong = Math.min(1, Math.abs(value)) * 0.45;
    return <span className="px-2 py-1 rounded" style={{ background: value >= 0 ? `rgba(57,135,229,${strong})` : `rgba(224,123,66,${strong})` }}>{text}</span>;
  }
  if (column.kind === "wrap" || column.kind === "text") return <span className={text.length > 60 ? "whitespace-normal block min-w-[260px]" : undefined}>{text}</span>;
  return <span style={{ color: tone(value, column.kind) }}>{text}</span>;
};

const FIRST_ROWS = 15;

const TablePart: React.FC<{ section: TableSection; name: string; onGo: (command: string) => void }> = ({ section, name, onGo }) => {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(null);
  const [all, setAll] = useState(false);
  const rows = sort
    ? [...section.rows].sort((a, b) => {
        const [x, y] = [a[sort.key], b[sort.key]];
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
        return sort.dir === "asc" ? order : -order;
      })
    : section.rows;
  const columns: ColumnDef<Row>[] = section.columns.map((c) => ({
    key: c.key, header: c.label, align: isNumeric(c.kind) ? "right" : "left", sortable: c.kind !== "spark", render: (r) => <TableCell row={r} column={c} onGo={onGo} />,
  }));
  if (section.rows.length === 0) return <p className="py-3 text-xs text-[#9c948c]">{section.title ? `${section.title}: ` : ""}{section.empty}</p>;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs font-semibold text-[#d6cfc7]">{section.title}</p>
        <button type="button" onClick={() => download(`${name}-${section.title}`, toCsv(section.columns, rows))} className="inline-flex items-center gap-1 text-[11px] text-[#9c948c] hover:text-white" title="Save this table as a CSV file for Excel">
          <Download className="w-3 h-3" /> CSV
        </button>
      </div>
      <DataTable
        columns={columns}
        rows={all ? rows : rows.slice(0, FIRST_ROWS)}
        rowKey={(r, i) => `${String(r[section.columns[0].key])}-${i}`}
        sortKey={sort?.key}
        sortDir={sort?.dir}
        onSort={(key) => setSort((s) => ({ key, dir: s?.key === key && s.dir === "desc" ? "asc" : "desc" }))}
      />
      {rows.length > FIRST_ROWS && (
        <button type="button" onClick={() => setAll((a) => !a)} className="text-[11px] text-[#f19b65] hover:underline">
          {all ? "Show fewer" : `Show all ${rows.length} rows`}
        </button>
      )}
      {all && section.total > rows.length && <p className="text-[11px] text-[#9c948c]">The first {rows.length} of {section.total}.</p>}
    </div>
  );
};

const Cards: React.FC<{ section: CardsSection }> = ({ section }) =>
  section.items.length === 0 ? null : (
    <div className="space-y-2">
      {section.title && <p className="text-xs font-semibold text-[#d6cfc7]">{section.title}</p>}
      <div className="grid gap-2 grid-cols-[repeat(auto-fill,minmax(140px,1fr))]">
        {section.items.map((c) => (
          <div key={c.label} className="rounded-xl border border-white/[0.06] bg-[#0e0c0b]/80 px-3 py-2.5 min-w-0">
            <p className="text-[11px] text-[#9c948c]">{c.label}</p>
            <p className="mt-0.5 text-base font-semibold text-[#f5f2ef] tabular-nums break-words" style={{ color: tone(c.value, c.kind) }}>{show(c.value, c.kind)}</p>
            {c.note && <p className="text-[11px] text-[#8c857e]">{c.note}</p>}
          </div>
        ))}
      </div>
    </div>
  );

const WatchEditor: React.FC<{ symbols: string[] }> = ({ symbols }) => {
  const [text, setText] = useState("");
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (watch: string[]) => apiRequest<Layout>("/global-terminal/layout", { method: "PUT", body: { watch } }),
    onSuccess: () => {
      setText("");
      void qc.invalidateQueries({ queryKey: ["global-terminal", "panel", "MON"] });
    },
  });
  return (
    <div className="space-y-2">
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) save.mutate([...symbols, text.trim()]); }}>
        <input aria-label="Symbol to add" value={text} maxLength={24} onChange={(e) => setText(e.target.value)} placeholder="NIFTY, AAPL, GOLD, BTC, USDINR" className={`${field} w-64`} />
        <Button size="sm" type="submit" disabled={!text.trim() || save.isPending}>Add</Button>
      </form>
      <div className="flex flex-wrap gap-1.5">
        {symbols.map((s) => (
          <button key={s} type="button" disabled={save.isPending} onClick={() => save.mutate(symbols.filter((x) => x !== s))} aria-label={`Remove ${s}`} className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-white/[0.04] text-[11px] text-[#b5ada5] hover:text-white">
            {s} <X className="w-3 h-3" />
          </button>
        ))}
      </div>
      {save.isError && <p role="alert" className="text-xs text-[#f26b6b]">{(save.error as Error).message}</p>}
    </div>
  );
};

const Alerts: React.FC = () => {
  const { user } = useAuth();
  const qc = useQueryClient();
  const [form, setForm] = useState({ symbol: "", kind: "above", value: "" });
  const list = useQuery({ queryKey: ["global-terminal", "alerts"], queryFn: ({ signal }) => apiRequest<PriceAlert[]>("/global-terminal/alerts", { signal }), enabled: Boolean(user?.is_super_admin), refetchInterval: 30_000 });
  const again = () => void qc.invalidateQueries({ queryKey: ["global-terminal", "alerts"] });
  const add = useMutation({
    mutationFn: () => apiRequest("/global-terminal/alerts", { method: "POST", body: { ...form, value: Number(form.value) } }),
    onSuccess: () => { setForm((f) => ({ ...f, symbol: "", value: "" })); again(); },
  });
  const remove = useMutation({ mutationFn: (id: string) => apiRequest(`/global-terminal/alerts/${id}`, { method: "DELETE" }), onSettled: again });
  if (!user?.is_super_admin) return <p className="text-xs text-[#9c948c]">Price alerts are for the owner, because the price sources allow personal use only.</p>;
  const ready = form.symbol.trim() && Number(form.value) > 0;
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (ready) add.mutate(); }}>
        <input aria-label="Symbol" value={form.symbol} maxLength={24} onChange={(e) => setForm({ ...form, symbol: e.target.value })} placeholder="Symbol, such as NIFTY" className={`${field} w-44`} />
        <select aria-label="Condition" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} className={field}>
          <option value="above">Price rises to</option>
          <option value="below">Price falls to</option>
          <option value="up">Rises by % from now</option>
          <option value="down">Falls by % from now</option>
          <option value="funding">Funding per hour reaches %</option>
        </select>
        <input aria-label="Level" type="number" min="0" step="any" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} placeholder="Level" className={`${field} w-28`} />
        <Button size="sm" type="submit" disabled={!ready || add.isPending}>Add alert</Button>
      </form>
      {(add.isError || list.isError) && <p role="alert" className="text-xs text-[#f26b6b]">{((add.error ?? list.error) as Error).message}</p>}
      {list.data?.length === 0 && <p className="text-xs text-[#9c948c]">No price alerts yet.</p>}
      <ul className="space-y-1.5">
        {list.data?.map((a) => (
          <li key={a.id} className="flex items-center justify-between gap-3 rounded-lg border border-white/[0.06] bg-[#0e0c0b]/80 px-3 py-2 text-xs">
            <span>
              <b className="text-[#f5f2ef]">{a.symbol}</b> {alertText(a)}
              <span className="block text-[11px]" style={{ color: a.state === "FIRED" ? "#3ee08f" : "#9c948c" }}>
                {a.state === "FIRED" ? `Happened ${new Date(a.fired_at!).toLocaleString()} at ${price(a.fired_price!)}` : "Waiting"}
              </span>
            </span>
            <button type="button" onClick={() => remove.mutate(a.id)} aria-label={`Delete the alert on ${a.symbol}`} className="p-1.5 rounded text-[#8c857e] hover:text-[#f26b6b]">
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
};

export const SectionView: React.FC<{ section: Section; name: string; onGo: (command: string) => void }> = ({ section, name, onGo }) => {
  switch (section.type) {
    case "table":
      return <TablePart section={section} name={name} onGo={onGo} />;
    case "cards":
      return <Cards section={section} />;
    case "lines":
      return <LineChart chart={section} />;
    case "candles":
      return <CandleChart chart={section} />;
    case "heat":
      return <HeatMap chart={section} onGo={onGo} />;
    case "watch":
      return <WatchEditor symbols={section.symbols} />;
    case "alerts":
      return <Alerts />;
    case "text":
      return (
        <div className="space-y-1">
          <p className="text-xs font-semibold text-[#d6cfc7]">{section.title}</p>
          <p className="text-[13px] leading-relaxed text-[#d6cfc7] max-w-[75ch]">{section.text}</p>
          {safeLink(section.url) && <a href={section.url} target="_blank" rel="noopener noreferrer" className="text-[11px] text-[#f19b65] hover:underline">Read the article</a>}
        </div>
      );
  }
};
