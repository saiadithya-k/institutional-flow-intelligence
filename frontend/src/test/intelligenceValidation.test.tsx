import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutes } from "@/App";
import { setAuthTokens } from "@/services/apiClient";

type Reply = { status?: number; body: unknown };

const USER = {
  user_id: "u1", email: "analyst@ifi.local", username: "analyst", status: "ACTIVE", is_super_admin: false,
  roles: ["ANALYST"], permissions: ["market.read", "flow.read", "fundamentals.read", "backtesting.read"],
};

function open(
  path: string,
  replies: Array<[string, Reply | ((method: string) => Reply)]>,
  Wrapper: React.ElementType = React.Fragment
) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    for (const [part, reply] of replies) {
      if (url.includes(part)) {
        const r = typeof reply === "function" ? reply(method) : reply;
        return new Response(JSON.stringify(r.body), { status: r.status ?? 200 });
      }
    }
    if (url.endsWith("/auth/me")) return new Response(JSON.stringify(USER), { status: 200 });
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
  });
  render(
    <Wrapper>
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
    </Wrapper>
  );
  return calls;
}

const REPORT = {
  report_id: "r1", symbol: "AAPL", exchange: "NASDAQ", name: "Apple Inc.", sector: "Information Technology",
  verdict: "MIXED", score: 12, confidence: 48, coverage: 61, summary: "The evidence is mixed.",
  specialists: [
    {
      role: "financial_statement", title: "Financial statements", stance: "FAVOURABLE", score: 60, confidence: 90,
      points: [{ text: "Revenue changed +12.0% from a year earlier.", effect: 0.8, max_effect: 1, kind: "MEASURED", source: "SEC filings", as_of: "2026-09-30", url: null }],
      missing: [], red_flags: [],
    },
    { role: "valuation_capital", title: "Valuation", stance: "NO_OPINION", score: null, confidence: 0, points: [], missing: ["There is no usable market price from the last 10 days."], red_flags: [] },
  ],
  conflicts: [{ favourable: "a", unfavourable: "b", explanation: "Strong profit. But weak cash flow." }],
  dissent: null, red_flags: ["A financial report was filed late."], missing: [], key_metrics: { REVENUE_GROWTH: 12 },
  thesis_change: null, narrative: null, rules_version: "1.0.0", created_at: "2026-12-30T00:00:00Z", checked_at: "2026-12-31T00:00:00Z",
  notice: "This report applies fixed rules to stored evidence. It is not financial advice or a price forecast.",
};
const STOCKS = {
  body: { items: [{ instrument_key: "NASDAQ:AAPL", symbol: "AAPL", exchange: "NASDAQ", market: "UNITED_STATES", report: null }], total: 1 },
};

describe("Stock Intelligence", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows the verdict, evidence, silence, conflicts and red flags", async () => {
    open("/intelligence", [
      ["/intelligence/stocks/NASDAQ/AAPL/history", { body: { items: [{ report_id: "r1", verdict: "MIXED", score: 12, changes: ["Valuation went from neutral to unfavourable."], created_at: "2026-12-30T00:00:00Z" }] } }],
      ["/intelligence/stocks/NASDAQ/AAPL", { body: { report: REPORT } }],
      ["/intelligence/stocks", STOCKS],
    ]);
    const verdict = await screen.findByRole("region", { name: "Jury verdict" });
    expect(within(verdict).getByText("Mixed")).toBeInTheDocument();
    expect(within(verdict).getByText("A financial report was filed late.")).toBeInTheDocument();
    expect(screen.getByText("No opinion")).toBeInTheDocument();
    expect(screen.getByText("Strong profit. But weak cash flow.")).toBeInTheDocument();
    expect(await screen.findByText("Valuation went from neutral to unfavourable.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Financial statements/ }));
    expect(screen.getByText(/Revenue changed \+12\.0% from a year earlier/)).toBeInTheDocument();
    expect(screen.getByText(/not financial advice/)).toBeInTheDocument();
  });

  it("offers to judge a stock that has no report, and shows why it failed", async () => {
    const calls = open("/intelligence", [
      ["/evaluate", { status: 404, body: { error: { code: "INSTRUMENT_NOT_FOUND", message: "AAPL is not in the instrument list." } } }],
      ["/intelligence/stocks/NASDAQ/AAPL", { body: { report: null } }],
      ["/intelligence/stocks", STOCKS],
    ]);
    fireEvent.click(await screen.findByRole("button", { name: "Judge now" }));
    expect(await screen.findByText("AAPL is not in the instrument list.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST") && c.includes("/stocks/NASDAQ/AAPL/evaluate"))).toBe(true);
  });
});

