import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppRoutes } from "@/App";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider } from "@/features/auth/AuthContext";
import { computeSquarifiedTreemap } from "@/features/institutional-flow/treemapLayout";

function renderRoute(path: string) {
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

function mockBaseEndpoints() {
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
          permissions: ["flow.read", "market.read"],
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/health")) {
      return new Response(
        JSON.stringify({
          status: "healthy",
          application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
          dependencies: { database: { status: "healthy", latency_ms: 1.5 }, redis: { status: "healthy" } },
          timestamp: "2026-12-15T10:00:00Z",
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
          checked_at: "2026-12-15T10:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.includes("/market-flow/classification/summary")) {
      return new Response(
        JSON.stringify({
          total_trades: 0,
          buy_initiated_count: 0,
          sell_initiated_count: 0,
          unknown_count: 0,
          buy_initiated_value: "0",
          sell_initiated_value: "0",
          signed_trade_value: "0",
          latest_observation_timestamp: null,
        }),
        { status: 200 }
      );
    }
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
  });
}

describe("Order Blocks Dashboard & TradingView Heatmap", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("computes squarified treemap geometry preserving total area", () => {
    expect(computeSquarifiedTreemap([])).toEqual([]);

    const rects = computeSquarifiedTreemap([
      { id: "A", weight: 50 },
      { id: "B", weight: 30 },
      { id: "C", weight: 15 },
      { id: "D", weight: 5 },
    ]);
    expect(rects).toHaveLength(4);
    const totalArea = rects.reduce((acc, r) => acc + r.width * r.height, 0);
    expect(totalArea).toBeCloseTo(10000, 1);
    for (const r of rects) {
      expect(r.x).toBeGreaterThanOrEqual(0);
      expect(r.y).toBeGreaterThanOrEqual(0);
      expect(r.width).toBeGreaterThan(0);
      expect(r.height).toBeGreaterThan(0);
    }
  });

  it("renders /order-blocks in honest Live API mode by default and switches to Design Preview with TradingView Heatmap", async () => {
    mockBaseEndpoints();
    renderRoute("/order-blocks");

    expect(await screen.findByTestId("order-blocks-dashboard")).toBeInTheDocument();
    expect(screen.getByText(/0 Verified Order Blocks for Heatmap/i)).toBeInTheDocument();

    // Switch to Design Preview (40+)
    fireEvent.click(screen.getByRole("button", { name: /Load Design Preview \(20\+20\)/i }));

    expect(await screen.findByText(/Auto-Scaled · 40 Stocks \(≥40 min\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Buy blocks · Top 5/i)).toBeInTheDocument();
    expect(screen.getByText(/Sell blocks · Top 5/i)).toBeInTheDocument();
    expect(screen.getByText(/Sector heatmap · net flow/i)).toBeInTheDocument();
    expect(screen.getByText(/Key buy activity/i)).toBeInTheDocument();
    expect(screen.getByText(/Key sell activity/i)).toBeInTheDocument();
    expect(screen.getByText(/Market insight/i)).toBeInTheDocument();

    const heatmap = screen.getByTestId("order-block-heatmap");
    expect(within(heatmap).getAllByTestId("heatmap-sector-group").length).toBeGreaterThanOrEqual(5);
    expect(within(heatmap).getAllByTestId("heatmap-stock-tile")).toHaveLength(40);

    // Click a tile in the TradingView heatmap -> updates Inspector & Flow vs Price
    const inspector = screen.getByTestId("order-block-inspector");
    expect(within(inspector).getByRole("heading", { name: "HDFCBANK" })).toBeInTheDocument();
    const tcsTile = within(heatmap).getByRole("button", { name: /TCS/i });
    fireEvent.click(tcsTile);
    expect(within(inspector).getByRole("heading", { name: "TCS" })).toBeInTheDocument();
    expect(screen.getByText(/TCS · Flow vs price/i)).toBeInTheDocument();

    // Zoom into IT sector in heatmap and reset
    fireEvent.click(within(heatmap).getByTitle(/Zoom into IT/i));
    expect(within(heatmap).getByRole("button", { name: /All Sectors/i })).toBeInTheDocument();
    expect(within(heatmap).getAllByTestId("heatmap-stock-tile").length).toBeLessThan(40);

    fireEvent.click(within(heatmap).getByRole("button", { name: /All Sectors/i }));
    expect(within(heatmap).getAllByTestId("heatmap-stock-tile")).toHaveLength(40);

    // Change Group By -> Buy / Sell Side and Size By -> Mono Size
    fireEvent.change(within(heatmap).getByLabelText("Heatmap Group By"), { target: { value: "side" } });
    expect(within(heatmap).getAllByTestId("heatmap-sector-group")).toHaveLength(2);
    fireEvent.change(within(heatmap).getByLabelText("Heatmap Size By"), { target: { value: "mono" } });
    fireEvent.change(within(heatmap).getByLabelText("Heatmap Color By"), { target: { value: "change_pct" } });

    // Auto-scale up to 100 blocks -> KPIs, Buy/Sell lists, and heatmap all scale 1:1
    fireEvent.change(screen.getByLabelText("Order Blocks Universe Scale"), { target: { value: "50" } });
    expect(await screen.findByText(/Auto-Scaled · 100 Stocks \(≥40 min\)/i)).toBeInTheDocument();
    expect(within(heatmap).getAllByTestId("heatmap-stock-tile")).toHaveLength(100);
    fireEvent.click(screen.getByRole("button", { name: /Show all 50 buy blocks/i }));
    expect(await screen.findByText(/Buy blocks · All \(50\)/i)).toBeInTheDocument();
  });

  it("auto-scales live /market-flow/strength past 40 and across multiple backend pages without truncation, and flags <40 live counts honestly", async () => {
    // 1. Live < 40 (e.g. 12 active institutional stocks)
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
            permissions: ["flow.read", "market.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.5 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/market-flow/strength?")) {
        const items = Array.from({ length: 12 }, (_, i) => ({
          symbol: `LIVE${i + 1}`,
          exchange: "NSE",
          market: "INDIA",
          buying_strength: i < 7 ? 85 - i : 25,
          selling_strength: i < 7 ? 20 : 80 - (i - 7),
          evidence_confidence: 82,
          score_status: "READY",
        }));
        return new Response(JSON.stringify({ items, total: 12 }), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    const first = renderRoute("/order-blocks");
    expect(await screen.findByText(/Live: 12 \/ 40 min floor/i)).toBeInTheDocument();
    expect(within(screen.getByTestId("order-block-heatmap")).getAllByTestId("heatmap-stock-tile")).toHaveLength(12);
    first.unmount();

    // 2. Live > 40 and multi-page (server returns 50 rows per page out of 65 total -> fetches page 1 + page 2)
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.endsWith("/auth/me")) {
        return new Response(
          JSON.stringify({
            user_id: "u1",
            email: "owner@ifi.local",
            username: "ifi_owner",
            status: "ACTIVE",
            is_super_admin: true,
            roles: ["SUPER_ADMIN"],
            permissions: ["flow.read", "market.read"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.5 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
            dependencies: { database: { status: "healthy", latency_ms: 1.5 }, redis: { status: "healthy" } },
            timestamp: "2026-12-15T10:00:00Z",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/market-flow/strength?")) {
        const parsed = new URL(url, "http://localhost");
        const page = Number(parsed.searchParams.get("page") || "1");
        if (page === 1) {
          const items = Array.from({ length: 50 }, (_, i) => ({
            symbol: `STK_${i + 1}`,
            exchange: "NSE",
            market: "INDIA",
            buying_strength: i < 35 ? 88 : 22,
            selling_strength: i < 35 ? 20 : 82,
            evidence_confidence: 85,
            score_status: "READY",
          }));
          return new Response(JSON.stringify({ items, total: 65 }), { status: 200 });
        }
        const items = Array.from({ length: 15 }, (_, i) => ({
          symbol: `STK_${51 + i}`,
          exchange: "NSE",
          market: "INDIA",
          buying_strength: 80,
          selling_strength: 18,
          evidence_confidence: 84,
          score_status: "READY",
        }));
        return new Response(JSON.stringify({ items, total: 65 }), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });

    renderRoute("/order-blocks");
    expect(await screen.findByText(/Auto-Scaled · 65 Stocks \(≥40 min\)/i)).toBeInTheDocument();
    expect(within(screen.getByTestId("order-block-heatmap")).getAllByTestId("heatmap-stock-tile")).toHaveLength(65);
    expect(requestedUrls.some((u) => u.includes("page=1&page_size=500"))).toBe(true);
    expect(requestedUrls.some((u) => u.includes("page=2&page_size=500"))).toBe(true);
  });

  it("opens Order Blocks dashboard when clicking Order Blocks tab inside /institutional-flow", async () => {
    mockBaseEndpoints();
    renderRoute("/institutional-flow?preview=1");

    await screen.findByTestId("institutional-flow-workstation");
    fireEvent.click(screen.getByRole("button", { name: "Order Blocks" }));

    expect(await screen.findByTestId("order-blocks-dashboard")).toBeInTheDocument();
    expect(screen.getByTestId("order-block-heatmap")).toBeInTheDocument();
  });
});
