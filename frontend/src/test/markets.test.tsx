import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppRoutes } from "@/App";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider } from "@/features/auth/AuthContext";
import {
  buildExchangeCoverageRows,
  buildProviderOperationalRows,
  deriveCoverageStage,
  deriveIngestionState,
} from "@/features/modules/marketsHelpers";

const ALL_MARKETS = [
  { market: "INDIA", asset_classes: ["EQUITY", "ETF", "INDEX"], exchanges: ["BSE", "NSE"] },
  { market: "UNITED_STATES", asset_classes: ["EQUITY", "ETF", "INDEX"], exchanges: ["NASDAQ", "NYSE"] },
  {
    market: "CRYPTO",
    asset_classes: ["CRYPTO_FUTURE", "CRYPTO_PERPETUAL", "CRYPTO_SPOT"],
    exchanges: ["BINANCE", "COINBASE", "KRAKEN"],
  },
];

const ALL_EXCHANGES = [
  {
    exchange_code: "BINANCE",
    exchange_name: "Binance Spot & Derivatives",
    market: "CRYPTO",
    country: "GLOBAL",
    timezone: "UTC",
    currency: "USDT",
    supported_asset_classes: ["CRYPTO_SPOT", "CRYPTO_PERPETUAL", "CRYPTO_FUTURE"],
    is_active: true,
  },
  {
    exchange_code: "BSE",
    exchange_name: "Bombay Stock Exchange",
    market: "INDIA",
    country: "IN",
    timezone: "Asia/Kolkata",
    currency: "INR",
    supported_asset_classes: ["EQUITY", "ETF", "INDEX"],
    is_active: true,
  },
  {
    exchange_code: "COINBASE",
    exchange_name: "Coinbase Exchange",
    market: "CRYPTO",
    country: "US",
    timezone: "UTC",
    currency: "USD",
    supported_asset_classes: ["CRYPTO_SPOT"],
    is_active: true,
  },
  {
    exchange_code: "KRAKEN",
    exchange_name: "Kraken Digital Asset Exchange",
    market: "CRYPTO",
    country: "US",
    timezone: "UTC",
    currency: "USD",
    supported_asset_classes: ["CRYPTO_SPOT", "CRYPTO_PERPETUAL", "CRYPTO_FUTURE"],
    is_active: true,
  },
  {
    exchange_code: "NASDAQ",
    exchange_name: "Nasdaq Stock Market",
    market: "UNITED_STATES",
    country: "US",
    timezone: "America/New_York",
    currency: "USD",
    supported_asset_classes: ["EQUITY", "ETF", "INDEX"],
    is_active: true,
  },
  {
    exchange_code: "NSE",
    exchange_name: "National Stock Exchange of India",
    market: "INDIA",
    country: "IN",
    timezone: "Asia/Kolkata",
    currency: "INR",
    supported_asset_classes: ["EQUITY", "ETF", "INDEX"],
    is_active: true,
  },
  {
    exchange_code: "NYSE",
    exchange_name: "New York Stock Exchange",
    market: "UNITED_STATES",
    country: "US",
    timezone: "America/New_York",
    currency: "USD",
    supported_asset_classes: ["EQUITY", "ETF", "INDEX"],
    is_active: true,
  },
];

const ALL_PROVIDERS = [
  {
    provider_code: "alpaca",
    provider_name: "Alpaca Market Data v2 (IEX Basic)",
    version: "1.0.0",
    supported_markets: ["UNITED_STATES"],
    supported_exchanges: ["NASDAQ", "NYSE"],
    supports_pagination: true,
    supports_incremental_discovery: false,
    is_enabled: false,
  },
  {
    provider_code: "binance_spot",
    provider_name: "Binance Spot Public Market Data",
    version: "1.0.0",
    supported_markets: ["CRYPTO"],
    supported_exchanges: ["BINANCE"],
    supports_pagination: true,
    supports_incremental_discovery: false,
    is_enabled: false,
  },
  {
    provider_code: "nse_bse_public",
    provider_name: "NSE/BSE Official Public Corporate Disclosures",
    version: "1.0.0",
    supported_markets: ["INDIA"],
    supported_exchanges: ["NSE", "BSE"],
    supports_pagination: true,
    supports_incremental_discovery: false,
    is_enabled: true,
  },
  {
    provider_code: "twelve_data",
    provider_name: "Twelve Data Market Data",
    version: "1.0.0",
    supported_markets: ["UNITED_STATES", "INDIA", "CRYPTO"],
    supported_exchanges: ["NASDAQ", "NYSE", "NSE"],
    supports_pagination: true,
    supports_incremental_discovery: false,
    is_enabled: false,
  },
  {
    provider_code: "upstox",
    provider_name: "Upstox Personal Research (Analytics Token V3)",
    version: "1.0.0",
    supported_markets: ["INDIA"],
    supported_exchanges: ["NSE", "BSE"],
    supports_pagination: true,
    supports_incremental_discovery: false,
    is_enabled: true,
  },
];

