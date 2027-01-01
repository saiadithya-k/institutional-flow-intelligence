import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest, getAccessToken, getApiBaseUrl } from "@/services/apiClient";
import {
  AlertHistoryEntry,
  AlertPolicy,
  AlertStats,
  StockInvestigationResponse,
  SurveillanceAlert,
  SurveillanceFeedItem,
  SurveillanceIncident,
  SurveillancePreference,
  SurveillanceStatusResponse,
  SurveillanceStockState,
  SurveillanceWatchlist,
} from "./types";

export type WsConnectionState = "CONNECTED" | "CONNECTING" | "POLLING" | "DISCONNECTED";

export function useSurveillanceData(selectedInstrumentKey: string | null) {
  const qc = useQueryClient();
  const [wsState, setWsState] = useState<WsConnectionState>("CONNECTING");
  const lastSeqRef = useRef<number>(0);

  const statusQuery = useQuery({
    queryKey: ["surveillance", "status"],
    queryFn: ({ signal }) => apiRequest<SurveillanceStatusResponse>("/surveillance/status?mine=true", { signal }),
    refetchInterval: 15000,
  });

  const universeQuery = useQuery({
    queryKey: ["surveillance", "universe"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: SurveillanceStockState[]; total: number }>("/surveillance/universe?page_size=200", {
        signal,
      }),
    refetchInterval: 15000,
  });

  const watchlistsQuery = useQuery({
    queryKey: ["surveillance", "watchlists"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: SurveillanceWatchlist[]; total: number }>("/surveillance/watchlists?mine=true", { signal }),
  });

  const feedQuery = useQuery({
    queryKey: ["surveillance", "feed"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: SurveillanceFeedItem[]; total: number }>("/surveillance/feed?limit=100", { signal }),
    refetchInterval: 10000,
  });

  const alertsQuery = useQuery({
    queryKey: ["surveillance", "alerts"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: SurveillanceAlert[]; total: number }>("/alerts?page_size=100&mine=true", { signal }),
    refetchInterval: 10000,
  });

  const incidentsQuery = useQuery({
    queryKey: ["surveillance", "incidents"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: SurveillanceIncident[]; total: number }>("/surveillance/incidents", { signal }),
    refetchInterval: 10000,
  });

  const statsQuery = useQuery({
    queryKey: ["surveillance", "alert-stats"],
    queryFn: ({ signal }) => apiRequest<AlertStats>("/alerts/stats?mine=true", { signal }),
    refetchInterval: 10000,
  });

  const policiesQuery = useQuery({
    queryKey: ["surveillance", "policies"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: AlertPolicy[]; total: number }>("/alerts/policies", { signal }),
  });

  const preferencesQuery = useQuery({
    queryKey: ["surveillance", "preferences"],
    queryFn: ({ signal }) => apiRequest<SurveillancePreference>("/surveillance/preferences", { signal }),
  });

  const investigationQuery = useQuery({
    queryKey: ["surveillance", "stock", selectedInstrumentKey],
    enabled: Boolean(selectedInstrumentKey),
    queryFn: ({ signal }) =>
      apiRequest<StockInvestigationResponse>(
        `/surveillance/stocks/${encodeURIComponent(selectedInstrumentKey || "")}`,
        { signal }
      ),
  });

  const invalidateAll = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["surveillance"] });
  }, [qc]);

  // WebSocket live push with reconnect backoff and sequence dedup
  useEffect(() => {
    if (typeof WebSocket === "undefined") {
      setWsState("POLLING");
      return;
    }

    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let heartbeatTimer: number | null = null;
    let attempt = 0;

    const connect = () => {
      if (cancelled) return;
      setWsState("CONNECTING");
      const base = getApiBaseUrl().replace(/^http/, "ws");
      const token = getAccessToken();
      const wsUrl = token
        ? `${base}/surveillance/ws?token=${encodeURIComponent(token)}`
        : `${base}/surveillance/ws`;

      try {
        ws = new WebSocket(wsUrl);
      } catch {
        setWsState("POLLING");
        return;
      }

      ws.onopen = () => {
        if (cancelled) return;
        attempt = 0;
        setWsState("CONNECTED");
        heartbeatTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(String(event.data));
          if (typeof msg.seq === "number") {
            if (msg.seq <= lastSeqRef.current) return;
            lastSeqRef.current = msg.seq;
          }
          if (msg.event_type === "SURVEILLANCE_ALERT_UPDATED" || msg.event_type === "SURVEILLANCE_FEED_EVENT") {
            invalidateAll();
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onerror = () => {
        if (!cancelled) setWsState("POLLING");
      };

      ws.onclose = () => {
        if (heartbeatTimer !== null) {
          window.clearInterval(heartbeatTimer);
          heartbeatTimer = null;
        }
        if (cancelled) return;
        setWsState("DISCONNECTED");
        const delayMs = Math.min(15000, 1500 * Math.pow(2, attempt));
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, delayMs);
      };
    };

    connect();
    return () => {
      cancelled = true;
      if (heartbeatTimer !== null) window.clearInterval(heartbeatTimer);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (ws) {
        try {
          ws.close();
        } catch {
          // ignore
        }
      }
    };
  }, [invalidateAll]);

  const runCycleMutation = useMutation({
    mutationFn: () => apiRequest("/surveillance/cycle", { method: "POST" }),
    onSuccess: invalidateAll,
  });

  const addWatchlistItemMutation = useMutation({
    mutationFn: (vars: {
      watchlistId: string;
      symbol: string;
      exchange: string;
      market: string;
      priorityLevel?: number;
      notes?: string;
    }) =>
      apiRequest(`/surveillance/watchlists/${vars.watchlistId}/items`, {
        method: "POST",
        body: {
          symbol: vars.symbol,
          exchange: vars.exchange,
          market: vars.market,
          priority_level: vars.priorityLevel ?? 1,
          notes: vars.notes,
        },
      }),
    onSuccess: invalidateAll,
  });

  const removeWatchlistItemMutation = useMutation({
    mutationFn: (vars: { watchlistId: string; itemId: string }) =>
      apiRequest(`/surveillance/watchlists/${vars.watchlistId}/items/${vars.itemId}`, {
        method: "DELETE",
      }),
    onSuccess: invalidateAll,
  });

  const alertActionMutation = useMutation({
    mutationFn: (vars: { alertId: string; action: "read" | "acknowledge" | "dismiss" | "resolve"; note?: string }) =>
      apiRequest<SurveillanceAlert>(`/alerts/${vars.alertId}/${vars.action}`, {
        method: "POST",
        body: vars.action === "read" ? undefined : { note: vars.note ?? null },
      }),
    onSuccess: invalidateAll,
  });

  const updatePreferencesMutation = useMutation({
    mutationFn: (body: Partial<SurveillancePreference>) =>
      apiRequest<SurveillancePreference>("/surveillance/preferences", {
        method: "PUT",
        body,
      }),
    onSuccess: invalidateAll,
  });

  const updatePolicyMutation = useMutation({
    mutationFn: (vars: { policyId: string; body: Partial<AlertPolicy> }) =>
      apiRequest<AlertPolicy>(`/alerts/policies/${vars.policyId}`, {
        method: "PUT",
        body: vars.body,
      }),
    onSuccess: invalidateAll,
  });

  const fetchAlertHistory = useCallback(async (alertId: string): Promise<AlertHistoryEntry[]> => {
    const res = await apiRequest<{ items: AlertHistoryEntry[]; total: number }>(`/alerts/${alertId}/history`);
    return res.items;
  }, []);

  return {
    wsState,
    statusQuery,
    universeQuery,
    watchlistsQuery,
    feedQuery,
    alertsQuery,
    incidentsQuery,
    statsQuery,
    policiesQuery,
    preferencesQuery,
    investigationQuery,
    invalidateAll,
    runCycleMutation,
    addWatchlistItemMutation,
    removeWatchlistItemMutation,
    alertActionMutation,
    updatePreferencesMutation,
    updatePolicyMutation,
    fetchAlertHistory,
  };
}
