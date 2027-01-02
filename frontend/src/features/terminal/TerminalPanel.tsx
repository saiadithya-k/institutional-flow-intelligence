import React, { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Maximize2, Minimize2, RefreshCw, X } from "lucide-react";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { apiRequest } from "@/services/apiClient";
import { SectionView } from "./Sections";
import type { PanelData } from "./types";

/** How often a panel asks again, in seconds. The server keeps answers, so outside sites are asked less often. */
const REFRESH: Record<string, number> = { WEI: 20, MON: 20, GP: 30, IMAP: 30, MOST: 30, CMDTY: 30, FXC: 60, EQS: 60, CRYPTO: 60, OMON: 60, ECDR: 60, HOURS: 60, SRC: 15 };

export const TerminalPanel: React.FC<{
  command: string;
  wide: boolean;
  onGo: (command: string) => void;
  onClose: () => void;
  onWide: () => void;
}> = ({ command, wide, onGo, onClose, onWide }) => {
  const [options, setOptions] = useState<Record<string, string>>({});
  const [typed, setTyped] = useState<Record<string, string>>({});
  const code = command.split(" ").pop()!;
  const panel = useQuery({
    queryKey: ["global-terminal", "panel", code, command, options],
    queryFn: ({ signal }) => {
      const query = new URLSearchParams({ command });
      Object.entries(options).forEach(([k, v]) => query.append("option", `${k}:${v}`));
      return apiRequest<PanelData>(`/global-terminal/panel?${query}`, { signal });
    },
    placeholderData: keepPreviousData,
    refetchInterval: (REFRESH[code] ?? 600) * 1000,
    retry: false,
  });
  const d = panel.data;
  const set = (key: string, value: string) => setOptions((o) => ({ ...o, [key]: value }));
  const icon = "p-1.5 rounded-lg text-[#8c857e] hover:text-white hover:bg-white/[0.06]";
  const empty = d && d.sections.every((s) => (s.type === "table" && !s.rows.length) || (s.type === "heat" && !s.items.length) || (s.type === "cards" && !s.items.length) || (s.type === "lines" && !s.series.length));

  return (
    <section aria-label={`${command} panel`} className={`terminal-panel min-w-0 flex flex-col ${wide ? "xl:col-span-2" : ""}`}>
      <header className="flex items-center justify-between gap-3 px-4 py-3 border-b border-white/[0.07]">
        <h2 className="min-w-0 text-sm font-semibold text-[#f5f2ef] truncate">
          <span className="mr-2 px-1.5 py-0.5 rounded bg-[#e07b42]/15 text-[11px] font-mono text-[#f19b65]">{command}</span>
          {d?.title ?? "Loading"}
        </h2>
        <div className="flex shrink-0">
          <button type="button" onClick={() => void panel.refetch()} aria-label={`Refresh ${command}`} className={icon}>
            <RefreshCw className={`w-3.5 h-3.5 ${panel.isFetching ? "animate-spin" : ""}`} />
          </button>
          <button type="button" onClick={onWide} aria-label={wide ? `Make ${command} narrow` : `Make ${command} wide`} className={`${icon} hidden xl:block`}>
            {wide ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
          <button type="button" onClick={onClose} aria-label={`Close ${command}`} className={icon}>
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </header>
      <div className="p-4 space-y-4 min-w-0">
        {panel.isLoading && <LoadingSkeleton lines={5} />}
        {panel.isError && <p role="alert" className="text-xs text-[#f26b6b]">{(panel.error as Error).message}</p>}
        {d && (d.choices.length > 0 || d.inputs.length > 0) && (
          <div className="flex flex-wrap items-end gap-3">
            {d.choices.map((c) =>
              c.values.length <= 6 ? (
                <div key={c.key} role="group" aria-label={c.label || "View"}>
                  {c.label && <p className="mb-1 text-[11px] text-[#9c948c]">{c.label}</p>}
                  <Tabs tabs={c.values.map((v) => ({ id: v.value, label: v.label }))} activeTab={c.selected} onChange={(v) => set(c.key, v)} />
                </div>
              ) : (
                <label key={c.key} className="text-[11px] text-[#9c948c]">
                  {c.label || "View"}
                  <select value={c.selected} onChange={(e) => set(c.key, e.target.value)} className="block mt-1 h-9 max-w-[220px] px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]">
                    {c.values.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
                  </select>
                </label>
              )
            )}
            {d.inputs.length > 0 && (
              <form
                className="flex flex-wrap items-end gap-2 grow"
                onSubmit={(e) => {
                  e.preventDefault();
                  setOptions((o) => ({ ...o, ...Object.fromEntries(d.inputs.map((i) => [i.key, typed[i.key] ?? i.value])) }));
                }}
              >
                {d.inputs.map((i) => (
                  <label key={i.key} className={`text-[11px] text-[#9c948c] grow ${d.inputs.length > 2 ? "basis-36 max-w-[220px]" : "basis-56 max-w-md"}`}>
                    {i.label}
                    <input value={typed[i.key] ?? i.value} maxLength={500} spellCheck={false} onChange={(e) => setTyped((t) => ({ ...t, [i.key]: e.target.value }))} className="block w-full mt-1 h-9 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] focus:outline-none focus:border-[#e07b42]/70" />
                  </label>
                ))}
                <button type="submit" className="h-9 px-3 rounded-lg bg-[#1b1815] border border-white/[0.08] text-xs text-[#e7e2dc] hover:bg-[#25201c]">Apply</button>
              </form>
            )}
          </div>
        )}
        {d && d.problems.length > 0 && (
          <div role="status" className="rounded-lg border border-[#fbbf24]/20 bg-[#fbbf24]/[0.06] px-3 py-2 text-xs text-[#fde68a] space-y-1">
            {(empty ? d.problems : d.problems.slice(0, 1)).slice(0, 4).map((p) => <p key={p} className="break-words">{p}</p>)}
            {d.problems.length > (empty ? 4 : 1) && (
              <button type="button" onClick={() => onGo("SRC")} className="underline">See all data sources</button>
            )}
          </div>
        )}
        {d?.sections.map((s, i) => <SectionView key={`${s.type}-${i}`} section={s} name={command} onGo={onGo} />)}
        {d && (d.notes.length > 0 || d.sources.length > 0) && (
          <footer className="pt-2 border-t border-white/[0.05] text-[11px] leading-relaxed text-[#8c857e] space-y-1">
            {d.notes.map((n) => <p key={n}>{n}</p>)}
            {d.sources.length > 0 && <p>Sources: {d.sources.join(", ")}.</p>}
          </footer>
        )}
      </div>
    </section>
  );
};
