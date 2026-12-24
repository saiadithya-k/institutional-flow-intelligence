import {
  AlpacaHealthResponse,
  AlpacaIngestionResponse,
  BacktestCoverageResponse,
  BinanceHealthResponse,
  DiscoveryRunItem,
  EntitlementItem,
  ExchangeDefinition,
  IngestionStatusResponse,
  InstrumentItem,
  InstrumentProviderItem,
  MarketDefinition,
  ProviderWebSocketStatus,
  TwelveDataHealthResponse,
  TwelveDataIngestionResponse,
  UpstoxMarketDataStatusResponse,
  UpstoxStatusResponse,
} from "@/types/api";

export type IngestionDiagnosticState =
  | "Idle"
  | "Connecting"
  | "Connected"
  | "Receiving Events"
  | "Persisting Events"
  | "Degraded"
  | "Disconnected"
  | "Failed";

export type CoverageLifecycleStage =
  | "Registry Only"
  | "Instrument Registered"
  | "Data Ingestion Active"
  | "Historical Data Available"
  | "Verified Historical Coverage"
  | "Stale or Incomplete Coverage";

export type BadgeTone = "neutral" | "accent" | "cyan" | "positive" | "negative" | "warning";

const PROVIDER_ENTITLEMENT_ALIASES: Record<string, string> = {
  BINANCE_SPOT: "BINANCE",
  BINANCE_SPOT_PROVIDER: "BINANCE",
  BINANCE: "BINANCE",
  TWELVE_DATA: "TWELVE_DATA",
  ALPACA: "ALPACA",
  UPSTOX: "UPSTOX",
  NSE_BSE_PUBLIC: "NSE_BSE_PUBLIC",
  FRANKFURTER: "FRANKFURTER",
  FRED: "FRED",
  SEC_EDGAR: "SEC_EDGAR",
};

