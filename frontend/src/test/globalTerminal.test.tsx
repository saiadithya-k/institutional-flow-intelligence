import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutes } from "@/App";
import { csvCell, price, safeLink, show, toCsv } from "@/features/terminal/format";
import { setAuthTokens } from "@/services/apiClient";

const COMMANDS = [["GP", "Price chart", true], ["ECO", "Economic calendar and holidays", false], ["N", "Top news", false], ["ALRT", "Price alerts", false], ["SRC", "Data sources", false]].map(([code, title, needs_symbol]) => ({ code, title, group: "x", needs_symbol }));
const bars = Array.from({ length: 80 }, (_, i) => [1_790_000_000 + i * 86400, 100 + i, 103 + i, 98 + i, 101 + i, 1000]);
const col = (key: string, label: string, kind = "text") => ({ key, label, kind, digits: 2 });
const base = { symbol: null, sections: [], choices: [], inputs: [], notes: [], problems: [], sources: [], as_of: "2027-01-01T00:00:00Z" };
const PANELS: Record<string, unknown> = {
  "NIFTY GP": {
    ...base, code: "GP", title: "Price chart", choices: [{ key: "iv", label: "Bars", selected: "1d", values: [{ value: "1d", label: "1 day" }, { value: "1h", label: "1 hour" }] }],
    sections: [{ type: "candles", title: "Nifty 50 (NIFTY)", bars, unit: "₹", line_only: false, over: [{ label: "SMA 20", values: bars.map((b, i) => (i < 19 ? null : b[4] - 9)) }], under: [{ label: "RSI 14", values: bars.map(() => 60) }], under_kind: "rsi" }],
  },
  N: {
    ...base, code: "N", title: "Top news",
    sections: [{ type: "table", title: "", columns: [col("title", "Headline", "link")], rows: [{ title: "Good <b>story</b>", url: "https://example.com/a" }, { title: "Bad story", url: "javascript:alert(1)" }], empty: "", total: 2 }],
  },
  ECO: { ...base, code: "ECO", title: "Economic calendar and holidays", problems: ["ECB did not answer in time."] },
  ALRT: { ...base, code: "ALRT", title: "Price alerts", sections: [{ type: "alerts" }] },
};

function open(path: string, { owner = true, alerts = [] as unknown[] } = {}) {
  setAuthTokens({ access_token: "a", refresh_token: "r", token_type: "bearer", expires_in: 900 } as never);
  const calls: Array<{ method: string; url: string; body?: string }> = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = new URL(String(input), "http://x");
    calls.push({ method: init?.method ?? "GET", url: url.pathname + url.search, body: init?.body as string });
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (url.pathname.endsWith("/auth/me")) return reply({ user_id: "u", email: "o@x", username: "owner", status: "ACTIVE", is_super_admin: owner, roles: [], permissions: ["market.read"] });
    if (url.pathname.endsWith("/commands")) return reply(COMMANDS);
    if (url.pathname.endsWith("/layout")) return reply({ commands: ["NIFTY GP", "N"], watch: [] });
    if (url.pathname.endsWith("/panel")) return PANELS[url.searchParams.get("command")!] ? reply(PANELS[url.searchParams.get("command")!]) : reply({ error: { code: "X", message: "That is not a valid symbol." } }, 400);
    if (url.pathname.endsWith("/global-terminal/alerts") && init?.method !== "POST") return reply(alerts);
    return reply({ items: [], total: 0 });
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <AuthProvider>
          <TopBarTelemetryProvider>
            <MemoryRouter initialEntries={[path]}>
              <AppRoutes />
            </MemoryRouter>
          </TopBarTelemetryProvider>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
  return calls;
}