const BRIEF = { return_pct: -4.2, sharpe: -0.4, max_drawdown_pct: 11, trades: 40, win_rate: 0.4, costs: 300 };
const DATA = { provider: "BINANCE", bars: 720, from: "2026-12-01T00:00:00Z", to: "2026-12-31T00:00:00Z", missing_bars_pct: 0, is_synthetic: true, buying_share: "estimated" };
const RUN_BASE = { exchange: "BINANCE", symbol: "BTCUSDT", timeframe: "1h", created_at: "2026-12-31T00:00:00Z", data: DATA };
const COVERAGE: [string, Reply] = ["/research/coverage", { body: { items: [{ exchange: "BINANCE", symbol: "BTCUSDT", timeframe: "1h", bars: 720 }] } }];

describe("Validation Lab", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("explains why a strategy failed and labels synthetic data", async () => {
    open("/validation", [
      COVERAGE,
      ["/research/runs?kind=STRATEGIES", {
        body: {
          items: [{
            ...RUN_BASE, run_id: "s1", kind: "STRATEGIES",
            result: {
              split_at: "2026-12-20T00:00:00Z", costs: { fee_bps: 10, slippage_bps: 5, volume_limit_pct: 5 },
              strategies: [
                { key: "buy_and_hold", name: "Buy and hold", description: "", status: "TESTED", verdict: "BENCHMARK", reasons: ["b"], full: BRIEF, unseen: BRIEF, better_than_random: null, regimes: [], equity: [] },
                { key: "trend", name: "Trend following", description: "", status: "TESTED", verdict: "FAILED", reasons: ["Costs used up the gain."], full: BRIEF, unseen: BRIEF, better_than_random: 0.6, regimes: [], equity: [] },
              ],
              detector: { status: "NOT_TESTED", reason: "No strong IFI flow signals are stored for this history." },
            },
          }],
        },
      }],
    ]);
    expect(await screen.findByText("Costs used up the gain.")).toBeInTheDocument();
    expect(screen.getByText(/synthetic test data, not market history/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "IFI detector" }));
    expect(await screen.findByText("No strong IFI flow signals are stored for this history.")).toBeInTheDocument();
  });

  it("gives no forecast when the model did not prove itself", async () => {
    open("/validation", [
      COVERAGE,
      ["/research/runs?kind=PREDICTION", {
        body: {
          items: [{
            ...RUN_BASE, run_id: "p1", kind: "PREDICTION",
            result: { useful: false, verdict: "No useful prediction was found.", reasons: ["It was right 51.0% of the time."], method: "m", accuracy: 0.51, accuracy_low: 0.47, accuracy_high: 0.55, simple_accuracy: 0.52, trading_return_pct: -3, buy_and_hold_return_pct: 1, forecast: null },
          }],
        },
      }],
    ]);
    fireEvent.click(await screen.findByRole("button", { name: /Prediction/ }));
    expect(await screen.findByText("No useful prediction was found.")).toBeInTheDocument();
    expect(screen.getByText(/No forecast is shown/)).toBeInTheDocument();
    expect(screen.getByText(/never places an order/)).toBeInTheDocument();
  });

  it("says what is needed when there is no history", async () => {
    open("/validation", []);
    expect(await screen.findByText("There is no stored price history yet")).toBeInTheDocument();
  });
});

const EVIDENCE = {
  patterns: [{ pattern: "ABNORMAL_VOLUME", label: "Abnormal volume", direction: "SELL", confidence: 80, timeframe: "5m" }],
  why: ["Flow strength for selling is 78 out of 100."], measured: ["Individual trades with price, size and time"],
  inferred: ["Whether large investors are involved"], missing: ["The newest data is 20 minutes old."], freshness: "DELAYED",
  age_seconds: 1200, as_of: "2026-12-31T00:00:00Z", source_reliability: "MEDIUM", source_reliability_reason: "", trade_level_source: true,
  has_baseline: true, supporting_detectors: 1, opposing_detectors: 0, agreeing_timeframes: ["5m"], opposing_timeframes: [],
  notice: "It does not identify who traded.",
};

