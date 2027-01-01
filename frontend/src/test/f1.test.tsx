import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppRoutes } from "@/App";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { AuthProvider } from "@/features/auth/AuthContext";

function renderApp(initialPath = "/") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <AuthProvider>
          <TopBarTelemetryProvider>
            <MemoryRouter initialEntries={[initialPath]}>
              <AppRoutes />
            </MemoryRouter>
          </TopBarTelemetryProvider>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

function mockHealthyEndpoints(opts: { viewerOnly?: boolean } = {}) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith("/auth/me")) {
      if (opts.viewerOnly) {
        return new Response(
          JSON.stringify({
            user_id: "viewer-1",
            email: "viewer@ifi.local",
            username: "viewer_user",
            status: "ACTIVE",
            is_super_admin: false,
            roles: ["VIEWER"],
            permissions: ["market.read", "flow.read", "backtesting.read"],
          }),
          { status: 200 }
        );
      }
      return new Response(
        JSON.stringify({
          user_id: "00000000-0000-0000-0000-000000000002",
          email: "owner@ifi.local",
          username: "ifi_owner",
          status: "ACTIVE",
          is_super_admin: true,
          roles: ["SUPER_ADMIN"],
          permissions: ["market.read", "flow.read", "monitoring.read", "risk.read", "paper.read", "backtesting.read", "admin.users.manage"],
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/monitoring/health")) {
      return new Response(
        JSON.stringify({
          service_status: "healthy",
          processing_status: "degraded",
          database_healthy: true,
          redis_healthy: true,
          active_alerts: 0,
          warnings: ["inactive_consumers:1"],
          checked_at: "2026-12-14T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/health")) {
      return new Response(
        JSON.stringify({
          status: "healthy",
          application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
          dependencies: {
            database: { status: "healthy", timescaledb_version: "2.32.2", latency_ms: 2.1 },
            redis: { status: "healthy", latency_ms: 0.4 },
          },
          timestamp: "2026-12-14T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/instruments/providers")) {
      return new Response(JSON.stringify([]), { status: 200 });
    }
    if (url.endsWith("/instruments/markets")) {
      return new Response(
        JSON.stringify([{ market: "INDIA", asset_classes: ["EQUITY"], exchanges: ["NSE"] }]),
        { status: 200 }
      );
    }
    if (url.endsWith("/instruments/exchanges")) {
      return new Response(
        JSON.stringify([
          {
            exchange_code: "NSE",
            exchange_name: "National Stock Exchange",
            market: "INDIA",
            country: "IN",
            timezone: "Asia/Kolkata",
            currency: "INR",
            supported_asset_classes: ["EQUITY"],
            is_active: true,
          },
        ]),
        { status: 200 }
      );
    }
    if (url.endsWith("/backtesting/instruments/coverage")) {
      return new Response(
        JSON.stringify({
          shared_market_candles: 0,
          personal_market_candles: 0,
          shared_flow_signals: 0,
          genuine_historical_data_available: false,
          note: "Zero genuine candles.",
        }),
        { status: 200 }
      );
    }
    if (url.includes("/backtesting/runs/run-1/equity-curve")) {
      return new Response(
        JSON.stringify({
          items: [
            { timestamp: "2026-01-01T15:15:00+00:00", equity: "100000.00", drawdown_pct: 0 },
            { timestamp: "2026-01-02T15:15:00+00:00", equity: "102500.00", drawdown_pct: 0 },
          ],
          total: 2,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/backtesting/runs/run-1/drawdown")) {
      return new Response(
        JSON.stringify({
          items: [
            { timestamp: "2026-01-01T15:15:00+00:00", drawdown_pct: 0, regime: "INSUFFICIENT_DATA" },
            { timestamp: "2026-01-02T15:15:00+00:00", drawdown_pct: -1.2, regime: "INSUFFICIENT_DATA" },
          ],
          total: 2,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/backtesting/runs/run-1/performance")) {
      return new Response(
        JSON.stringify({
          run_id: "run-1",
          performance: { total_return_pct: 2.5, max_drawdown_pct: -1.2, sharpe_ratio: null, historical_var_95: null, var_methodology: "Requires >= 20 observations" },
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/backtesting/runs") || url.includes("/backtesting/runs?limit=")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              run_id: "run-1",
              config_id: "cfg-1",
              idempotency_key: "bt-synth-01",
              status: "COMPLETED",
              market: "NSE",
              timeframe: "1d",
              provider_code: "NSE_BSE_PUBLIC",
              is_synthetic: true,
              data_coverage_pct: 90.91,
              quality_warnings: [],
              performance: { total_return_pct: 2.5, max_drawdown_pct: -1.2 },
              started_at: "2026-01-01T00:00:00Z",
            },
          ],
          total: 1,
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/monitoring/agents")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              agent_id: "ifi-market-data-agent",
              role: "market_data",
              state: "running",
              health_status: "healthy",
              execution_count: 5,
              failure_count: 0,
              retry_count: 0,
              last_execution_id: "exec-1",
              last_successful_execution_at: "2026-12-14T00:00:00Z",
              last_duration_ms: 0.85,
              last_error: null,
            },
            {
              agent_id: "ifi-recovery-diagnostics-agent",
              role: "recovery_diagnostics",
              state: "running",
              health_status: "healthy",
              execution_count: 0,
              failure_count: 0,
              retry_count: 0,
              last_execution_id: null,
              last_successful_execution_at: null,
              last_duration_ms: 0,
              last_error: null,
            },
          ],
          total: 2,
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/risk/health")) {
      return new Response(
        JSON.stringify({ status: "healthy", paper_trading_only: true, live_trading_enabled: false, config_version: "3.6.0" }),
        { status: 200 }
      );
    }
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
  });
}

describe("F1-R2 Institutional Terminal Verification", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("renders Overview Command Centre and displays honest error state when backend is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp("/");
    expect(await screen.findByText(/Platform Overview — Institutional Command Centre/i)).toBeInTheDocument();
    expect(await screen.findByText(/Backend service is unreachable/i)).toBeInTheDocument();
  });

  it("enforces RBAC permission filtering for non-admin roles and exposes Paper-Only + Reduce Motion controls", async () => {
    mockHealthyEndpoints({ viewerOnly: true });
    renderApp("/");
    expect(await screen.findByText(/Platform Overview — Institutional Command Centre/i)).toBeInTheDocument();

    const sidebar = screen.getByRole("complementary", { name: /Primary Navigation/i });
    fireEvent.click(within(sidebar).getByRole("button", { name: /Expand sidebar/i }));
    expect(within(sidebar).getByRole("link", { name: /^Markets$/i })).toBeInTheDocument();
    expect(within(sidebar).queryByRole("link", { name: /^Paper Trading$/i })).not.toBeInTheDocument();
    expect(within(sidebar).queryByRole("link", { name: /^Administration$/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Toggle reduced motion/i }));
    expect(localStorage.getItem("ifi_reduced_motion")).toBe("1");
  });

  it("supports keyboard navigation in Global Search modal", async () => {
    mockHealthyEndpoints();
    renderApp("/");
    await screen.findByText(/Platform Overview — Institutional Command Centre/i);

    fireEvent.click(screen.getByText(/Search modules, instruments, or endpoints/i));
    const searchInput = await screen.findByPlaceholderText(/Search modules, API endpoints/i);
    fireEvent.change(searchInput, { target: { value: "agents" } });
    expect(await screen.findByText(/API Endpoint Directory/i)).toBeInTheDocument();
    fireEvent.keyDown(searchInput, { key: "Enter" });
    expect(await screen.findByText(/what it last found/i)).toBeInTheDocument();
  });

  it("separates registry vs operational data coverage and filters Markets cleanly", async () => {
    mockHealthyEndpoints();
    renderApp("/markets");
    expect(await screen.findByText(/Markets, Exchanges & Data Coverage/i)).toBeInTheDocument();
    expect(await screen.findByText(/Registry Only \(0 Bars\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Instrument Explorer/i }));
    expect(await screen.findByText(/0 Persisted Canonical Instruments/i)).toBeInTheDocument();
  });

  it("renders Agent topology and distinguishes lifecycle vs verified data", async () => {
    mockHealthyEndpoints();
    renderApp("/agents");
    expect(await screen.findByText(/what it last found/i)).toBeInTheDocument();
    expect(await screen.findByText(/4 · Verified Market Data/i)).toBeInTheDocument();
    expect(await screen.findByText(/NO \(0 BARS\)/i)).toBeInTheDocument();
  });

  it("labels synthetic fixtures explicitly and switches Equity vs Drawdown chart modes on Backtesting", async () => {
    mockHealthyEndpoints();
    renderApp("/backtesting");
    expect(await screen.findByText(/SYNTHETIC FIXTURE NOTICE/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Drawdown Curve/i }));
    expect(await screen.findByText(/Historical Drawdown \(%\)/i)).toBeInTheDocument();
  });

  it("displays PAPER ONLY enforcement banner on Paper Trading", async () => {
    mockHealthyEndpoints();
    renderApp("/paper-trading");
    expect(await screen.findByText(/PAPER ONLY EXECUTION MODE/i)).toBeInTheDocument();
  });

  it("sends paper orders without a price and shows the server's price", async () => {
    const sent: Array<Record<string, unknown>> = [];
    mockHealthyEndpoints();
    const base = vi.mocked(globalThis.fetch).getMockImplementation()!;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/paper/orders")) {
        sent.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify({ status: "FILLED", risk_decision: "APPROVED", reference_price: "101.5" }), { status: 200 });
      }
      if (url.endsWith("/paper/accounts")) {
        const account = { account_id: "a-1", name: "Desk", base_currency: "INR", cash_balance: "1000", realized_pnl: "0" };
        return new Response(JSON.stringify({ items: [account], total: 1 }), { status: 200 });
      }
      return base(input, init);
    });
    renderApp("/paper-trading");
    fireEvent.click(await screen.findByRole("button", { name: /Submit Simulated Paper Order/i }));
    expect(await screen.findByText(/Market price: 101.5/i)).toBeInTheDocument();
    expect(Object.keys(sent[0]).sort()).toEqual(
      ["account_id", "exchange", "idempotency_key", "limit_price", "order_type", "quantity", "side", "symbol"]
    );
    expect(sent[0]).toMatchObject({ order_type: "MARKET", limit_price: null, exchange: "NSE" });
  });

  it("lists waiting paper orders and cancels one", async () => {
    let cancelled = 0;
    mockHealthyEndpoints();
    const base = vi.mocked(globalThis.fetch).getMockImplementation()!;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
      if (url.endsWith("/paper/accounts")) {
        return json({ items: [{ account_id: "a-1", name: "Desk", base_currency: "INR", cash_balance: "1000", realized_pnl: "0" }], total: 1 });
      }
      if (url.endsWith("/paper/orders/o-1/cancel") && init?.method === "POST") {
        cancelled += 1;
        return json({ order_id: "o-1", status: "CANCELLED" });
      }
      if (url.endsWith("/paper/accounts/a-1/orders")) {
        const order = { side: "BUY", order_type: "LIMIT", quantity: "10", filled_quantity: "0", limit_price: "95" };
        return json({
          items: [
            { ...order, order_id: "o-1", symbol: "WAITS", status: cancelled ? "CANCELLED" : "PENDING_TRIGGER" },
            { ...order, order_id: "o-2", symbol: "DONE", status: "FILLED" },
          ],
        });
      }
      return base(input, init);
    });
    renderApp("/paper-trading");
    fireEvent.click(await screen.findByRole("button", { name: /Waiting Orders/i }));
    expect(await screen.findByText("WAITS")).toBeInTheDocument();
    expect(screen.queryByText("DONE")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("0 Waiting Orders")).toBeInTheDocument();
    expect(cancelled).toBe(1);
  });

  it("renders F2 Institutional Flow Workstation in honest Live API mode by default", async () => {
    mockHealthyEndpoints();
    renderApp("/institutional-flow");
    expect(await screen.findByTestId("institutional-flow-workstation")).toBeInTheDocument();
    expect(await screen.findByText(/0 Stock Activity Blocks/i)).toBeInTheDocument();
    expect(screen.getByText(/Options Chain Flow Unavailable/i)).toBeInTheDocument();
    expect(screen.getByText(/0 Intraday Flow Streams/i)).toBeInTheDocument();
  });

  it("supports F2 Design Preview (20+20) toggle, stock block filtering, inspector selection, and fullscreen canvas", async () => {
    mockHealthyEndpoints();
    renderApp("/institutional-flow");
    await screen.findByTestId("institutional-flow-workstation");

    // Toggle to explicitly badged Illustrative 20+20 Design Preview
    fireEvent.click(screen.getByRole("button", { name: /Design Preview \(20\+20\)/i }));
    expect(await screen.findByText(/ILLUSTRATIVE 20\+20 DESIGN FIXTURE/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Buy Build-Up \(20\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sell Build-Up \(20\)/i })).toBeInTheDocument();

    // Selecting a stock block updates the Stock Inspector
    const inspector = screen.getByTestId("stock-inspector");
    expect(within(inspector).getByRole("heading", { name: "HDFCBANK" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /TCS.*Long Build-Up/i }));
    expect(within(inspector).getByRole("heading", { name: "TCS" })).toBeInTheDocument();

    // Filter via external controls and verify inline stock nodes + graph synchronize 1:1
    const controls = screen.getByTestId("flow-external-controls");
    const grid = screen.getByTestId("stock-activity-grid");
    fireEvent.click(within(controls).getByRole("button", { name: /Sell Build-Up \(20\)/i }));
    expect(screen.getAllByTestId("flow-depth-bar")).toHaveLength(20);
    expect(screen.getAllByTestId("flow-curve-line")).toHaveLength(20);
    expect(within(grid).getByRole("button", { name: /JUBLFOOD.*Short Build-Up/i })).toBeInTheDocument();

    const searchInput = within(controls).getByLabelText("Filter stock blocks");
    fireEvent.change(searchInput, { target: { value: "TITAN" } });
    expect(within(grid).getByRole("button", { name: /TITAN.*Short Build-Up/i })).toBeInTheDocument();
    expect(within(grid).queryByRole("button", { name: /JUBLFOOD.*Short Build-Up/i })).not.toBeInTheDocument();
    expect(screen.getAllByTestId("flow-depth-bar")).toHaveLength(1);
    expect(screen.getAllByTestId("flow-curve-line")).toHaveLength(1);

    // Switch inspector tab and open/close fullscreen canvas
    fireEvent.click(within(inspector).getByRole("button", { name: "Profile" }));
    expect(within(inspector).getByText(/Data Status/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Expand canvas fullscreen/i }));
    expect(await screen.findByRole("button", { name: /Exit canvas fullscreen/i })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
  });

  it("enforces exact 1:1 scaling (X companies = X depth bars = X flow lines) across Top 20, Top 25, and Top 50", async () => {
    mockHealthyEndpoints();
    renderApp("/institutional-flow?preview=1");
    await screen.findByTestId("flow-external-controls");

    // Default Top 20 -> 40 companies (20 buy + 20 sell) = 40 depth bars = 40 flow curves
    expect(screen.getAllByTestId("flow-depth-bar")).toHaveLength(40);
    expect(screen.getAllByTestId("flow-curve-line")).toHaveLength(40);

    // Scale to Top 25 -> 50 companies (25+25) = 50 depth bars = 50 flow curves
    fireEvent.click(screen.getByRole("button", { name: "Top 25" }));
    expect(screen.getAllByTestId("flow-depth-bar")).toHaveLength(50);
    expect(screen.getAllByTestId("flow-curve-line")).toHaveLength(50);

    // Scale to Top 50 -> 100 companies (50+50) = 100 depth bars = 100 flow curves
    fireEvent.click(screen.getByRole("button", { name: "Top 50" }));
    expect(screen.getAllByTestId("flow-depth-bar")).toHaveLength(100);
    expect(screen.getAllByTestId("flow-curve-line")).toHaveLength(100);
  });

  it("stops particle RAF animation loop cleanly when Reduce Motion is active on /institutional-flow", async () => {
    const rafSpy = vi.spyOn(window, "requestAnimationFrame");
    mockHealthyEndpoints();
    const { unmount } = renderApp("/institutional-flow?preview=1");
    await screen.findByText(/ILLUSTRATIVE 20\+20 DESIGN FIXTURE/i);

    const toggleMotion = screen.getByRole("button", { name: /Toggle reduced motion/i });
    fireEvent.click(toggleMotion);
    expect(localStorage.getItem("ifi_reduced_motion")).toBe("1");
    const countAtPause = rafSpy.mock.calls.length;
    await Promise.resolve();
    expect(rafSpy.mock.calls.length - countAtPause).toBeLessThanOrEqual(1);
    unmount();
  });

  it("opens bespoke CustomSelect sector dropdown and dynamically scales the unified flow graph", async () => {
    mockHealthyEndpoints();
    const { unmount } = renderApp("/institutional-flow");
    fireEvent.click(await screen.findByRole("button", { name: /Design Preview \(20\+20\)/i }));

    expect(document.querySelectorAll('[data-testid="flow-depth-bar"]').length).toBe(40);
    expect(document.querySelectorAll('[data-testid="flow-curve-line"]').length).toBe(40);

    const sectorTrigger = screen.getByRole("button", { name: "Filter sector" });
    fireEvent.click(sectorTrigger);
    expect(screen.getByRole("listbox", { name: "Filter sector" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("option", { name: /Banking/i }));
    expect(screen.queryByRole("listbox", { name: "Filter sector" })).not.toBeInTheDocument();

    const filteredBars = document.querySelectorAll('[data-testid="flow-depth-bar"]').length;
    const filteredCurves = document.querySelectorAll('[data-testid="flow-curve-line"]').length;
    expect(filteredBars).toBeGreaterThan(0);
    expect(filteredBars).toBeLessThan(40);
    expect(filteredCurves).toBe(filteredBars);

    // Verify right sidebar is non-sticky and houses Market Context (incl. SENSEX) while Institutional Categories sits in top header bar
    const rightSidebar = screen.getByTestId("flow-right-sidebar");
    expect(rightSidebar.className).not.toContain("sticky");
    expect(within(rightSidebar).getByText("Market Context")).toBeInTheDocument();
    expect(within(rightSidebar).getByText("NIFTY 50")).toBeInTheDocument();
    expect(within(rightSidebar).getByText("BANKNIFTY")).toBeInTheDocument();
    expect(within(rightSidebar).getByText("SENSEX")).toBeInTheDocument();
    expect(within(rightSidebar).queryByText("Institutional Categories")).not.toBeInTheDocument();

    const headerInst = screen.getByTestId("header-institutional-categories");
    expect(within(headerInst).getByText("Institutional Categories")).toBeInTheDocument();
    expect(within(headerInst).getByText("FII")).toBeInTheDocument();
    expect(within(headerInst).getByText("DII")).toBeInTheDocument();
    unmount();
  });

  it("removes green clover badge and toggles sidebar expand/contract when clicking empty sidebar space", async () => {
    mockHealthyEndpoints();
    const { unmount } = renderApp("/");
    const sidebar = await screen.findByRole("complementary", { name: /Primary Navigation/i });

    // Green clover SVG badge is removed
    expect(document.getElementById("cloverGrad")).toBeNull();

    // Starts collapsed; clicking empty space inside aside expands it
    expect(sidebar).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(sidebar);
    expect(sidebar).toHaveAttribute("aria-expanded", "true");
    expect(within(sidebar).getByText("STOCK PRO")).toBeInTheDocument();

    // Clicking empty space in expanded mode contracts it back
    fireEvent.click(sidebar);
    expect(sidebar).toHaveAttribute("aria-expanded", "false");
    unmount();
  });

  it("renders /evidence safely for [], null, missing properties, and unexpected response structures", async () => {
    // 1. Empty array [] + full-viewport container check
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/sec/ownership/13f/managers")) return new Response("[]", { status: 200 });
      if (url.endsWith("/fundamentals/evidence/summary")) return new Response("null", { status: 200 });
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });
    const first = renderApp("/evidence");
    expect(await screen.findByText(/0 Evidence Documents & 0 13F Managers Ingested/i)).toBeInTheDocument();
    expect(screen.getByTestId("terminal-viewport-shell").className).toContain("w-[100dvw]");
    expect(screen.getByTestId("terminal-viewport-shell").className).toContain("h-[100dvh]");
    first.unmount();

    // 2. Null manager response + missing properties [{}]
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/sec/ownership/13f/managers")) return new Response("null", { status: 200 });
      if (url.endsWith("/fundamentals/evidence/summary")) return new Response("{}", { status: 200 });
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });
    const second = renderApp("/evidence");
    expect(await screen.findByText(/0 Evidence Documents & 0 13F Managers Ingested/i)).toBeInTheDocument();
    second.unmount();

    // 3. Missing optional fields inside manager row [{}]
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/sec/ownership/13f/managers")) return new Response("[{}]", { status: 200 });
      if (url.endsWith("/fundamentals/evidence/summary")) {
        return new Response(JSON.stringify({ total_documents: 3 }), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });
    const third = renderApp("/evidence");
    expect(await screen.findByText("3")).toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
    third.unmount();

    // 4. Unexpected non-array / schema mismatch
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/sec/ownership/13f/managers")) {
        return new Response(JSON.stringify({ unexpected: true }), { status: 200 });
      }
      if (url.endsWith("/fundamentals/evidence/summary")) {
        return new Response(JSON.stringify({ wrong: "schema" }), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });
    const fourth = renderApp("/evidence");
    expect(await screen.findByText(/Unexpected Response Format Received/i)).toBeInTheDocument();
    fourth.unmount();
  });

  it("handles /evidence HTTP 500 errors, network failures, and loading skeletons cleanly", async () => {
    // 1. Loading skeleton while /sec/ownership/13f/managers is pending
    vi.spyOn(globalThis, "fetch").mockImplementation(
      () => new Promise<Response>(() => {})
    );
    const loadingView = renderApp("/evidence");
    expect(screen.getAllByLabelText("Loading").length).toBeGreaterThanOrEqual(1);
    loadingView.unmount();

    // 2. HTTP 500 response
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/sec/ownership/13f/managers")) {
        return new Response(JSON.stringify({ detail: "Internal error" }), { status: 500 });
      }
      return new Response(JSON.stringify({ total_documents: 0, extracted_documents: 0, failed_documents: 0 }), { status: 200 });
    });
    const httpErrView = renderApp("/evidence");
    expect(await screen.findByText(/Evidence Request Failed/i)).toBeInTheDocument();
    httpErrView.unmount();

    // 3. Network failure
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp("/evidence");
    expect(await screen.findByText(/Evidence Endpoints Unreachable/i)).toBeInTheDocument();
  });

  it("renders Multi-Timeframe, Regimes, Fundamentals, Providers & Admin routes cleanly without errors", async () => {
    mockHealthyEndpoints();
    for (const [path, heading] of [
      ["/multi-timeframe", /Multi-Timeframe & Signal Analysis/i],
      ["/regimes", /Market Regime Intelligence/i],
      ["/fundamentals", /Fundamentals and SEC filings/i],
      ["/providers", /Data Providers & Entitlement Control/i],
      ["/admin", /Security & Administration/i],
    ] as const) {
      const { unmount } = renderApp(path);
      expect(await screen.findByText(heading)).toBeInTheDocument();
      unmount();
    }
  });
});