describe("Global Terminal", () => {
  it("opens the saved panels with a chart and its real last price", async () => {
    open("/terminal");
    expect(await screen.findByRole("img", { name: "Nifty 50 (NIFTY), last price ₹180.00" })).toBeInTheDocument();
    expect(screen.getByText("RSI 70")).toBeInTheDocument();
  });

  it("makes only normal web links clickable and shows outside text as text", async () => {
    open("/terminal");
    const news = await screen.findByRole("region", { name: "N panel" });
    expect(await within(news).findByRole("link", { name: /Good <b>story<\/b>/ })).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(news).getByText("Bad story").closest("a")).toBeNull();
  });

  it("runs a typed command in either word order, saves it, and asks only our server", async () => {
    const calls = open("/terminal");
    await screen.findByRole("region", { name: "N panel" });
    fireEvent.change(screen.getByLabelText("Terminal command"), { target: { value: "eco" } });
    fireEvent.submit(screen.getByLabelText("Terminal command"));
    expect(await screen.findByText("ECB did not answer in time.")).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.body === JSON.stringify({ commands: ["ECO", "NIFTY GP", "N"] }))).toBe(true));
    fireEvent.change(screen.getByLabelText("Terminal command"), { target: { value: "gp nifty" } });
    fireEvent.submit(screen.getByLabelText("Terminal command"));
    await waitFor(() => expect(screen.getAllByRole("region", { name: /panel$/ })[0]).toHaveAccessibleName("NIFTY GP panel"));
    expect(screen.getAllByRole("region", { name: /panel$/ })).toHaveLength(3);
    expect(calls.every((c) => c.url.startsWith("/api/v1/"))).toBe(true);
  });

  it("sends a changed view to the server and closes a panel", async () => {
    const calls = open("/terminal");
    fireEvent.click(await screen.findByRole("button", { name: "1 hour" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("option=iv%3A1h"))).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Close N" }));
    expect(screen.queryByRole("region", { name: "N panel" })).toBeNull();
  });

  it("opens a command from the address and shows a refused one plainly", async () => {
    open("/terminal?cmd=NOPE%20GP");
    expect(await screen.findByText("That is not a valid symbol.")).toBeInTheDocument();
  });

  it("adds a price alert, and shows a fired one in the bell", async () => {
    const fired = { id: "1", symbol: "GOLD", kind: "above", value: 4400, base: 4300, state: "FIRED", created_at: "2027-01-01T00:00:00Z", fired_at: "2027-01-01T01:00:00Z", fired_price: 4401, seen_at: null };
    const calls = open("/terminal?cmd=ALRT", { alerts: [fired] });
    fireEvent.change(await screen.findByLabelText("Symbol"), { target: { value: "NIFTY" } });
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "27000" } });
    fireEvent.click(screen.getByRole("button", { name: "Add alert" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/alerts"))?.body).toBe('{"symbol":"NIFTY","kind":"above","value":27000}'));
    expect(screen.getAllByText(/reaches 4,400.00 or more/)[0]).toBeInTheDocument();
    expect(screen.getByText(/Happened/)).toBeInTheDocument();
  });

  it("does not ask for price alerts when the user is not the owner", async () => {
    const calls = open("/terminal?cmd=ALRT", { owner: false });
    expect(await screen.findByText(/Price alerts are for the owner/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/global-terminal/alerts"))).toBe(false);
  });
});

describe("numbers and CSV", () => {
  it("writes numbers clearly", () => {
    expect([price(26150), price(1.1712), price(0.0000215)]).toEqual(["26,150.00", "1.1712", "0.00002150"]);
    expect(show(-1.5, "pct")).toBe("−1.50%");
    expect(show(3.85e13, "money")).toBe("$38.50T");
    expect([show(null, "pct"), show(NaN, "price")]).toEqual(["–", "–"]);
  });

  it("stops outside text from running as a spreadsheet formula", () => {
    for (const bad of ["=HYPERLINK(1)", "+1", "-1+1", "@x", "\t=1"]) expect(csvCell(bad).replace(/^"/, "")).toMatch(/^'/);
    expect(csvCell(-5)).toBe("-5");
    expect(csvCell('a "b", c')).toBe('"a ""b"", c"');
    expect(toCsv([col("t", "Title", "link")], [{ t: "=1", url: "https://a.b" }])).toBe("Title,Link\r\n'=1,https://a.b");
    expect(safeLink("javascript:alert(1)")).toBeUndefined();
  });
});