describe("Institutional Activity monitor", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("separates measured from inferred, shows the alert state, and counts it on the bell", async () => {
    open("/surveillance", [
      ["/surveillance/universe", {
        body: {
          items: [{
            instrument_key: "NASDAQ:NVDA", symbol: "NVDA", exchange: "NASDAQ", market: "UNITED_STATES", provider_code: "ALPACA", direction: "SELL",
            buying_score: 9, selling_score: 78, activity_intensity: 70, evidence_confidence: 66, persistence_windows: 3, watchlist_priority: true,
            active_alert_count: 1, coverage_status: "AVAILABLE", provenance_kind: "DELAYED", detector_contributions: [], timeframe_confirmations: [],
            data_provenance: {}, evidence: EVIDENCE, last_evaluated_at: "2026-12-31T00:20:00Z",
          }],
          total: 1,
        },
      }],
      ["/surveillance/incidents", {
        body: {
          items: [{
            incident_key: "k", instrument_key: "NASDAQ:NVDA", symbol: "NVDA", exchange: "NASDAQ", market: "UNITED_STATES", direction: "SELL",
            lifecycle_state: "CONFIRMED", severity: "HIGH", headline_category: "UNUSUAL_SELLING_ACTIVITY", categories: ["UNUSUAL_SELLING_ACTIVITY"],
            alert_ids: ["a1"], unread_count: 1, activity_score: 78, evidence_confidence: 66, provenance_kind: "DELAYED", evidence: EVIDENCE,
            first_detected_at: "2026-12-31T00:10:00Z", last_updated_at: "2026-12-31T00:20:00Z",
          }],
          total: 1,
        },
      }],
    ]);
    const panel = await screen.findByRole("region", { name: "Evidence for NVDA" });
    expect(within(panel).getByText("Measured")).toBeInTheDocument();
    expect(within(panel).getByText("Inferred, not proven")).toBeInTheDocument();
    expect(within(panel).getByText("The newest data is 20 minutes old.")).toBeInTheDocument();
    expect(within(panel).getByText("It does not identify who traded.")).toBeInTheDocument();
    const bell = screen.getByRole("button", { name: "Notifications" });
    expect(await within(bell).findByText("1")).toBeInTheDocument();
    expect(within(panel).getByRole("list", { name: "Alert state: Confirmed" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    const row = (await screen.findByText("Activity alerts")).parentElement as HTMLElement;
    expect(within(row).getByRole("button")).toHaveTextContent(/NVDA\s*Selling\s*Confirmed/);
  });
});

describe("Overview", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("starts with watchlist activity and Jury verdicts, and leaves out stocks without evidence", async () => {
    open("/", [
      ["/surveillance/universe", {
        body: {
          items: [
            { instrument_key: "NASDAQ:NVDA", symbol: "NVDA", direction: "SELL", buying_score: 9, selling_score: 78 },
            { instrument_key: "NSE:TCS", symbol: "TCS", direction: "UNKNOWN", buying_score: 0, selling_score: 0 },
          ],
        },
      }],
      ["/surveillance/incidents", { body: { items: [{ instrument_key: "NASDAQ:NVDA", symbol: "NVDA", direction: "SELL", lifecycle_state: "CONFIRMED", unread_count: 0, incident_key: "k" }] } }],
      ["/intelligence/stocks", {
        body: {
          items: [
            { instrument_key: "NASDAQ:AAPL", symbol: "AAPL", report: { verdict: "FAVOURABLE", score: 40, red_flags: ["Late filing."] } },
            { instrument_key: "NSE:TCS", symbol: "TCS", report: { verdict: "NOT_ENOUGH_EVIDENCE", score: null, red_flags: [] } },
          ],
        },
      }],
    ]);
    const activity = await screen.findByRole("region", { name: "Activity in your watchlist" });
    expect(await screen.findByText("Selling, confirmed")).toBeInTheDocument();
    expect(within(activity).queryByText("TCS")).not.toBeInTheDocument();
    const verdicts = screen.getByRole("region", { name: "Jury verdicts" });
    expect(await within(verdicts).findByText("Favourable")).toBeInTheDocument();
    expect(within(verdicts).getByText("1 red flag")).toBeInTheDocument();
    expect(within(verdicts).queryByText("TCS")).not.toBeInTheDocument();
  });
});

describe("Login", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("asks for a login instead of showing empty offline pages", async () => {
    open("/backtesting", [["/", { status: 401, body: { error: { code: "UNAUTHENTICATED", message: "Log in first." } } }]]);
    expect(await screen.findByRole("button", { name: "Sign In to Terminal" })).toBeInTheDocument();
  });

  it("uses the saved login only once when React mounts twice", async () => {
    sessionStorage.setItem("ifi_refresh_token", "saved");
    const pair = { access_token: "a", refresh_token: "next", token_type: "bearer", expires_in_seconds: 900 };
    const calls = open("/", [["/auth/refresh", { body: pair }]], React.StrictMode);
    expect(await screen.findByText("analyst")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/auth/refresh"))).toHaveLength(1);
    setAuthTokens(null);
  });

  it("does not ask for a login when the server only has a problem", async () => {
    open("/backtesting", [["/", { status: 503, body: { error: { code: "DOWN", message: "Starting." } } }]]);
    expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign In to Terminal" })).not.toBeInTheDocument();
  });
});

describe("Institutional Flow with live data", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("names each stock and counts only the timeframes that really agree", async () => {
    const row = (timeframe: string, buying: number, selling: number) => ({
      provider_instrument_key: "BTCUSDT", exchange: "BINANCE", market: "CRYPTO", timeframe,
      buying_strength: buying, selling_strength: selling, evidence_confidence: 60, score_status: "READY",
      window_end: "2027-01-01T05:40:00Z",
    });
    open("/institutional-flow", [
      ["/market-flow/strength?timeframe=", { body: { items: [row("5m", 12, 38)], total: 1 } }],
      ["/market-flow/strength?page=", { body: { items: [row("1m", 5, 30), row("5m", 12, 38), row("15m", 40, 10)], total: 3 } }],
    ]);
    expect(await screen.findByRole("button", { name: "BTCUSDT Weak sell pressure 2/5 TF" })).toBeInTheDocument();
    expect(screen.queryByText(/UNKNOWN/)).not.toBeInTheDocument();
    expect(screen.queryByText("15:30")).not.toBeInTheDocument();
    expect(screen.queryByText(/38 Cr/)).not.toBeInTheDocument();
  });
});

