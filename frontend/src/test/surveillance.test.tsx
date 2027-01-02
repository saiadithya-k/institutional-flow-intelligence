import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { AuthProvider } from "@/features/auth/AuthContext";
import { AppRoutes } from "@/App";

function renderSurveillance() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <AuthProvider>
          <TopBarTelemetryProvider>
            <MemoryRouter initialEntries={["/surveillance"]}>
              <AppRoutes />
            </MemoryRouter>
          </TopBarTelemetryProvider>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

const BASE_ALERT = {
  alert_id: "alert-1111",
  owner_user_id: "00000000-0000-0000-0000-000000000002",
  access_scope: "PERSONAL",
  data_classification: "LICENSED_RESTRICTED",
  fingerprint: "NSE:HDFCBANK:UNUSUAL_BUYING_ACTIVITY:BUY",
  symbol: "HDFCBANK",
  exchange: "NSE",
  market: "INDIA",
  instrument_key: "NSE:HDFCBANK",
  direction: "BUY",
  category: "UNUSUAL_BUYING_ACTIVITY",
  severity: "HIGH",
  lifecycle_state: "ACTIVE",
  activity_score: 84.5,
  buying_score: 84.5,
  selling_score: 15.2,
  evidence_confidence: 78.0,
  activity_intensity: 86.0,
  watchlist_priority: true,
  triggering_detector: "volume_anomaly",
  policy_version: "1.0.0",
  activation_reason: "Sustained buying flow 84.5 >= 65.0 across 2 detectors.",
  detector_contributions: [
    {
      detector_name: "volume_anomaly",
      status: "TRIGGERED",
      direction: "BUY",
      confidence_score: 82.0,
      reason_codes: ["VOLUME_SPIKE_3_4X"],
    },
  ],
  timeframe_confirmations: [
    { timeframe: "5m", direction: "BUY", buying_strength: 84.5, selling_strength: 15.2, confirmed: true },
  ],
  data_provenance: {
    kind: "INFERRED_ACTIVITY",
    provider_code: "ALPACA",
    data_classification: "LICENSED_RESTRICTED",
    verified_execution: false,
    inferred_activity: true,
    delayed: false,
    synthetic: false,
    unavailable: false,
    note: "Inferred from multi-detector flow metrics; not confirmation of an identifiable institution.",
  },
  provenance_kind: "INFERRED_ACTIVITY",
  is_read: false,
  first_detected_at: "2026-12-15T10:00:00Z",
  last_updated_at: "2026-12-15T10:05:00Z",
};