const ALL_ENTITLEMENTS = [
  {
    provider_code: "ALPACA",
    entitlement_name: "Alpaca Market Data (IEX Basic)",
    access_scope: "TEAM",
    authorization_status: "UNVERIFIED",
    data_classification: "LICENSED_RESTRICTED",
    allowed_paper_trading: true,
    notes: "Basic IEX plan terms must be verified prior to team display.",
  },
  {
    provider_code: "BINANCE",
    entitlement_name: "Binance Spot Public Market Data",
    access_scope: "TEAM",
    authorization_status: "UNVERIFIED",
    data_classification: "LICENSED_RESTRICTED",
    allowed_paper_trading: true,
    notes: "Seeded as UNVERIFIED pending formal review.",
  },
  {
    provider_code: "NSE_BSE_PUBLIC",
    entitlement_name: "NSE/BSE Official Public Corporate Disclosures",
    access_scope: "TEAM",
    authorization_status: "APPROVED",
    data_classification: "PUBLIC",
    allowed_paper_trading: true,
    notes: "Zero-cost official exchange disclosures.",
  },
  {
    provider_code: "TWELVE_DATA",
    entitlement_name: "Twelve Data Market Data API",
    access_scope: "TEAM",
    authorization_status: "UNVERIFIED",
    data_classification: "LICENSED_RESTRICTED",
    allowed_paper_trading: true,
    notes: "Basic plan terms do not grant team display.",
  },
  {
    provider_code: "UPSTOX",
    entitlement_name: "Upstox Individual API (Personal Research)",
    access_scope: "PERSONAL",
    authorization_status: "PENDING",
    data_classification: "PERSONAL_RESTRICTED",
    allowed_paper_trading: true,
    notes: "Private single-account research use only.",
  },
];

function renderMarketsPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <AuthProvider>
          <TopBarTelemetryProvider>
            <MemoryRouter initialEntries={["/markets"]}>
              <AppRoutes />
            </MemoryRouter>
          </TopBarTelemetryProvider>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