export function normalizeProviderKey(code: string): string {
  const cleaned = code.trim().toUpperCase();
  return PROVIDER_ENTITLEMENT_ALIASES[cleaned] ?? cleaned;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

function asFiniteNumber(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

export function parseMarketsResponse(raw: unknown): { items: MarketDefinition[]; malformed: boolean } {
  if (raw === undefined || raw === null) return { items: [], malformed: false };
  if (!Array.isArray(raw)) return { items: [], malformed: true };
  const items: MarketDefinition[] = [];
  let malformed = false;
  for (const row of raw) {
    if (!isRecord(row) || typeof row.market !== "string") {
      malformed = true;
      continue;
    }
    items.push({
      market: row.market,
      asset_classes: asStringArray(row.asset_classes),
      exchanges: asStringArray(row.exchanges),
    });
  }
  return { items, malformed };
}

export function parseExchangesResponse(raw: unknown): { items: ExchangeDefinition[]; malformed: boolean } {
  if (raw === undefined || raw === null) return { items: [], malformed: false };
  if (!Array.isArray(raw)) return { items: [], malformed: true };
  const items: ExchangeDefinition[] = [];
  let malformed = false;
  for (const row of raw) {
    if (!isRecord(row) || typeof row.exchange_code !== "string" || typeof row.market !== "string") {
      malformed = true;
      continue;
    }
    items.push({
      id: typeof row.id === "number" ? row.id : null,
      exchange_code: row.exchange_code,
      exchange_name: typeof row.exchange_name === "string" ? row.exchange_name : row.exchange_code,
      market: row.market,
      country: typeof row.country === "string" ? row.country : "—",
      timezone: typeof row.timezone === "string" ? row.timezone : "—",
      currency: typeof row.currency === "string" ? row.currency : "—",
      supported_asset_classes: asStringArray(row.supported_asset_classes),
      is_active: typeof row.is_active === "boolean" ? row.is_active : true,
    });
  }
  return { items, malformed };
}

export function parseProvidersResponse(raw: unknown): { items: InstrumentProviderItem[]; malformed: boolean } {
  if (raw === undefined || raw === null) return { items: [], malformed: false };
  if (!Array.isArray(raw)) return { items: [], malformed: true };
  const items: InstrumentProviderItem[] = [];
  let malformed = false;
  for (const row of raw) {
    if (!isRecord(row) || typeof row.provider_code !== "string") {
      malformed = true;
      continue;
    }
    items.push({
      provider_code: row.provider_code,
      provider_name: typeof row.provider_name === "string" ? row.provider_name : row.provider_code,
      version: typeof row.version === "string" ? row.version : "—",
      supported_markets: asStringArray(row.supported_markets),
      supported_exchanges: asStringArray(row.supported_exchanges),
      supports_pagination: Boolean(row.supports_pagination),
      supports_incremental_discovery: Boolean(row.supports_incremental_discovery),
      is_enabled: Boolean(row.is_enabled),
    });
  }
  return { items, malformed };
}

export function parseEntitlementsResponse(raw: unknown): { items: EntitlementItem[]; malformed: boolean } {
  if (raw === undefined || raw === null) return { items: [], malformed: false };
  if (!isRecord(raw) || !Array.isArray(raw.items)) return { items: [], malformed: true };
  const items: EntitlementItem[] = [];
  let malformed = false;
  for (const row of raw.items) {
    if (!isRecord(row) || typeof row.provider_code !== "string") {
      malformed = true;
      continue;
    }
    items.push({
      ...(row as unknown as EntitlementItem),
      entitlement_name: typeof row.entitlement_name === "string" ? row.entitlement_name : row.provider_code,
      access_scope: typeof row.access_scope === "string" ? row.access_scope : "UNKNOWN",
      authorization_status: typeof row.authorization_status === "string" ? row.authorization_status : "UNVERIFIED",
      data_classification: typeof row.data_classification === "string" ? row.data_classification : "UNKNOWN",
      allowed_paper_trading: Boolean(row.allowed_paper_trading),
    });
  }
  return { items, malformed };
}

export function parseInstrumentsResponse(raw: unknown): {
  items: InstrumentItem[];
  total: number;
  page: number;
  page_size: number;
  malformed: boolean;
} {
  if (raw === undefined || raw === null) {
    return { items: [], total: 0, page: 1, page_size: 50, malformed: false };
  }
  if (!isRecord(raw) || !Array.isArray(raw.items)) {
    return { items: [], total: 0, page: 1, page_size: 50, malformed: true };
  }
  const items: InstrumentItem[] = [];
  let malformed = false;
  for (const row of raw.items) {
    if (!isRecord(row) || (row.id === undefined && row.symbol === undefined && row.canonical_symbol === undefined)) {
      malformed = true;
      continue;
    }
    items.push(row as unknown as InstrumentItem);
  }
  return {
    items,
    total: asFiniteNumber(raw.total, items.length),
    page: Math.max(1, asFiniteNumber(raw.page, 1)),
    page_size: Math.max(1, asFiniteNumber(raw.page_size, 50)),
    malformed,
  };
}

export function parseDiscoveryRunsResponse(raw: unknown): { items: DiscoveryRunItem[]; total: number; malformed: boolean } {
  if (raw === undefined || raw === null) return { items: [], total: 0, malformed: false };
  if (!isRecord(raw) || !Array.isArray(raw.items)) return { items: [], total: 0, malformed: true };
  const items: DiscoveryRunItem[] = [];
  let malformed = false;
  for (const row of raw.items) {
    if (!isRecord(row) || typeof row.provider_code !== "string" || typeof row.exchange_code !== "string") {
      malformed = true;
      continue;
    }
    items.push(row as unknown as DiscoveryRunItem);
  }
  return { items, total: asFiniteNumber(raw.total, items.length), malformed };
}

export function parseCoverageResponse(raw: unknown): {
  data: BacktestCoverageResponse | null;
  restricted?: boolean;
  malformed: boolean;
} {
  if (raw === undefined || raw === null) return { data: null, malformed: false };
  if (!isRecord(raw)) return { data: null, malformed: true };
  if (raw.restricted === true) return { data: null, restricted: true, malformed: false };
  const hasKnownKey =
    "shared_market_candles" in raw ||
    "personal_market_candles" in raw ||
    "genuine_historical_data_available" in raw;
  if (!hasKnownKey) return { data: null, malformed: true };
  return {
    data: {
      shared_market_candles: asFiniteNumber(raw.shared_market_candles, 0),
      personal_market_candles: asFiniteNumber(raw.personal_market_candles, 0),
      shared_flow_signals: asFiniteNumber(raw.shared_flow_signals, 0),
      genuine_historical_data_available: Boolean(raw.genuine_historical_data_available),
      note: typeof raw.note === "string" ? raw.note : "",
    },
    malformed: false,
  };
}

export function getInstrumentSymbol(item: InstrumentItem): string {
  return item.symbol || item.canonical_symbol || item.trading_symbol || "—";
}

export function getInstrumentExchangeCode(item: InstrumentItem): string {
  return item.exchange?.exchange_code || item.exchange_code || "—";
}

export function sortInstruments(
  items: InstrumentItem[],
  sortKey: "symbol" | "exchange" | "asset_class",
  sortDir: "asc" | "desc"
): InstrumentItem[] {
  const dir = sortDir === "asc" ? 1 : -1;
  return [...items].sort((a, b) => {
    const valA =
      sortKey === "symbol"
        ? getInstrumentSymbol(a)
        : sortKey === "exchange"
          ? getInstrumentExchangeCode(a)
          : a.asset_class || "";
    const valB =
      sortKey === "symbol"
        ? getInstrumentSymbol(b)
        : sortKey === "exchange"
          ? getInstrumentExchangeCode(b)
          : b.asset_class || "";
    return valA.localeCompare(valB) * dir;
  });
}

export interface IngestionStateInput {
  websocket?: ProviderWebSocketStatus | null;
  persistedCount?: number;
  endpointFailed?: boolean;
}

export function deriveIngestionState({
  websocket,
  persistedCount = 0,
  endpointFailed = false,
}: IngestionStateInput): IngestionDiagnosticState {
  if (endpointFailed) return "Failed";
  if (!websocket) return "Idle";

  const hasError = Boolean(websocket.last_error);
  const connected = Boolean(websocket.connected);
  const running = Boolean(websocket.running);
  const reconnects = websocket.reconnect_count ?? 0;
  const breakerOpen = Boolean(websocket.circuit_breaker_state && websocket.circuit_breaker_state !== "closed");
  const entitlementBlocked = websocket.entitlement_available === false;
  const eventCount = (websocket.buffered_messages ?? 0) + (websocket.messages_received ?? 0);
  const hasEventActivity = eventCount > 0 || Boolean(websocket.last_message_at || websocket.last_heartbeat_at);

  if (!connected && hasError) return "Failed";
  if (connected) {
    if (hasError || reconnects > 0 || breakerOpen || entitlementBlocked) return "Degraded";
    if (persistedCount > 0 && hasEventActivity) return "Persisting Events";
    if (hasEventActivity) return "Receiving Events";
    return "Connected";
  }
  if (running) return "Connecting";
  if (reconnects > 0 || Boolean(websocket.last_message_at || websocket.last_heartbeat_at || websocket.connected_at)) {
    return "Disconnected";
  }
  return "Idle";
}

export function ingestionStateTone(state: IngestionDiagnosticState): BadgeTone {
  switch (state) {
    case "Persisting Events":
    case "Receiving Events":
      return "positive";
    case "Connected":
      return "cyan";
    case "Connecting":
    case "Degraded":
      return "warning";
    case "Failed":
      return "negative";
    case "Disconnected":
    case "Idle":
    default:
      return "neutral";
  }
}

export interface IngestionDiagnosticRow {
  providerCode: string;
  providerName: string;
  scope: "TEAM" | "PERSONAL";
  enabled: boolean;
  healthy: boolean | null;
  state: IngestionDiagnosticState;
  wsRunning: boolean;
  wsConnected: boolean;
  streamsOrSubscriptions: number;
  bufferedOrReceived: number;
  duplicatesDropped: number;
  reconnectCount: number;
  persistedCandles: number;
  persistedOtherLabel: string;
  lastEventAt: string | null;
  lastPersistenceAt: string | null;
  lastError: string | null;
  note: string;
  restricted?: boolean;
}

export function buildIngestionDiagnosticRows(params: {
  binanceIngestion?: IngestionStatusResponse | null;
  binanceHealth?: BinanceHealthResponse | null;
  binanceError?: boolean;
  twelveDataIngestion?: TwelveDataIngestionResponse | null;
  twelveDataHealth?: TwelveDataHealthResponse | null;
  twelveDataError?: boolean;
  alpacaIngestion?: AlpacaIngestionResponse | null;
  alpacaHealth?: AlpacaHealthResponse | null;
  alpacaError?: boolean;
  upstoxStatus?: UpstoxStatusResponse | null;
  upstoxMarketData?: UpstoxMarketDataStatusResponse | null;
  upstoxError?: boolean;
}): IngestionDiagnosticRow[] {
  const {
    binanceIngestion,
    binanceHealth,
    binanceError,
    twelveDataIngestion,
    twelveDataHealth,
    twelveDataError,
    alpacaIngestion,
    alpacaHealth,
    alpacaError,
    upstoxStatus,
    upstoxMarketData,
    upstoxError,
  } = params;

  const tdSubs = twelveDataIngestion?.websocket?.subscribed_symbols?.length ?? 0;
  const alpacaSubObj = alpacaIngestion?.websocket?.subscriptions;
  const alpacaSubs: number = alpacaSubObj
    ? Object.values(alpacaSubObj).reduce<number>((acc, v) => acc + (Array.isArray(v) ? v.length : 0), 0)
    : 0;
  const upstoxSubObj = upstoxStatus?.websocket?.subscriptions;
  const upstoxSubs: number = upstoxSubObj
    ? Object.values(upstoxSubObj).reduce<number>((acc, v) => acc + (typeof v === "number" ? v : 0), 0)
    : 0;

  return [
    {
      providerCode: "binance_spot",
      providerName: "Binance Spot Public",
      scope: "TEAM",
      enabled: Boolean(binanceIngestion?.enabled ?? binanceHealth?.enabled),
      healthy: binanceHealth ? binanceHealth.healthy : null,
      state: deriveIngestionState({
        websocket: binanceIngestion?.websocket,
        persistedCount: binanceIngestion?.stored_candles_total ?? 0,
        endpointFailed: binanceError,
      }),
      wsRunning: Boolean(binanceIngestion?.websocket?.running),
      wsConnected: Boolean(binanceIngestion?.websocket?.connected),
      streamsOrSubscriptions: binanceIngestion?.websocket?.streams_count ?? 0,
      bufferedOrReceived: binanceIngestion?.websocket?.buffered_messages ?? 0,
      duplicatesDropped: binanceIngestion?.websocket?.dropped_duplicates ?? 0,
      reconnectCount: binanceIngestion?.websocket?.reconnect_count ?? 0,
      persistedCandles: binanceIngestion?.stored_candles_total ?? 0,
      persistedOtherLabel: `${binanceIngestion?.stored_trades_total ?? 0} trades`,
      lastEventAt: binanceIngestion?.websocket?.last_message_at ?? null,
      lastPersistenceAt: null,
      lastError: binanceIngestion?.websocket?.last_error ?? null,
      note: binanceHealth?.message ?? "No rate-limit or WS errors reported.",
    },
    {
      providerCode: "twelve_data",
      providerName: "Twelve Data Market Data",
      scope: "TEAM",
      enabled: Boolean(twelveDataIngestion?.enabled ?? twelveDataHealth?.enabled),
      healthy: twelveDataHealth ? twelveDataHealth.healthy : null,
      state: deriveIngestionState({
        websocket: twelveDataIngestion?.websocket,
        persistedCount: twelveDataIngestion?.stored_candles ?? 0,
        endpointFailed: twelveDataError,
      }),
      wsRunning: Boolean(twelveDataIngestion?.websocket?.running),
      wsConnected: Boolean(twelveDataIngestion?.websocket?.connected),
      streamsOrSubscriptions: tdSubs,
      bufferedOrReceived: twelveDataIngestion?.websocket?.buffered_messages ?? 0,
      duplicatesDropped: twelveDataIngestion?.websocket?.dropped_duplicates ?? 0,
      reconnectCount: twelveDataIngestion?.websocket?.reconnect_count ?? 0,
      persistedCandles: twelveDataIngestion?.stored_candles ?? 0,
      persistedOtherLabel: `Watchlist: ${(twelveDataIngestion?.watchlist ?? []).length}`,
      lastEventAt: twelveDataIngestion?.websocket?.last_message_at ?? null,
      lastPersistenceAt: null,
      lastError: twelveDataIngestion?.websocket?.last_error ?? null,
      note: twelveDataHealth?.message ?? twelveDataHealth?.entitlement?.coverage_limitations ?? "—",
    },
    {
      providerCode: "alpaca",
      providerName: "Alpaca Market Data (IEX)",
      scope: "TEAM",
      enabled: Boolean(alpacaIngestion?.enabled ?? alpacaHealth?.enabled),
      healthy: alpacaHealth ? alpacaHealth.healthy : null,
      state: deriveIngestionState({
        websocket: alpacaIngestion?.websocket,
        persistedCount: alpacaIngestion?.stored_candles ?? 0,
        endpointFailed: alpacaError,
      }),
      wsRunning: Boolean(alpacaIngestion?.websocket?.running),
      wsConnected: Boolean(alpacaIngestion?.websocket?.connected),
      streamsOrSubscriptions: alpacaSubs,
      bufferedOrReceived: alpacaIngestion?.websocket?.buffered_messages ?? 0,
      duplicatesDropped: alpacaIngestion?.websocket?.dropped_duplicates ?? 0,
      reconnectCount: alpacaIngestion?.websocket?.reconnect_count ?? 0,
      persistedCandles: alpacaIngestion?.stored_candles ?? 0,
      persistedOtherLabel: `${alpacaIngestion?.stored_quotes ?? 0} quotes`,
      lastEventAt: alpacaIngestion?.websocket?.last_message_at ?? null,
      lastPersistenceAt: null,
      lastError: alpacaIngestion?.websocket?.last_error ?? null,
      note: alpacaHealth?.message ?? alpacaHealth?.entitlement?.coverage_limitations ?? "—",
    },
    {
      providerCode: "upstox",
      providerName: "Upstox Personal Research",
      scope: "PERSONAL",
      enabled: Boolean(upstoxStatus?.enabled),
      healthy: upstoxStatus?.restricted ? null : Boolean(upstoxStatus?.websocket?.connected),
      state: upstoxStatus?.restricted
        ? "Idle"
        : deriveIngestionState({
            websocket: upstoxStatus?.websocket,
            persistedCount: upstoxMarketData?.personal_candles ?? 0,
            endpointFailed: upstoxError,
          }),
      wsRunning: Boolean(upstoxStatus?.websocket?.running),
      wsConnected: Boolean(upstoxStatus?.websocket?.connected),
      streamsOrSubscriptions: upstoxSubs,
      bufferedOrReceived: upstoxStatus?.websocket?.messages_received ?? 0,
      duplicatesDropped: upstoxStatus?.websocket?.duplicates_dropped ?? 0,
      reconnectCount: upstoxStatus?.websocket?.reconnect_count ?? 0,
      persistedCandles: upstoxMarketData?.personal_candles ?? 0,
      persistedOtherLabel: upstoxStatus?.restricted
        ? "Personal scope isolated (403)"
        : `${upstoxMarketData?.personal_quotes ?? 0} quotes`,
      lastEventAt: upstoxStatus?.websocket?.last_heartbeat_at ?? null,
      lastPersistenceAt: null,
      lastError: upstoxStatus?.websocket?.last_error ?? null,
      note: upstoxStatus?.restricted
        ? upstoxStatus.restriction_reason ?? "Restricted to owner personal mode on localhost."
        : upstoxStatus?.entitlement?.reason ?? "Personal research feed.",
      restricted: Boolean(upstoxStatus?.restricted),
    },
  ];
}

export interface ProviderOperationalRow {
  provider: InstrumentProviderItem;
  entitlement: EntitlementItem | null;
  configuredState: "Configured" | "Missing Credentials" | "Restricted (403)" | "Not Reported";
  enabledState: boolean;
  authorizationStatus: string;
  accessScope: string;
  dataClassification: string;
  connectedState: "Connected" | "Healthy (REST)" | "Disconnected" | "Restricted (403)" | "Not Exposed";
  receivingData: boolean;
  persistingVerifiedData: boolean;
  persistedCount: number | null;
  lastTelemetryAt: string | null;
  reason: string;
  diagnosticRow?: IngestionDiagnosticRow;
  rawTelemetry: Record<string, unknown>;
}

export function buildProviderOperationalRows(params: {
  providers: InstrumentProviderItem[];
  entitlementMap: Map<string, EntitlementItem>;
  diagnostics: IngestionDiagnosticRow[];
  binanceHealth?: BinanceHealthResponse | null;
  twelveDataHealth?: TwelveDataHealthResponse | null;
  alpacaHealth?: AlpacaHealthResponse | null;
  upstoxStatus?: UpstoxStatusResponse | null;
}): ProviderOperationalRow[] {
  const diagMap = new Map(params.diagnostics.map((d) => [d.providerCode, d]));

  return params.providers.map((p) => {
    const code = p.provider_code;
    const ent = params.entitlementMap.get(normalizeProviderKey(code)) ?? null;
    const diag = diagMap.get(code);

    let configuredState: ProviderOperationalRow["configuredState"] = "Not Reported";
    let connectedState: ProviderOperationalRow["connectedState"] = "Not Exposed";
    let lastTelemetryAt: string | null = ent?.reviewed_at ?? null;
    let reason = ent?.notes ?? "—";
    let rawTelemetry: Record<string, unknown> = { capability: p, entitlement: ent };

    if (code === "binance_spot") {
      configuredState = "Configured";
      connectedState = diag?.wsConnected
        ? "Connected"
        : params.binanceHealth?.healthy
          ? "Healthy (REST)"
          : "Disconnected";
      lastTelemetryAt = diag?.lastEventAt ?? ent?.reviewed_at ?? null;
      reason = params.binanceHealth?.message || ent?.notes || "Public Binance market data adapter.";
      rawTelemetry = { ...rawTelemetry, health: params.binanceHealth, ingestion: diag };
    } else if (code === "twelve_data") {
      const msg = params.twelveDataHealth?.message ?? "";
      configuredState = msg.toLowerCase().includes("api key") || msg.toLowerCase().includes("configured")
        ? "Missing Credentials"
        : "Configured";
      connectedState = diag?.wsConnected
        ? "Connected"
        : params.twelveDataHealth?.healthy
          ? "Healthy (REST)"
          : "Disconnected";
      lastTelemetryAt = diag?.lastEventAt ?? params.twelveDataHealth?.checked_at ?? ent?.reviewed_at ?? null;
      reason = [params.twelveDataHealth?.message, params.twelveDataHealth?.entitlement?.coverage_limitations, ent?.notes]
        .filter(Boolean)
        .join(" · ");
      rawTelemetry = { ...rawTelemetry, health: params.twelveDataHealth, ingestion: diag };
    } else if (code === "alpaca") {
      const msg = params.alpacaHealth?.message ?? "";
      configuredState = msg.toLowerCase().includes("credentials") || msg.toLowerCase().includes("configured")
        ? "Missing Credentials"
        : "Configured";
      connectedState = diag?.wsConnected
        ? "Connected"
        : params.alpacaHealth?.healthy
          ? "Healthy (REST)"
          : "Disconnected";
      lastTelemetryAt = diag?.lastEventAt ?? params.alpacaHealth?.checked_at ?? ent?.reviewed_at ?? null;
      reason = [params.alpacaHealth?.message, params.alpacaHealth?.entitlement?.coverage_limitations, ent?.notes]
        .filter(Boolean)
        .join(" · ");
      rawTelemetry = { ...rawTelemetry, health: params.alpacaHealth, ingestion: diag };
    } else if (code === "upstox") {
      if (params.upstoxStatus?.restricted) {
        configuredState = "Restricted (403)";
        connectedState = "Restricted (403)";
        reason = params.upstoxStatus.restriction_reason ?? "Personal mode / localhost owner access required.";
      } else {
        configuredState = params.upstoxStatus?.has_token ? "Configured" : "Missing Credentials";
        connectedState = diag?.wsConnected ? "Connected" : "Disconnected";
        lastTelemetryAt = diag?.lastEventAt ?? ent?.reviewed_at ?? null;
        reason = params.upstoxStatus?.entitlement?.reason ?? ent?.notes ?? "—";
      }
      rawTelemetry = { ...rawTelemetry, status: params.upstoxStatus, ingestion: diag };
    } else if (code === "nse_bse_public") {
      configuredState = "Configured";
      connectedState = "Not Exposed";
      reason = ent?.notes ?? "Disclosures adapter only (no dedicated REST health or OHLCV endpoint exposed).";
    }

    const receivingData = Boolean(
      diag && (diag.state === "Receiving Events" || diag.state === "Persisting Events" || diag.bufferedOrReceived > 0)
    );
    const persistedCount = diag ? (diag.restricted ? null : diag.persistedCandles) : null;
    const persistingVerifiedData = persistedCount !== null && persistedCount > 0;

    return {
      provider: p,
      entitlement: ent,
      configuredState,
      enabledState: p.is_enabled,
      authorizationStatus: ent?.authorization_status ?? "UNREGISTERED",
      accessScope: ent?.access_scope ?? "UNKNOWN",
      dataClassification: ent?.data_classification ?? "UNKNOWN",
      connectedState,
      receivingData,
      persistingVerifiedData,
      persistedCount,
      lastTelemetryAt,
      reason,
      diagnosticRow: diag,
      rawTelemetry,
    };
  });
}

export interface CoverageStageInput {
  instrumentCount: number;
  verifiedCandles: number;
  isPerExchangeVerified: boolean;
  ingestionActive: boolean;
  isStaleOrIncomplete: boolean;
}

export function deriveCoverageStage(input: CoverageStageInput): CoverageLifecycleStage {
  if (input.isStaleOrIncomplete) return "Stale or Incomplete Coverage";
  if (input.verifiedCandles > 0 && input.isPerExchangeVerified) return "Verified Historical Coverage";
  if (input.verifiedCandles > 0) return "Historical Data Available";
  if (input.ingestionActive) return "Data Ingestion Active";
  if (input.instrumentCount > 0) return "Instrument Registered";
  return "Registry Only";
}

export function coverageStageTone(stage: CoverageLifecycleStage): BadgeTone {
  switch (stage) {
    case "Verified Historical Coverage":
      return "positive";
    case "Historical Data Available":
      return "cyan";
    case "Data Ingestion Active":
    case "Instrument Registered":
      return "accent";
    case "Stale or Incomplete Coverage":
    case "Registry Only":
    default:
      return "warning";
  }
}

export interface ExchangeCoverageRow {
  exchange: ExchangeDefinition;
  mappedProviders: string[];
  instrumentCount: number | null;
  candleAttributionLabel: string;
  supportedTimeframesLabel: string;
  earliestCandleAt: string | null;
  latestCandleAt: string | null;
  lastDiscoveryAt: string | null;
  dataScopeLabel: string;
  stage: CoverageLifecycleStage;
}

export function buildExchangeCoverageRows(params: {
  exchanges: ExchangeDefinition[];
  providers: InstrumentProviderItem[];
  diagnostics: IngestionDiagnosticRow[];
  discoveryRuns: DiscoveryRunItem[];
  binanceIngestion?: IngestionStatusResponse | null;
  twelveDataIngestion?: TwelveDataIngestionResponse | null;
  alpacaIngestion?: AlpacaIngestionResponse | null;
  upstoxMarketData?: UpstoxMarketDataStatusResponse | null;
  globalCoverage: BacktestCoverageResponse | null;
  totalInstrumentsGlobal: number;
  exchangeInstrumentCounts: Record<string, number>;
}): ExchangeCoverageRow[] {
  const diagByProvider = new Map(params.diagnostics.map((d) => [d.providerCode, d]));

  return params.exchanges.map((ex) => {
    const code = ex.exchange_code;
    const mapped = params.providers.filter((p) => p.supported_exchanges.includes(code));
    const mappedCodes = mapped.map((p) => p.provider_code);

    const latestRun = params.discoveryRuns
      .filter((r) => r.exchange_code.toUpperCase() === code.toUpperCase())
      .sort((a, b) => new Date(b.started_at).getTime() - new Date(a.started_at).getTime())[0];

    const knownInstCount =
      code in params.exchangeInstrumentCounts
        ? params.exchangeInstrumentCounts[code]
        : params.totalInstrumentsGlobal === 0
          ? 0
          : null;

    // Only Binance has a 1:1 exchange-to-provider stored candle count from existing APIs.
    let verifiedCandles = 0;
    let isPerExchangeVerified = false;
    let candleAttributionLabel = "0 (Registry Only)";
    let supportedTimeframesLabel = "Not exposed by API";
    let dataScopeLabel = "TEAM (Shared)";

    if (code === "BINANCE" && params.binanceIngestion) {
      verifiedCandles = params.binanceIngestion.stored_candles_total ?? 0;
      isPerExchangeVerified = verifiedCandles > 0;
      candleAttributionLabel = verifiedCandles > 0 ? `${verifiedCandles.toLocaleString()} (binance_spot)` : "0 (0 Bars)";
      supportedTimeframesLabel =
        params.binanceIngestion.initial_timeframes?.length > 0
          ? params.binanceIngestion.initial_timeframes.join(", ")
          : "Not exposed by API";
    } else if (code === "NASDAQ" || code === "NYSE") {
      const alpacaCandles = params.alpacaIngestion?.stored_candles ?? 0;
      const tdCandles = params.twelveDataIngestion?.stored_candles ?? 0;
      const aggregateCandles = alpacaCandles + tdCandles;
      if (aggregateCandles > 0) {
        verifiedCandles = aggregateCandles;
        isPerExchangeVerified = false;
        candleAttributionLabel = `${aggregateCandles.toLocaleString()} provider-total (unattributed per exchange)`;
      }
    } else if (code === "NSE" || code === "BSE") {
      const tdCandles = code === "NSE" ? (params.twelveDataIngestion?.stored_candles ?? 0) : 0;
      const personalCandles = params.upstoxMarketData?.restricted ? 0 : (params.upstoxMarketData?.personal_candles ?? 0);
      if (params.upstoxMarketData?.restricted) {
        dataScopeLabel = "TEAM / PERSONAL (Isolated)";
      } else if (personalCandles > 0) {
        dataScopeLabel = "PERSONAL_RESTRICTED";
      }
      if (tdCandles > 0 || personalCandles > 0) {
        verifiedCandles = tdCandles + personalCandles;
        isPerExchangeVerified = false;
        candleAttributionLabel = `${verifiedCandles.toLocaleString()} provider-total (unattributed per exchange)`;
      }
    }

    // Fallback when global DB has candles not attributable to known exchange providers
    if (verifiedCandles === 0 && (params.globalCoverage?.shared_market_candles ?? 0) > 0 && mappedCodes.length > 0) {
      candleAttributionLabel = "Not exposed per exchange";
    }

    const activeIngestion = mappedCodes.some((pc) => {
      const d = diagByProvider.get(pc);
      return d && (d.state === "Connecting" || d.state === "Connected" || d.state === "Receiving Events" || d.state === "Persisting Events");
    });

    const hasDegradedOrFailedFeed = mappedCodes.some((pc) => {
      const d = diagByProvider.get(pc);
      return d && (d.state === "Degraded" || d.state === "Failed");
    });
    const hasFailedDiscovery = Boolean(
      latestRun && (latestRun.status === "PARTIAL_FAILURE" || latestRun.status === "FAILED")
    );
    const isStaleOrIncomplete =
      hasFailedDiscovery ||
      (hasDegradedOrFailedFeed && (verifiedCandles > 0 || (knownInstCount ?? 0) > 0));

    const stage = deriveCoverageStage({
      instrumentCount: knownInstCount ?? 0,
      verifiedCandles,
      isPerExchangeVerified,
      ingestionActive: activeIngestion || latestRun?.status === "RUNNING",
      isStaleOrIncomplete,
    });

    return {
      exchange: ex,
      mappedProviders: mappedCodes,
      instrumentCount: knownInstCount,
      candleAttributionLabel,
      supportedTimeframesLabel,
      earliestCandleAt: null,
      latestCandleAt: null,
      lastDiscoveryAt: latestRun?.completed_at ?? latestRun?.started_at ?? null,
      dataScopeLabel,
      stage,
    };
  });
}