function setupMocks(opts: { empty?: boolean; failStatus?: boolean } = {}) {
  const alertsState = opts.empty ? [] : [{ ...BASE_ALERT }];
  const watchlistItems = opts.empty
    ? []
    : [
        {
          id: "wl-item-1",
          watchlist_id: "wl-1",
          instrument_key: "NSE:HDFCBANK",
          symbol: "HDFCBANK",
          exchange: "NSE",
          market: "INDIA",
          priority_level: 1,
          direction: "BUY",
          latest_activity_score: 84.5,
          buying_score: 84.5,
          selling_score: 15.2,
          evidence_confidence: 78.0,
          active_alert_count: 1,
          created_at: "2026-12-15T09:00:00Z",
        },
      ];

  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url.endsWith("/auth/me")) {
      return new Response(
        JSON.stringify({
          user_id: "00000000-0000-0000-0000-000000000002",
          email: "owner@ifi.local",
          username: "ifi_owner",
          status: "ACTIVE",
          is_super_admin: true,
          roles: ["SUPER_ADMIN"],
          permissions: ["market.read", "flow.read", "monitoring.read"],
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
    if (url.endsWith("/health")) {
      return new Response(
        JSON.stringify({
          status: "healthy",
          application: { name: "IFI", version: "0.1.0", environment: "testing", status: "healthy" },
          dependencies: { database: { status: "healthy" }, redis: { status: "healthy" } },
          timestamp: "2026-12-15T10:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/status")) {
      if (opts.failStatus) {
        return new Response(JSON.stringify({ detail: "Surveillance service offline" }), { status: 503 });
      }
      return new Response(
        JSON.stringify({
          health_status: "HEALTHY",
          monitored_instruments: opts.empty ? 0 : 12,
          priority_watchlist_instruments: watchlistItems.length,
          active_buying_alerts: alertsState.filter((a) => a.direction === "BUY" && a.lifecycle_state === "ACTIVE").length,
          active_selling_alerts: 0,
          validating_alerts: 0,
          resolved_alerts: 0,
          unread_alerts: alertsState.filter((a) => !a.is_read).length,
          cycles_completed: 3,
          last_processed_at: "2026-12-15T10:05:00Z",
          live_trading_enabled: false,
          coverage_notes: [],
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/universe")) {
      return new Response(
        JSON.stringify({
          items: opts.empty
            ? []
            : [
                {
                  instrument_key: "NSE:HDFCBANK",
                  symbol: "HDFCBANK",
                  exchange: "NSE",
                  market: "INDIA",
                  provider_code: "ALPACA",
                  direction: "BUY",
                  buying_score: 84.5,
                  selling_score: 15.2,
                  activity_intensity: 86.0,
                  evidence_confidence: 78.0,
                  persistence_windows: 2,
                  watchlist_priority: true,
                  active_alert_count: 1,
                  coverage_status: "AVAILABLE",
                  provenance_kind: "INFERRED_ACTIVITY",
                  detector_contributions: BASE_ALERT.detector_contributions,
                  timeframe_confirmations: BASE_ALERT.timeframe_confirmations,
                  data_provenance: BASE_ALERT.data_provenance,
                  last_evaluated_at: "2026-12-15T10:05:00Z",
                },
              ],
          total: opts.empty ? 0 : 1,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/watchlists?")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              id: "wl-1",
              owner_user_id: "00000000-0000-0000-0000-000000000002",
              name: "Primary Institutional Watchlist",
              access_scope: "PERSONAL",
              is_default: true,
              items: watchlistItems,
              created_at: "2026-12-15T09:00:00Z",
              updated_at: "2026-12-15T09:00:00Z",
            },
          ],
          total: 1,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/watchlists/wl-1/items") && method === "POST") {
      const body = JSON.parse(String(init?.body || "{}"));
      const created = {
        id: "wl-item-2",
        watchlist_id: "wl-1",
        instrument_key: `${body.exchange}:${body.symbol}`,
        symbol: body.symbol,
        exchange: body.exchange,
        market: body.market,
        priority_level: body.priority_level ?? 1,
        direction: "UNKNOWN",
        latest_activity_score: 0,
        buying_score: 0,
        selling_score: 0,
        evidence_confidence: 0,
        active_alert_count: 0,
        created_at: "2026-12-15T10:10:00Z",
      };
      watchlistItems.push(created);
      return new Response(JSON.stringify(created), { status: 200 });
    }
    if (url.includes("/surveillance/watchlists/wl-1/items/") && method === "DELETE") {
      const id = url.split("/").pop();
      const idx = watchlistItems.findIndex((i) => i.id === id);
      const removed = idx >= 0 ? watchlistItems.splice(idx, 1)[0] : null;
      return new Response(JSON.stringify({ removed: true, item: removed }), { status: 200 });
    }
    if (url.includes("/surveillance/feed")) {
      return new Response(
        JSON.stringify({
          items: opts.empty
            ? []
            : [
                {
                  event_id: "feed-1",
                  timestamp: "2026-12-15T10:05:00Z",
                  kind: "NEW_BUYING",
                  symbol: "HDFCBANK",
                  exchange: "NSE",
                  instrument_key: "NSE:HDFCBANK",
                  direction: "BUY",
                  headline: "HDFCBANK (NSE) — Unusual Buying Activity",
                  summary: "Sustained buying flow 84.5 >= 65.0 across 2 detectors.",
                  activity_score: 84.5,
                  evidence_confidence: 78.0,
                  watchlist_priority: true,
                  provenance_kind: "INFERRED_ACTIVITY",
                  alert_id: "alert-1111",
                  lifecycle_state: "ACTIVE",
                },
              ],
          total: opts.empty ? 0 : 1,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/stocks/")) {
      return new Response(
        JSON.stringify({
          stock: {
            instrument_key: "NSE:HDFCBANK",
            symbol: "HDFCBANK",
            exchange: "NSE",
            market: "INDIA",
            provider_code: "ALPACA",
            direction: "BUY",
            buying_score: 84.5,
            selling_score: 15.2,
            activity_intensity: 86.0,
            evidence_confidence: 78.0,
            persistence_windows: 2,
            watchlist_priority: true,
            active_alert_count: 1,
            coverage_status: "AVAILABLE",
            provenance_kind: "INFERRED_ACTIVITY",
            detector_contributions: BASE_ALERT.detector_contributions,
            timeframe_confirmations: BASE_ALERT.timeframe_confirmations,
            data_provenance: BASE_ALERT.data_provenance,
            last_evaluated_at: "2026-12-15T10:05:00Z",
          },
          alerts: alertsState,
          alert_history: [],
          watchlist_memberships: ["Primary Institutional Watchlist"],
        }),
        { status: 200 }
      );
    }
    if (url.includes("/surveillance/preferences")) {
      return new Response(
        JSON.stringify({
          owner_user_id: "00000000-0000-0000-0000-000000000002",
          alerts_enabled: true,
          buy_alerts_enabled: true,
          sell_alerts_enabled: true,
          min_activity_score: 65,
          min_evidence_confidence: 55,
          min_persistence_windows: 2,
          min_timeframes: 2,
          cooldown_seconds: 300,
          watchlist_priority_boost: true,
          watchlist_only_alerts: false,
          muted_symbols: [],
          updated_at: "2026-12-15T10:00:00Z",
        }),
        { status: 200 }
      );
    }
    if (url.includes("/alerts/stats")) {
      return new Response(
        JSON.stringify({
          total: alertsState.length,
          unread: alertsState.filter((a) => !a.is_read).length,
          detected: 0,
          validating: 0,
          confirmed: 0,
          active: alertsState.filter((a) => a.lifecycle_state === "ACTIVE").length,
          resolved: 0,
          dismissed: alertsState.filter((a) => a.lifecycle_state === "DISMISSED").length,
          buy_active: alertsState.filter((a) => a.direction === "BUY").length,
          sell_active: 0,
          watchlist_active: alertsState.length,
        }),
        { status: 200 }
      );
    }
    if (url.endsWith("/alerts/policies")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              id: "pol-1",
              name: "Unusual Buying Activity",
              category: "UNUSUAL_BUYING_ACTIVITY",
              policy_version: "1.0.0",
              enabled: true,
              min_activity_score: 65,
              min_evidence_confidence: 55,
              min_detectors: 2,
              min_timeframes: 1,
              persistence_windows: 1,
              cooldown_seconds: 300,
              watchlist_only: false,
              severity: "HIGH",
            },
          ],
          total: 1,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/alerts/alert-1111/history")) {
      return new Response(
        JSON.stringify({
          items: [
            {
              history_id: "h-1",
              alert_id: "alert-1111",
              previous_state: "CONFIRMED",
              new_state: "ACTIVE",
              triggering_detector: "volume_anomaly",
              policy_version: "1.0.0",
              reason: "Activated after detector confluence.",
              actor: "surveillance_engine",
              evidence_snapshot: {},
              recorded_at: "2026-12-15T10:05:00Z",
            },
          ],
          total: 1,
        }),
        { status: 200 }
      );
    }
    if (url.includes("/alerts/alert-1111/read") && method === "POST") {
      alertsState[0].is_read = true;
      return new Response(JSON.stringify(alertsState[0]), { status: 200 });
    }
    if (url.includes("/alerts/alert-1111/acknowledge") && method === "POST") {
      alertsState[0].is_read = true;
      (alertsState[0] as Record<string, unknown>).acknowledged_at = "2026-12-15T10:06:00Z";
      return new Response(JSON.stringify(alertsState[0]), { status: 200 });
    }
    if (url.includes("/alerts?page_size=")) {
      return new Response(JSON.stringify({ items: alertsState, total: alertsState.length }), { status: 200 });
    }
    if (url.includes("/market-data/quotes")) {
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    }
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
  });
}

describe("Institutional Surveillance UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Surveillance Desk, Feed, Priority Watchlist CRUD, Alert Drawer, Stock Investigation & Preferences", async () => {
    setupMocks();
    renderSurveillance();

    await waitFor(() => {
      expect(screen.getByText("Unusual buying and selling in your watchlist, with the evidence behind each result.")).toBeInTheDocument();
      expect(screen.getByText("HDFCBANK (NSE) — Unusual Buying Activity")).toBeInTheDocument();
    });

    // Add RELIANCE to Priority Watchlist
    const symbolInput = screen.getByLabelText("Watchlist stock symbol");
    fireEvent.change(symbolInput, { target: { value: "RELIANCE" } });
    fireEvent.click(screen.getByRole("button", { name: /add stock/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Remove RELIANCE from watchlist/i })).toBeInTheDocument();
    });

    // Switch to Alert Center & open explainability drawer
    fireEvent.click(screen.getByRole("button", { name: /alert center/i }));
    await waitFor(() => {
      expect(screen.getByText("UNUSUAL BUYING ACTIVITY")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("UNUSUAL BUYING ACTIVITY"));
    await waitFor(() => {
      expect(screen.getByText("Detector Contributions (1)")).toBeInTheDocument();
      expect(screen.getByText("volume_anomaly")).toBeInTheDocument();
    });

    // Switch to Stock Investigation
    fireEvent.click(screen.getByRole("button", { name: /stock investigation/i }));
    await waitFor(() => {
      expect(screen.getByText("Multi-Timeframe Confirmations")).toBeInTheDocument();
      expect(screen.getByText("Watchlist: Primary Institutional Watchlist")).toBeInTheDocument();
    });

    // Switch to Alert Preferences
    fireEvent.click(screen.getByRole("button", { name: /alert preferences/i }));
    await waitFor(() => {
      expect(screen.getByText("Alert Thresholds & Preferences")).toBeInTheDocument();
      expect(screen.getByText("Alert Rule Policies")).toBeInTheDocument();
    });
  });

  it("renders honest empty and API error states cleanly", async () => {
    setupMocks({ empty: true, failStatus: true });
    renderSurveillance();

    await waitFor(() => {
      expect(screen.getByText("Surveillance API Error")).toBeInTheDocument();
      expect(screen.getByText("No matching surveillance events")).toBeInTheDocument();
      expect(screen.getByText("No stocks on the watchlist")).toBeInTheDocument();
    });
  });
});