describe("Live prices", () => {
  beforeEach(() => vi.restoreAllMocks());

  const quote = { exchange: "NSE", currency: "INR", as_of: null, status: "LIVE", source: "UPSTOX" };
  const quotes = {
    items: [
      { ...quote, symbol: "NIFTY 50", name: "NIFTY 50", kind: "INDEX", price: 25250, change: 250, change_pct: 1 },
      { ...quote, symbol: "TCS", name: "Tata Consultancy Services", kind: "STOCK", price: 3960, change: -40, change_pct: -1 },
    ],
    sources: [
      { provider: "UPSTOX", covers: "Indian stocks and indices", state: "OK", message: "" },
      { provider: "ALPACA", covers: "US stocks and index funds", state: "OFF", message: "Set ALPACA_ENABLED=true in .env." },
    ],
  };

  it("shows Indian prices to the owner and says what US prices still need", async () => {
    open("/markets", [["/auth/me", { body: { ...USER, is_super_admin: true } }], ["/market-data/quotes/latest", { body: quotes }]]);
    const section = await screen.findByRole("region", { name: "Live prices" });
    expect(await within(section).findByText("25,250.00")).toBeInTheDocument();
    expect(within(section).getByText("₹3,960.00")).toBeInTheDocument();
    expect(within(section).getByText("-1.00%")).toBeInTheDocument();
    expect(within(section).getByText(/US stocks and index funds: Set ALPACA_ENABLED=true/)).toBeInTheDocument();
    const ticker = screen.getByTestId("live-market-ticker");
    expect(within(ticker).getAllByText("25,250.00").length).toBeGreaterThan(0);
  });

  it("does not load or show prices for other roles", async () => {
    const calls = open("/markets", []);
    expect(await screen.findByText("analyst")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Live prices" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.includes("/quotes/latest"))).toBe(false);
  });
});
