import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppRoutes } from "@/App";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider } from "@/features/auth/AuthContext";

function renderAppWithTicker(path = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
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
}

describe("Premium Global Market Ticker", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("renders OFFLINE honestly when providers are disabled and orders categories Indices -> Crypto -> FX -> Equities", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "owner@ifi.local",
            username: "ifi_owner",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["market.read", "flow.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.2 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/market-data/ingestion/status")) {
        return new Response(
          JSON.stringify({
            provider_code: "binance_spot",
            enabled: false,
            initial_symbols: ["BTCUSDT", "ETHUSDT"],
            initial_timeframes: ["1h"],
            historical_days_default: 30,
            websocket: { running: false, connected: false },
            stored_candles_total: 0,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/fx/rates/latest")) return new Response("[]", { status: 200 });
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    renderAppWithTicker("/");
    const ticker = await screen.findByTestId("live-market-ticker");
    expect(within(ticker).getByTestId("ticker-status-badge")).toHaveTextContent("OFFLINE");

    // Verify ordering: Index (NIFTY 50) -> Crypto (BTC) -> FX (USD/INR) -> Equities (HDFCBANK)
    const buttons = within(ticker).getAllByRole("button");
    const symbols = buttons.map((b) => b.textContent || "");
    const niftyIdx = symbols.findIndex((t) => t.includes("NIFTY 50"));
    const btcIdx = symbols.findIndex((t) => t.includes("BTC"));
    const fxIdx = symbols.findIndex((t) => t.includes("USD/INR"));
    const hdfcIdx = symbols.findIndex((t) => t.includes("HDFCBANK"));
    expect(niftyIdx).toBeGreaterThan(0);
    expect(btcIdx).toBeGreaterThan(niftyIdx);
    expect(fxIdx).toBeGreaterThan(btcIdx);
    expect(hdfcIdx).toBeGreaterThan(fxIdx);

    // Pause / Resume toggle works cleanly
    const toggleBtn = within(ticker).getByRole("button", { name: /Pause market ticker/i });
    expect(toggleBtn).toHaveTextContent("ON");
    fireEvent.click(toggleBtn);
    expect(within(ticker).getByRole("button", { name: /Resume market ticker/i })).toHaveTextContent("PAUSED");
  });

  it("displays LIVE status with genuine positive/negative candle movements and FX rates, and handles reduced motion", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "owner@ifi.local",
            username: "ifi_owner",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["market.read", "flow.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.0 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/market-data/ingestion/status")) {
        return new Response(
          JSON.stringify({
            provider_code: "binance_spot",
            enabled: true,
            initial_symbols: ["BTCUSDT", "ETHUSDT"],
            initial_timeframes: ["1h"],
            historical_days_default: 30,
            websocket: { running: true, connected: true },
            stored_candles_total: 120,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/market-data/candles") && url.includes("symbol=BTCUSDT")) {
        return new Response(
          JSON.stringify({
            items: [
              { close: "95200.00", open: "94000.00" },
              { close: "94000.00", open: "93500.00" },
            ],
            total: 2,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/market-data/candles") && url.includes("symbol=ETHUSDT")) {
        return new Response(
          JSON.stringify({
            items: [
              { close: "3200.00", open: "3300.00" },
              { close: "3250.00", open: "3300.00" },
            ],
            total: 2,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/fx/rates/latest")) {
        return new Response(
          JSON.stringify([
            { base_currency: "USD", quote_currency: "INR", rate: "84.9150", rate_date: "2026-12-15" },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    renderAppWithTicker("/");
    const ticker = await screen.findByTestId("live-market-ticker");
    expect(await within(ticker).findByTestId("ticker-status-badge")).toHaveTextContent("LIVE");
    expect((await within(ticker).findAllByText(/\+1\.28%/)).length).toBeGreaterThanOrEqual(1);
    expect((await within(ticker).findAllByText(/-1\.54%/)).length).toBeGreaterThanOrEqual(1);
    expect((await within(ticker).findAllByText(/84\.9150/)).length).toBeGreaterThanOrEqual(1);

    // Reduced motion disables scrolling animation cleanly
    fireEvent.click(screen.getByRole("button", { name: /Toggle reduced motion/i }));
    expect(within(ticker).getByRole("button", { name: /Pause market ticker/i })).toHaveTextContent("STATIC");
  });

  it("navigates to Order Blocks or Markets Instrument Explorer when a ticker instrument is clicked and shows UNAVAILABLE on network failure", async () => {
    // 1. Authenticated user: clicking HDFCBANK opens /order-blocks, clicking BTC opens /markets
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "owner@ifi.local",
            username: "ifi_owner",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["market.read", "flow.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.0 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    const first = renderAppWithTicker("/");
    const ticker = await screen.findByTestId("live-market-ticker");

    // Clicking HDFCBANK navigates to /order-blocks?symbol=HDFCBANK
    const hdfcBtn = within(ticker).getAllByRole("button", { name: /HDFCBANK/i })[0];
    fireEvent.click(hdfcBtn);
    expect(await screen.findByTestId("order-blocks-dashboard")).toBeInTheDocument();

    // Clicking BTC navigates to /markets?search=BTCUSDT (Instrument Explorer)
    const btcBtn = within(ticker).getAllByRole("button", { name: /BTC/i })[0];
    fireEvent.click(btcBtn);
    expect(await screen.findByText(/Markets, Exchanges & Data Coverage/i)).toBeInTheDocument();
    first.unmount();

    // 2. Network failure shows UNAVAILABLE honestly
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    renderAppWithTicker("/");
    const offlineTicker = await screen.findByTestId("live-market-ticker");
    expect(await within(offlineTicker).findByTestId("ticker-status-badge")).toHaveTextContent("UNAVAILABLE");
  });
});