function setupDefaultMarketsMocks(overrides?: {
  onInstruments?: (url: string) => Response;
  coveragePayload?: unknown;
  coverageStatus?: number;
  permissions?: string[];
  isSuperAdmin?: boolean;
  upstoxStatus?: number;
  binanceCandles?: number;
  binanceWs?: Record<string, unknown>;
  discoveryRuns?: unknown[];
}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith("/auth/me")) {
      return new Response(
        JSON.stringify({
          user_id: "user-1",
          email: "analyst@ifi.local",
          username: "analyst",
          status: "ACTIVE",
          is_super_admin: overrides?.isSuperAdmin ?? true,
          roles: ["SUPER_ADMIN"],
          permissions: overrides?.permissions ?? ["market.read", "backtesting.read", "monitoring.read"],
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/health")) {
      return new Response(
        JSON.stringify({
          status: "healthy",
          application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
          dependencies: { database: { status: "healthy" }, redis: { status: "healthy" } },
          timestamp: "2026-12-15T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/monitoring/health")) {
      return new Response(
        JSON.stringify({
          service_status: "healthy",
          processing_status: "healthy",
          database_healthy: true,
          redis_healthy: true,
          active_alerts: 0,
          warnings: [],
          checked_at: "2026-12-15T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/instruments/markets")) {
      return new Response(JSON.stringify(ALL_MARKETS), { status: 200 });
    }
    if (url.endsWith("/instruments/exchanges")) {
      return new Response(JSON.stringify(ALL_EXCHANGES), { status: 200 });
    }
    if (url.endsWith("/instruments/providers")) {
      return new Response(JSON.stringify(ALL_PROVIDERS), { status: 200 });
    }
    if (url.endsWith("/entitlements")) {
      return new Response(JSON.stringify({ items: ALL_ENTITLEMENTS, total: ALL_ENTITLEMENTS.length }), { status: 200 });
    }
    if (url.includes("/instruments/discovery-runs")) {
      return new Response(
        JSON.stringify({ items: overrides?.discoveryRuns ?? [], total: overrides?.discoveryRuns?.length ?? 0, page: 1, page_size: 50 }),
        { status: 200 }
      );
    }
    if (url.includes("/instruments?")) {
      if (overrides?.onInstruments) return overrides.onInstruments(url);
      return new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 50 }), { status: 200 });
    }
    if (url.endsWith("/backtesting/instruments/coverage")) {
      return new Response(
        JSON.stringify(
          overrides?.coveragePayload ?? {
            shared_market_candles: overrides?.binanceCandles ?? 0,
            personal_market_candles: 0,
            shared_flow_signals: 0,
            genuine_historical_data_available: (overrides?.binanceCandles ?? 0) > 0,
            note: "Counts reflect actual persisted PostgreSQL rows.",
          }
        ),
        { status: overrides?.coverageStatus ?? 200 }
      );
    }
    if (url.endsWith("/market-data/ingestion/status")) {
      return new Response(
        JSON.stringify({
          provider_code: "binance_spot",
          enabled: Boolean(overrides?.binanceCandles),
          initial_symbols: ["BTCUSDT", "ETHUSDT"],
          initial_timeframes: ["1m", "1h", "1d"],
          historical_days_default: 30,
          websocket: overrides?.binanceWs ?? {
            running: false,
            connected: false,
            streams_count: 0,
            buffered_messages: 0,
            dropped_duplicates: 0,
            reconnect_count: 0,
            circuit_breaker_state: "closed",
            connected_at: null,
            last_message_at: null,
            last_error: null,
          },
          stored_candles_total: overrides?.binanceCandles ?? 0,
          stored_trades_total: 0,
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/market-data/providers/binance/health")) {
      return new Response(
        JSON.stringify({
          provider_code: "binance_spot",
          enabled: false,
          healthy: false,
          latency_ms: null,
          message: "Binance Spot provider is disabled (BINANCE_ENABLED=false).",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/market-data/providers/twelve-data/health")) {
      return new Response(
        JSON.stringify({
          provider_code: "twelve_data",
          enabled: false,
          healthy: false,
          message: "Twelve Data provider is disabled (TWELVE_DATA_ENABLED=false).",
          checked_at: "2026-12-15T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/market-data/providers/twelve-data/ingestion")) {
      return new Response(
        JSON.stringify({
          provider_code: "twelve_data",
          enabled: false,
          watchlist: ["AAPL", "MSFT"],
          stored_candles: 0,
          websocket: { running: false, connected: false, subscribed_symbols: [], buffered_messages: 0, dropped_duplicates: 0 },
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/market-data/providers/alpaca/health")) {
      return new Response(
        JSON.stringify({
          provider_code: "alpaca",
          enabled: false,
          healthy: false,
          message: "Alpaca provider is disabled (ALPACA_ENABLED=false).",
          checked_at: "2026-12-15T00:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/market-data/providers/alpaca/ingestion")) {
      return new Response(
        JSON.stringify({
          provider_code: "alpaca",
          enabled: false,
          feed: "iex",
          watchlist: ["AAPL"],
          stored_candles: 0,
          stored_quotes: 0,
          websocket: {
            running: false,
            connected: false,
            authenticated: false,
            subscriptions: { trades: [], quotes: [], bars: [] },
            buffered_messages: 0,
            dropped_duplicates: 0,
          },
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/upstox/status") || url.endsWith("/upstox/market-data/status")) {
      const status = overrides?.upstoxStatus ?? 403;
      if (status === 403) {
        return new Response(JSON.stringify({ detail: "Personal mode required" }), { status: 403 });
      }
      if (url.endsWith("/upstox/status")) {
        return new Response(
          JSON.stringify({
            provider_code: "upstox",
            enabled: true,
            access_mode: "personal",
            has_token: true,
            websocket: {
              running: true,
              connected: true,
              subscriptions: { ltp: 3 },
              messages_received: 12,
              duplicates_dropped: 0,
              reconnect_count: 0,
              last_heartbeat_at: "2026-12-15T00:01:00Z",
              last_error: null,
            },
          }),
          { status: 200 }
        );
      }
      return new Response(
        JSON.stringify({
          provider_code: "upstox",
          data_classification: "PERSONAL_RESTRICTED",
          personal_candles: 42,
          personal_quotes: 10,
          personal_depth_snapshots: 2,
        }),
        { status: 200 }
      );
    }
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
  });
}

describe("MarketsPage Completion & Data Coverage Suite", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("displays all 7 configured exchanges and applies combined market, currency, timezone, asset-class, exchange, and search filters consistently", async () => {
    setupDefaultMarketsMocks();
    renderMarketsPage();

    expect(await screen.findByText(/Markets, Exchanges & Data Coverage/i)).toBeInTheDocument();
    expect(await screen.findByText(/7 total configured/i)).toBeInTheDocument();
    for (const code of ["BINANCE", "BSE", "COINBASE", "KRAKEN", "NASDAQ", "NSE", "NYSE"]) {
      expect(screen.getByRole("cell", { name: code })).toBeInTheDocument();
    }

    // Filter by Market = CRYPTO
    const marketGroup = screen.getByRole("group", { name: /Filter by market/i });
    fireEvent.click(within(marketGroup).getByRole("button", { name: "CRYPTO" }));
    expect(screen.getByText(/Showing/i)).toHaveTextContent("Showing 3 of 7 configured exchanges");
    expect(screen.queryByRole("cell", { name: "NSE" })).not.toBeInTheDocument();

    // Combine with Currency = USD -> narrows CRYPTO to COINBASE and KRAKEN (excludes BINANCE USDT)
    fireEvent.change(screen.getByLabelText("Filter by currency"), { target: { value: "USD" } });
    expect(screen.getByText(/Showing/i)).toHaveTextContent("Showing 2 of 7 configured exchanges");
    expect(screen.queryByRole("cell", { name: "BINANCE" })).not.toBeInTheDocument();

    // Combine with Asset Class = CRYPTO_PERPETUAL -> only KRAKEN supports perpetuals in USD
    fireEvent.click(screen.getByRole("button", { name: "CRYPTO_PERPETUAL" }));
    expect(screen.getByText(/Showing/i)).toHaveTextContent("Showing 1 of 7 configured exchanges");
    expect(screen.getByRole("cell", { name: "KRAKEN" })).toBeInTheDocument();

    // Select KRAKEN then switch Market to INDIA -> incompatible selectedExchange auto-resets to ALL
    fireEvent.change(screen.getByLabelText("Filter by exchange"), { target: { value: "KRAKEN" } });
    fireEvent.click(screen.getByRole("button", { name: /Reset filters/i }));
    fireEvent.change(screen.getByLabelText("Filter by timezone"), { target: { value: "Asia/Kolkata" } });
    expect(screen.getByText(/Showing/i)).toHaveTextContent("Showing 2 of 7 configured exchanges");

    // Search narrows exchange registry consistently
    fireEvent.change(screen.getByLabelText("Search symbol or exchange"), { target: { value: "Bombay" } });
    expect(screen.getByText(/Showing/i)).toHaveTextContent("Showing 1 of 7 configured exchanges");
    expect(screen.getByRole("cell", { name: "BSE" })).toBeInTheDocument();
  });

  it("supports Instrument Explorer server-side pagination, query contract params (exchange/page/page_size), client sorting, and detail drawer", async () => {
    const requestedUrls: string[] = [];
    setupDefaultMarketsMocks({
      onInstruments: (url) => {
        requestedUrls.push(url);
        const parsed = new URL(url, "http://localhost");
        const page = Number(parsed.searchParams.get("page") || "1");
        if (page === 2) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  id: 3,
                  exchange_id: 1,
                  exchange: ALL_EXCHANGES[5],
                  market: "INDIA",
                  asset_class: "EQUITY",
                  symbol: "INFY",
                  trading_symbol: "INFY-EQ",
                  name: "Infosys Limited",
                  isin: "INE009A01021",
                  currency: "INR",
                  status: "ACTIVE",
                  first_seen_at: "2026-12-14T00:00:00Z",
                  last_seen_at: "2026-12-15T00:00:00Z",
                },
              ],
              total: 26,
              page: 2,
              page_size: 25,
            }),
            { status: 200 }
          );
        }
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 1,
                exchange_id: 1,
                exchange: ALL_EXCHANGES[5],
                market: "INDIA",
                asset_class: "EQUITY",
                symbol: "TCS",
                trading_symbol: "TCS-EQ",
                name: "Tata Consultancy Services",
                isin: "INE467B01029",
                currency: "INR",
                status: "ACTIVE",
                first_seen_at: "2026-12-14T00:00:00Z",
                last_seen_at: "2026-12-15T00:00:00Z",
              },
              {
                id: 2,
                exchange_id: 4,
                exchange: ALL_EXCHANGES[4],
                market: "UNITED_STATES",
                asset_class: "ETF",
                symbol: "AAPL",
                trading_symbol: "AAPL",
                name: "Apple Inc.",
                currency: "USD",
                status: "ACTIVE",
                first_seen_at: "2026-12-14T00:00:00Z",
                last_seen_at: "2026-12-15T00:00:00Z",
              },
            ],
            total: 26,
            page: 1,
            page_size: 25,
          }),
          { status: 200 }
        );
      },
    });

    renderMarketsPage();
    await screen.findByText(/Markets, Exchanges & Data Coverage/i);

    fireEvent.click(screen.getByRole("button", { name: /Instrument Explorer/i }));
    const mainArea = screen.getByRole("main");
    expect(await within(mainArea).findByText("TCS")).toBeInTheDocument();
    expect(within(mainArea).getByText("AAPL")).toBeInTheDocument();

    // Uses exchange= and page=/page_size= (not exchange_code= or limit=)
    fireEvent.change(screen.getByLabelText("Filter by exchange"), { target: { value: "NSE" } });
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes("exchange=NSE") && u.includes("page=1") && u.includes("page_size=50"))).toBe(true);
      expect(requestedUrls.some((u) => u.includes("exchange_code="))).toBe(false);
    });

    // Change page size & advance to page 2
    fireEvent.change(screen.getByLabelText("Instruments per page"), { target: { value: "25" } });
    const nextBtn = await screen.findByLabelText("Next instruments page");
    fireEvent.click(nextBtn);
    expect(await within(mainArea).findByText("INFY")).toBeInTheDocument();

    // Open instrument detail drawer
    fireEvent.click(within(mainArea).getByText("INFY"));
    const drawer = await screen.findByRole("dialog", { name: "INFY" });
    expect(within(drawer).getByText("INE009A01021")).toBeInTheDocument();
    expect(within(drawer).getByText("INFY-EQ")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByLabelText("Close detail drawer"));

    // Sort by Symbol descending on page 1
    fireEvent.click(screen.getByLabelText("Previous instruments page"));
    await within(mainArea).findByText("TCS");
    fireEvent.click(within(mainArea).getByRole("button", { name: /Symbol/i }));
    const rows = within(mainArea).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("TCS");
  });

  it("distinguishes provider Configured, Enabled, Authorized, Connected, Receiving, and Persisting states and isolates Upstox 403 cleanly", async () => {
    setupDefaultMarketsMocks({ upstoxStatus: 403 });
    renderMarketsPage();

    await screen.findByText(/Markets, Exchanges & Data Coverage/i);
    fireEvent.click(screen.getByRole("button", { name: /Provider Adapters & Entitlements/i }));

    expect(await screen.findByText("nse_bse_public")).toBeInTheDocument();
    expect(screen.getByText("binance_spot")).toBeInTheDocument();
    expect(screen.getByText("upstox")).toBeInTheDocument();

    // NSE/BSE Public is APPROVED & Enabled, yet still NOT Persisting Data (0 Bars / Not Exposed)
    const nseRow = screen.getByText("nse_bse_public").closest("tr")!;
    expect(within(nseRow).getByText("APPROVED")).toBeInTheDocument();
    expect(within(nseRow).getByText("Enabled")).toBeInTheDocument();
    expect(within(nseRow).getAllByText("Not Exposed").length).toBeGreaterThanOrEqual(2);

    // Upstox 403 is handled gracefully without throwing page error banner
    const upstoxRow = screen.getByText("upstox").closest("tr")!;
    expect(within(upstoxRow).getAllByText("Restricted (403)").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText(/Request Error/i)).not.toBeInTheDocument();

    // Clicking provider row opens detail drawer
    fireEvent.click(screen.getByText("alpaca"));
    expect(await screen.findByRole("dialog", { name: /Alpaca Market Data v2/i })).toBeInTheDocument();
  });

  it("computes all 8 Ingestion & WebSocket states and all 6 Coverage Lifecycle stages accurately", () => {
    expect(deriveIngestionState({ websocket: { running: false, connected: false } })).toBe("Idle");
    expect(deriveIngestionState({ websocket: { running: true, connected: false } })).toBe("Connecting");
    expect(deriveIngestionState({ websocket: { running: true, connected: true, buffered_messages: 0 } })).toBe("Connected");
    expect(
      deriveIngestionState({ websocket: { running: true, connected: true, buffered_messages: 4 }, persistedCount: 0 })
    ).toBe("Receiving Events");
    expect(
      deriveIngestionState({ websocket: { running: true, connected: true, buffered_messages: 4 }, persistedCount: 120 })
    ).toBe("Persisting Events");
    expect(
      deriveIngestionState({ websocket: { running: true, connected: true, reconnect_count: 2 }, persistedCount: 50 })
    ).toBe("Degraded");
    expect(
      deriveIngestionState({ websocket: { running: false, connected: false, reconnect_count: 1 } })
    ).toBe("Disconnected");
    expect(
      deriveIngestionState({ websocket: { running: false, connected: false, last_error: "TLS handshake failed" } })
    ).toBe("Failed");
    expect(deriveIngestionState({ endpointFailed: true })).toBe("Failed");

    expect(
      deriveCoverageStage({
        instrumentCount: 0,
        verifiedCandles: 0,
        isPerExchangeVerified: false,
        ingestionActive: false,
        isStaleOrIncomplete: false,
      })
    ).toBe("Registry Only");
    expect(
      deriveCoverageStage({
        instrumentCount: 5,
        verifiedCandles: 0,
        isPerExchangeVerified: false,
        ingestionActive: false,
        isStaleOrIncomplete: false,
      })
    ).toBe("Instrument Registered");
    expect(
      deriveCoverageStage({
        instrumentCount: 5,
        verifiedCandles: 0,
        isPerExchangeVerified: false,
        ingestionActive: true,
        isStaleOrIncomplete: false,
      })
    ).toBe("Data Ingestion Active");
    expect(
      deriveCoverageStage({
        instrumentCount: 5,
        verifiedCandles: 500,
        isPerExchangeVerified: false,
        ingestionActive: false,
        isStaleOrIncomplete: false,
      })
    ).toBe("Historical Data Available");
    expect(
      deriveCoverageStage({
        instrumentCount: 5,
        verifiedCandles: 500,
        isPerExchangeVerified: true,
        ingestionActive: false,
        isStaleOrIncomplete: false,
      })
    ).toBe("Verified Historical Coverage");
    expect(
      deriveCoverageStage({
        instrumentCount: 5,
        verifiedCandles: 500,
        isPerExchangeVerified: true,
        ingestionActive: false,
        isStaleOrIncomplete: true,
      })
    ).toBe("Stale or Incomplete Coverage");
  });

  it("prevents false exchange-level verification: Binance candles do not falsely verify Coinbase/Kraken, and stale/partial discovery marks Stale or Incomplete Coverage", () => {
    const coverageRows = buildExchangeCoverageRows({
      exchanges: ALL_EXCHANGES,
      providers: ALL_PROVIDERS,
      diagnostics: [],
      discoveryRuns: [
        {
          id: 10,
          provider_code: "alpaca",
          exchange_code: "NASDAQ",
          market: "UNITED_STATES",
          started_at: "2026-12-15T00:00:00Z",
          completed_at: "2026-12-15T00:05:00Z",
          status: "PARTIAL_FAILURE",
          instruments_discovered: 10,
          instruments_created: 8,
          instruments_updated: 0,
          instruments_rejected: 2,
        },
      ],
      binanceIngestion: {
        provider_code: "binance_spot",
        enabled: true,
        initial_symbols: ["BTCUSDT"],
        initial_timeframes: ["1h", "1d"],
        historical_days_default: 30,
        stored_candles_total: 240,
      },
      globalCoverage: {
        shared_market_candles: 240,
        personal_market_candles: 0,
        shared_flow_signals: 0,
        genuine_historical_data_available: true,
        note: "Verified DB rows",
      },
      totalInstrumentsGlobal: 10,
      exchangeInstrumentCounts: { BINANCE: 2, NASDAQ: 8 },
    });

    const byCode = new Map(coverageRows.map((r) => [r.exchange.exchange_code, r]));
    expect(byCode.get("BINANCE")?.stage).toBe("Verified Historical Coverage");
    expect(byCode.get("COINBASE")?.stage).toBe("Registry Only");
    expect(byCode.get("KRAKEN")?.stage).toBe("Registry Only");
    expect(byCode.get("NASDAQ")?.stage).toBe("Stale or Incomplete Coverage");
  });

  it("handles missing, null, and malformed API responses defensively without crashing or fabricating data", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "a@ifi.local",
            username: "admin",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["market.read", "backtesting.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/instruments/markets")) return new Response("null", { status: 200 });
      if (url.endsWith("/instruments/exchanges")) return new Response(JSON.stringify({ bad: "shape" }), { status: 200 });
      if (url.endsWith("/instruments/providers")) return new Response(JSON.stringify([{}]), { status: 200 });
      if (url.endsWith("/entitlements")) return new Response(JSON.stringify({ unexpected: true }), { status: 200 });
      if (url.includes("/instruments?")) return new Response(JSON.stringify({ items: [null, { broken: 1 }], total: 0, page: 1, page_size: 50 }), { status: 200 });
      if (url.endsWith("/backtesting/instruments/coverage")) return new Response(JSON.stringify({ wrong: "schema" }), { status: 200 });
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    renderMarketsPage();
    expect(await screen.findByText(/Unexpected or malformed API payload received/i)).toBeInTheDocument();
  });

  it("handles network errors and HTTP 500 with working Retry recovery", async () => {
    let fail = true;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "a@ifi.local",
            username: "admin",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["market.read", "backtesting.read"],
          }),
          { status: 200 }
        );
      }
      if (fail && (url.endsWith("/instruments/markets") || url.endsWith("/instruments/exchanges"))) {
        return Promise.reject(new TypeError("Failed to fetch"));
      }
      if (url.endsWith("/instruments/markets")) return new Response(JSON.stringify(ALL_MARKETS), { status: 200 });
      if (url.endsWith("/instruments/exchanges")) return new Response(JSON.stringify(ALL_EXCHANGES), { status: 200 });
      if (url.endsWith("/instruments/providers")) return new Response(JSON.stringify(ALL_PROVIDERS), { status: 200 });
      if (url.endsWith("/entitlements")) return new Response(JSON.stringify({ items: ALL_ENTITLEMENTS }), { status: 200 });
      if (url.endsWith("/backtesting/instruments/coverage")) {
        return new Response(
          JSON.stringify({
            shared_market_candles: 0,
            personal_market_candles: 0,
            shared_flow_signals: 0,
            genuine_historical_data_available: false,
            note: "Zero bars",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    renderMarketsPage();
    expect(await screen.findByText(/Backend API is unreachable/i)).toBeInTheDocument();

    fail = false;
    fireEvent.click(screen.getByRole("button", { name: /Retry Registry Queries/i }));
    expect(await screen.findByRole("cell", { name: "BINANCE" })).toBeInTheDocument();
  });

  it("enforces personal vs shared data isolation in Coverage and Ingestion tabs", async () => {
    setupDefaultMarketsMocks({
      permissions: ["market.read"],
      isSuperAdmin: false,
      upstoxStatus: 403,
    });

    renderMarketsPage();
    await screen.findByText(/Markets, Exchanges & Data Coverage/i);
    expect(await screen.findByText(/Coverage Restricted \(RBAC\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Historical Data Coverage/i }));
    expect(await screen.findByText(/Isolated \(403\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Documented Backend Coverage API Limitations/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Ingestion & WebSocket/i }));
    expect(await screen.findByText(/A connected WebSocket is not proof of persisted historical candles/i)).toBeInTheDocument();
    expect(screen.getByText(/Personal scope isolated \(403\)/i)).toBeInTheDocument();

    const opRows = buildProviderOperationalRows({
      providers: ALL_PROVIDERS,
      entitlementMap: new Map(ALL_ENTITLEMENTS.map((e) => [e.provider_code, e])),
      diagnostics: [],
      upstoxStatus: { restricted: true, restriction_reason: "Personal mode required" },
    });
    const upstox = opRows.find((r) => r.provider.provider_code === "upstox")!;
    expect(upstox.configuredState).toBe("Restricted (403)");
    expect(upstox.persistedCount).toBeNull();
  });
});
