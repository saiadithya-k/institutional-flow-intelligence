import React, { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { apiRequest } from "@/services/apiClient";
import { TerminalPanel } from "./TerminalPanel";
import type { Layout } from "./types";

interface Command {
  code: string;
  title: string;
  group: string;
  needs_symbol: boolean;
}

const MAX_PANELS = 12;
const WIDE = new Set(["RADAR", "RISK", "RANK", "PORT", "GP", "IMAP", "OMON", "COMP", "ECST", "EQS", "SRC"]);
const SCREENS: Array<[string, string[]]> = [
  ["India", ["RADAR", "N", "CACT", "USDINR GP", "HOURS"]],
  ["World", ["WEI", "FXC", "CMDTY", "YCRV", "ECO", "N"]],
  ["Movers", ["IMAP", "MOST", "EQS"]],
  ["Economy", ["ECST", "BTMM", "YCRV", "ECO"]],
  ["Research", ["BTC TREND", "BTC RISK", "PORT", "OSB", "SIZE"]],
  ["Crypto", ["BTC GP", "CRYPTO", "OMON"]],
];

/** The same order of words always means the same panel: "gp nifty" and "NIFTY GP". */
function tidy(text: string, codes: Set<string>): string {
  const words = text.trim().toUpperCase().split(/\s+/).filter(Boolean).slice(0, 2);
  if (words.length === 2 && codes.has(words[0]) && !codes.has(words[1])) words.reverse();
  return words.join(" ");
}

const TerminalPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const box = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState<string[] | null>(null);
  const [wide, setWide] = useState<Record<string, boolean>>({});
  const commands = useQuery({ queryKey: ["global-terminal", "commands"], queryFn: ({ signal }) => apiRequest<Command[]>("/global-terminal/commands", { signal }), staleTime: Infinity });
  const layout = useQuery({ queryKey: ["global-terminal", "layout"], queryFn: ({ signal }) => apiRequest<Layout>("/global-terminal/layout", { signal }), staleTime: Infinity, gcTime: 0 });
  const { mutate: store } = useMutation({ mutationFn: (list: string[]) => apiRequest("/global-terminal/layout", { method: "PUT", body: { commands: list } }) });
  const codes = React.useMemo(() => new Set(commands.data?.map((c) => c.code)), [commands.data]);

  const change = useCallback((list: string[]) => { setOpen(list); store(list); }, [store]);
  const go = useCallback(
    (command: string) => {
      const name = tidy(command, codes);
      if (name) change([name, ...(open ?? []).filter((c) => c !== name)].slice(0, MAX_PANELS));
      document.querySelector("main")?.scrollTo?.({ top: 0, behavior: "smooth" });
    },
    [change, codes, open]
  );

  useEffect(() => {
    if (open === null && layout.data) setOpen(layout.data.commands);
  }, [layout.data, open]);

  // A command in the address, such as /terminal?cmd=NIFTY+GP, opens once and then leaves the address.
  const asked = params.get("cmd");
  const done = useRef<string | null>(null);
  useEffect(() => {
    if (!asked) done.current = null;
    if (!asked || asked === done.current || open === null || !commands.data) return;
    done.current = asked;
    go(asked.slice(0, 80));
    setParams({}, { replace: true });
  }, [asked, open, commands.data, go, setParams]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target as HTMLElement | null)?.closest?.("input, textarea, select")) {
        e.preventDefault();
        box.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const word = text.trim().toUpperCase().split(/\s+/).pop() ?? "";
  const hints = word ? (commands.data ?? []).filter((c) => c.code.startsWith(word) || (word.length > 2 && c.title.toUpperCase().includes(word))).slice(0, 7) : [];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-[#f5f2ef]">Global Terminal</h1>
        <p className="mt-1 text-[13px] text-[#9c948c]">Company news, world markets, research, currencies, economies and crypto. Type a command, or pick a screen.</p>
      </div>
      <div className="terminal-panel p-4 space-y-3">
        <form
          className="relative flex items-center gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!text.trim()) return;
            go(text);
            setText("");
          }}
        >
          <ChevronRight className="w-4 h-4 shrink-0 text-[#e07b42]" />
          <input
            ref={box}
            aria-label="Terminal command"
            value={text}
            maxLength={80}
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => setText(e.target.value)}
            placeholder="TCS CN, RADAR, BTC RISK, FXC…"
            className="flex-1 min-w-0 h-9 bg-transparent font-mono text-sm uppercase placeholder:normal-case text-[#f5f2ef] placeholder:text-[#7d766f] focus:outline-none"
          />
          <Button size="sm" type="submit" disabled={!text.trim()}>Open</Button>
        </form>
        {hints.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Matching commands">
            {hints.map((c) => (
              <li key={c.code}>
                <button
                  type="button"
                  onClick={() => {
                    const symbol = text.trim().toUpperCase().split(/\s+/).slice(0, -1)[0];
                    go(c.needs_symbol && symbol ? `${symbol} ${c.code}` : c.code);
                    setText("");
                  }}
                  className="px-2 py-1 rounded-md bg-white/[0.05] text-[11px] text-[#d6cfc7] hover:bg-white/[0.1]"
                >
                  <b className="font-mono text-[#f19b65]">{c.code}</b> {c.title}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-white/[0.06]">
          <span className="text-[11px] text-[#8c857e]">Screens</span>
          {SCREENS.map(([name, list]) => (
            <Button key={name} size="sm" variant="secondary" onClick={() => change(list)}>{name}</Button>
          ))}
          <span className="grow" />
          {["MON", "ALRT", "SRC", "HELP"].map((c) => (
            <Button key={c} size="sm" variant="ghost" onClick={() => go(c)}>{{ MON: "Watchlist", ALRT: "Price alerts", SRC: "Data sources", HELP: "All commands" }[c]}</Button>
          ))}
        </div>
      </div>
      {(layout.isError || commands.isError) && <p role="alert" className="text-sm text-[#f26b6b]">{((layout.error ?? commands.error) as Error).message}</p>}
      {open === null && !layout.isError && <LoadingSkeleton lines={6} />}
      {open?.length === 0 && <p className="py-10 text-center text-sm text-[#9c948c]">No panels are open. Pick a screen above.</p>}
      <div className="grid grid-cols-1 xl:grid-cols-2 xl:grid-flow-dense gap-5 items-start">
        {open?.map((c) => {
          const isWide = wide[c] ?? WIDE.has(c.split(" ").pop()!);
          return <TerminalPanel key={c} command={c} wide={isWide} onGo={go} onClose={() => change(open.filter((x) => x !== c))} onWide={() => setWide((w) => ({ ...w, [c]: !isWide }))} />;
        })}
      </div>
    </div>
  );
};

export default TerminalPage;
