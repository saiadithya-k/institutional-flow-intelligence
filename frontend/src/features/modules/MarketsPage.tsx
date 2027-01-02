import { LivePrices } from "@/features/markets/LivePrices";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  CandlestickChart,
  ChevronLeft,
  ChevronRight,
  Database,
  Globe2,
  Info,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { useAuth } from "@/features/auth/AuthContext";
import {
  buildExchangeCoverageRows,
  buildIngestionDiagnosticRows,
  buildProviderOperationalRows,
  coverageStageTone,
  ExchangeCoverageRow,
  getInstrumentExchangeCode,
  getInstrumentSymbol,
  IngestionDiagnosticRow,
  ingestionStateTone,
  parseCoverageResponse,
  parseDiscoveryRunsResponse,
  parseEntitlementsResponse,
  parseExchangesResponse,
  parseInstrumentsResponse,
  parseMarketsResponse,
  parseProvidersResponse,
  ProviderOperationalRow,
  sortInstruments,
} from "@/features/modules/marketsHelpers";
import { formatLatencyMs, formatNumber, formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import {
  AlpacaHealthResponse,
  AlpacaIngestionResponse,
  ApiError,
  BinanceHealthResponse,
  ExchangeDefinition,
  IngestionStatusResponse,
  InstrumentItem,
  TwelveDataHealthResponse,
  TwelveDataIngestionResponse,
  UpstoxMarketDataStatusResponse,
  UpstoxStatusResponse,
} from "@/types/api";

function isForbiddenError(err: unknown): boolean {
  return err instanceof ApiError && err.status === 403;
}

function getErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.isNetworkError) return "Backend API is unreachable. Check server connectivity and retry.";
    return `${err.message} (HTTP ${err.status})`;
  }
  if (err instanceof Error) return err.message;
  return "Request failed.";
}

export const MarketsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const { hasPermission } = useAuth();
  const canReadBacktesting = hasPermission("backtesting.read");
  const initialSearch = searchParams.get("search") || "";

  const [selectedMarket, setSelectedMarket] = useState<string>("ALL");
  const [selectedExchange, setSelectedExchange] = useState<string>("ALL");
  const [selectedCurrency, setSelectedCurrency] = useState<string>("ALL");
  const [selectedTimezone, setSelectedTimezone] = useState<string>("ALL");
  const [selectedAssetClass, setSelectedAssetClass] = useState<string>("ALL");
  const [search, setSearch] = useState<string>(initialSearch);

  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(50);
  const [sortKey, setSortKey] = useState<"symbol" | "exchange" | "asset_class">("symbol");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const [tab, setTab] = useState<string>(initialSearch ? "instruments" : "registry");

  useEffect(() => {
    const q = searchParams.get("search");
    if (q) {
      setSearch(q);
      setTab("instruments");
      setPage(1);
    }
  }, [searchParams]);
  const [selectedInstrument, setSelectedInstrument] = useState<InstrumentItem | null>(null);
  const [selectedProviderRow, setSelectedProviderRow] = useState<ProviderOperationalRow | null>(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);

  const marketsQ = useQuery({
    queryKey: ["instruments-markets"],
    queryFn: ({ signal }) => apiRequest<unknown>("/instruments/markets", { signal }),
  });

  const exchangesQ = useQuery({
    queryKey: ["instruments-exchanges"],
    queryFn: ({ signal }) => apiRequest<unknown>("/instruments/exchanges", { signal }),
  });

  const instProvidersQ = useQuery({
    queryKey: ["instruments-providers"],
    queryFn: ({ signal }) => apiRequest<unknown>("/instruments/providers", { signal }),
  });

  const entitlementsQ = useQuery({
    queryKey: ["entitlements"],
    queryFn: ({ signal }) => apiRequest<unknown>("/entitlements", { signal }),
  });

  const discoveryRunsQ = useQuery({
    queryKey: ["instruments-discovery-runs"],
    queryFn: ({ signal }) => apiRequest<unknown>("/instruments/discovery-runs?page=1&page_size=50", { signal }),
  });

  const coverageQ = useQuery({
    queryKey: ["backtesting-coverage", canReadBacktesting],
    enabled: canReadBacktesting,
    queryFn: async ({ signal }) => {
      try {
        return await apiRequest<unknown>("/backtesting/instruments/coverage", { signal });
      } catch (err) {
        if (isForbiddenError(err)) return { restricted: true };
        throw err;
      }
    },
  });

  const binanceIngestionQ = useQuery({
    queryKey: ["market-data-ingestion-status"],
    queryFn: ({ signal }) => apiRequest<IngestionStatusResponse>("/market-data/ingestion/status", { signal }),
  });

  const binanceHealthQ = useQuery({
    queryKey: ["binance-health"],
    queryFn: ({ signal }) => apiRequest<BinanceHealthResponse>("/market-data/providers/binance/health", { signal }),
  });

  const tdHealthQ = useQuery({
    queryKey: ["twelve-data-health"],
    queryFn: ({ signal }) => apiRequest<TwelveDataHealthResponse>("/market-data/providers/twelve-data/health", { signal }),
  });

  const tdIngestionQ = useQuery({
    queryKey: ["twelve-data-ingestion"],
    queryFn: ({ signal }) => apiRequest<TwelveDataIngestionResponse>("/market-data/providers/twelve-data/ingestion", { signal }),
  });

  const alpacaHealthQ = useQuery({
    queryKey: ["alpaca-health"],
    queryFn: ({ signal }) => apiRequest<AlpacaHealthResponse>("/market-data/providers/alpaca/health", { signal }),
  });

  const alpacaIngestionQ = useQuery({
    queryKey: ["alpaca-ingestion"],
    queryFn: ({ signal }) => apiRequest<AlpacaIngestionResponse>("/market-data/providers/alpaca/ingestion", { signal }),
  });

  const upstoxStatusQ = useQuery({
    queryKey: ["upstox-status"],
    queryFn: async ({ signal }): Promise<UpstoxStatusResponse> => {
      try {
        return await apiRequest<UpstoxStatusResponse>("/upstox/status", { signal });
      } catch (err) {
        if (isForbiddenError(err)) {
          return {
            provider_code: "upstox",
            restricted: true,
            restriction_reason: "403 Forbidden — Restricted to owner personal access mode on localhost.",
          };
        }
        throw err;
      }
    },
  });

  const upstoxMarketDataQ = useQuery({
    queryKey: ["upstox-market-data-status"],
    queryFn: async ({ signal }): Promise<UpstoxMarketDataStatusResponse> => {
      try {
        return await apiRequest<UpstoxMarketDataStatusResponse>("/upstox/market-data/status", { signal });
      } catch (err) {
        if (isForbiddenError(err)) {
          return {
            provider_code: "upstox",
            restricted: true,
            restriction_reason: "403 Forbidden — Personal candle telemetry isolated from shared scope.",
          };
        }
        throw err;
      }
    },
  });

  const instrumentsQ = useQuery({
    queryKey: [
      "instruments-explorer",
      selectedMarket,
      selectedExchange,
      selectedCurrency,
      selectedAssetClass,
      search,
      page,
      pageSize,
    ],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams();
      params.set("page", String(page));
      params.set("page_size", String(pageSize));
      if (selectedMarket !== "ALL") params.set("market", selectedMarket);
      if (selectedExchange !== "ALL") params.set("exchange", selectedExchange);
      if (selectedAssetClass !== "ALL") params.set("asset_class", selectedAssetClass);
      if (selectedCurrency !== "ALL") params.set("currency", selectedCurrency);
      if (search.trim()) params.set("search", search.trim());
      return apiRequest<unknown>(`/instruments?${params.toString()}`, { signal });
    },
  });

  // Defensive parsing of all API responses
  const parsedMarkets = useMemo(() => parseMarketsResponse(marketsQ.data), [marketsQ.data]);
  const parsedExchanges = useMemo(() => parseExchangesResponse(exchangesQ.data), [exchangesQ.data]);
  const parsedProviders = useMemo(() => parseProvidersResponse(instProvidersQ.data), [instProvidersQ.data]);
  const parsedEntitlements = useMemo(() => parseEntitlementsResponse(entitlementsQ.data), [entitlementsQ.data]);
  const parsedDiscoveryRuns = useMemo(() => parseDiscoveryRunsResponse(discoveryRunsQ.data), [discoveryRunsQ.data]);
  const parsedCoverage = useMemo(() => parseCoverageResponse(coverageQ.data), [coverageQ.data]);
  const parsedInstruments = useMemo(() => parseInstrumentsResponse(instrumentsQ.data), [instrumentsQ.data]);

  const marketsList = parsedMarkets.items;
  const exchangesList = parsedExchanges.items;
  const providersList = parsedProviders.items;

  const malformedSources = useMemo(() => {
    const out: string[] = [];
    if (parsedMarkets.malformed) out.push("/instruments/markets");
    if (parsedExchanges.malformed) out.push("/instruments/exchanges");
    if (parsedProviders.malformed) out.push("/instruments/providers");
    if (parsedEntitlements.malformed) out.push("/entitlements");
    if (parsedInstruments.malformed) out.push("/instruments");
    if (parsedDiscoveryRuns.malformed) out.push("/instruments/discovery-runs");
    if (parsedCoverage.malformed) out.push("/backtesting/instruments/coverage");
    return out;
  }, [
    parsedMarkets.malformed,
    parsedExchanges.malformed,
    parsedProviders.malformed,
    parsedEntitlements.malformed,
    parsedInstruments.malformed,
    parsedDiscoveryRuns.malformed,
    parsedCoverage.malformed,
  ]);

  // Derived filter option sets
  const assetClasses = useMemo(() => {
    const s = new Set<string>();
    for (const m of marketsList) {
      for (const a of m.asset_classes) s.add(a);
    }
    for (const ex of exchangesList) {
      for (const a of ex.supported_asset_classes) s.add(a);
    }
    return ["ALL", ...Array.from(s)];
  }, [marketsList, exchangesList]);

  const currencies = useMemo(() => {
    const s = new Set<string>();
    for (const ex of exchangesList) {
      if (ex.currency && ex.currency !== "—") s.add(ex.currency);
    }
    return ["ALL", ...Array.from(s).sort()];
  }, [exchangesList]);

  const timezones = useMemo(() => {
    const s = new Set<string>();
    for (const ex of exchangesList) {
      if (ex.timezone && ex.timezone !== "—") s.add(ex.timezone);
    }
    return ["ALL", ...Array.from(s).sort()];
  }, [exchangesList]);

  // Compatible exchange options based on Market, Currency, Timezone, and Asset Class
  const compatibleExchanges = useMemo(() => {
    return exchangesList.filter((ex) => {
      if (selectedMarket !== "ALL" && ex.market !== selectedMarket) return false;
      if (selectedCurrency !== "ALL" && ex.currency !== selectedCurrency) return false;
      if (selectedTimezone !== "ALL" && ex.timezone !== selectedTimezone) return false;
      if (selectedAssetClass !== "ALL" && !ex.supported_asset_classes.includes(selectedAssetClass)) return false;
      return true;
    });
  }, [exchangesList, selectedMarket, selectedCurrency, selectedTimezone, selectedAssetClass]);

  // Prevent inconsistent filter state if selectedExchange is no longer compatible
  useEffect(() => {
    if (
      selectedExchange !== "ALL" &&
      exchangesList.length > 0 &&
      !compatibleExchanges.some((ex) => ex.exchange_code === selectedExchange)
    ) {
      setSelectedExchange("ALL");
    }
  }, [selectedExchange, compatibleExchanges, exchangesList.length]);

  // Filtered exchanges for Exchange Registry & Coverage tabs (honors all filters + search)
  const filteredExchanges = useMemo(() => {
    const q = search.trim().toLowerCase();
    return compatibleExchanges.filter((ex) => {
      if (selectedExchange !== "ALL" && ex.exchange_code !== selectedExchange) return false;
      if (!q) return true;
      return (
        ex.exchange_code.toLowerCase().includes(q) ||
        ex.exchange_name.toLowerCase().includes(q) ||
        ex.market.toLowerCase().includes(q) ||
        ex.currency.toLowerCase().includes(q) ||
        ex.timezone.toLowerCase().includes(q) ||
        ex.supported_asset_classes.some((ac) => ac.toLowerCase().includes(q))
      );
    });
  }, [compatibleExchanges, selectedExchange, search]);

  const entitlementMap = useMemo(() => {
    const m = new Map<string, (typeof parsedEntitlements.items)[number]>();
    for (const e of parsedEntitlements.items) {
      m.set(e.provider_code.toUpperCase(), e);
    }
    return m;
  }, [parsedEntitlements.items]);

  const diagnosticRows = useMemo(
    () =>
      buildIngestionDiagnosticRows({
        binanceIngestion: binanceIngestionQ.data,
        binanceHealth: binanceHealthQ.data,
        binanceError: binanceIngestionQ.isError || binanceHealthQ.isError,
        twelveDataIngestion: tdIngestionQ.data,
        twelveDataHealth: tdHealthQ.data,
        twelveDataError: tdIngestionQ.isError || tdHealthQ.isError,
        alpacaIngestion: alpacaIngestionQ.data,
        alpacaHealth: alpacaHealthQ.data,
        alpacaError: alpacaIngestionQ.isError || alpacaHealthQ.isError,
        upstoxStatus: upstoxStatusQ.data,
        upstoxMarketData: upstoxMarketDataQ.data,
        upstoxError: upstoxStatusQ.isError || upstoxMarketDataQ.isError,
      }),
    [
      binanceIngestionQ.data,
      binanceIngestionQ.isError,
      binanceHealthQ.data,
      binanceHealthQ.isError,
      tdIngestionQ.data,
      tdIngestionQ.isError,
      tdHealthQ.data,
      tdHealthQ.isError,
      alpacaIngestionQ.data,
      alpacaIngestionQ.isError,
      alpacaHealthQ.data,
      alpacaHealthQ.isError,
      upstoxStatusQ.data,
      upstoxStatusQ.isError,
      upstoxMarketDataQ.data,
      upstoxMarketDataQ.isError,
    ]
  );

  const providerOperationalRows = useMemo(
    () =>
      buildProviderOperationalRows({
        providers: providersList,
        entitlementMap,
        diagnostics: diagnosticRows,
        binanceHealth: binanceHealthQ.data,
        twelveDataHealth: tdHealthQ.data,
        alpacaHealth: alpacaHealthQ.data,
        upstoxStatus: upstoxStatusQ.data,
      }),
    [providersList, entitlementMap, diagnosticRows, binanceHealthQ.data, tdHealthQ.data, alpacaHealthQ.data, upstoxStatusQ.data]
  );

  const exchangeInstrumentCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    if (selectedMarket === "ALL" && selectedExchange === "ALL" && selectedAssetClass === "ALL" && selectedCurrency === "ALL" && !search.trim()) {
      for (const item of parsedInstruments.items) {
        const code = getInstrumentExchangeCode(item);
        if (code !== "—") counts[code] = (counts[code] ?? 0) + 1;
      }
    }
    return counts;
  }, [parsedInstruments.items, selectedMarket, selectedExchange, selectedAssetClass, selectedCurrency, search]);

  const exchangeCoverageRows = useMemo(
    () =>
      buildExchangeCoverageRows({
        exchanges: filteredExchanges,
        providers: providersList,
        diagnostics: diagnosticRows,
        discoveryRuns: parsedDiscoveryRuns.items,
        binanceIngestion: binanceIngestionQ.data,
        twelveDataIngestion: tdIngestionQ.data,
        alpacaIngestion: alpacaIngestionQ.data,
        upstoxMarketData: upstoxMarketDataQ.data,
        globalCoverage: parsedCoverage.data,
        totalInstrumentsGlobal: parsedInstruments.total,
        exchangeInstrumentCounts,
      }),
    [
      filteredExchanges,
      providersList,
      diagnosticRows,
      parsedDiscoveryRuns.items,
      binanceIngestionQ.data,
      tdIngestionQ.data,
      alpacaIngestionQ.data,
      upstoxMarketDataQ.data,
      parsedCoverage.data,
      parsedInstruments.total,
      exchangeInstrumentCounts,
    ]
  );

  const coverageByExchange = useMemo(
    () => new Map(exchangeCoverageRows.map((row) => [row.exchange.exchange_code, row])),
    [exchangeCoverageRows]
  );

  const sortedInstruments = useMemo(
    () => sortInstruments(parsedInstruments.items, sortKey, sortDir),
    [parsedInstruments.items, sortKey, sortDir]
  );

  const sharedCandles = parsedCoverage.data?.shared_market_candles ?? 0;
  const personalCandles = parsedCoverage.data?.personal_market_candles ?? 0;
  const totalCandles = sharedCandles + personalCandles;
  const totalPages = Math.max(1, Math.ceil((parsedInstruments.total || 0) / pageSize));

  const anyRefreshing =
    marketsQ.isFetching ||
    exchangesQ.isFetching ||
    instProvidersQ.isFetching ||
    entitlementsQ.isFetching ||
    instrumentsQ.isFetching ||
    coverageQ.isFetching ||
    binanceIngestionQ.isFetching;

  const handleRefreshAll = useCallback(async () => {
    await Promise.all([
      marketsQ.refetch(),
      exchangesQ.refetch(),
      instProvidersQ.refetch(),
      entitlementsQ.refetch(),
      discoveryRunsQ.refetch(),
      instrumentsQ.refetch(),
      canReadBacktesting ? coverageQ.refetch() : Promise.resolve(),
      binanceIngestionQ.refetch(),
      binanceHealthQ.refetch(),
      tdHealthQ.refetch(),
      tdIngestionQ.refetch(),
      alpacaHealthQ.refetch(),
      alpacaIngestionQ.refetch(),
      upstoxStatusQ.refetch(),
      upstoxMarketDataQ.refetch(),
    ]);
    setLastRefreshedAt(new Date().toISOString());
  }, [
    marketsQ,
    exchangesQ,
    instProvidersQ,
    entitlementsQ,
    discoveryRunsQ,
    instrumentsQ,
    canReadBacktesting,
    coverageQ,
    binanceIngestionQ,
    binanceHealthQ,
    tdHealthQ,
    tdIngestionQ,
    alpacaHealthQ,
    alpacaIngestionQ,
    upstoxStatusQ,
    upstoxMarketDataQ,
  ]);

  const handleResetFilters = useCallback(() => {
    setSelectedMarket("ALL");
    setSelectedExchange("ALL");
    setSelectedCurrency("ALL");
    setSelectedTimezone("ALL");
    setSelectedAssetClass("ALL");
    setSearch("");
    setPage(1);
  }, []);

  const hasActiveFilters =
    selectedMarket !== "ALL" ||
    selectedExchange !== "ALL" ||
    selectedCurrency !== "ALL" ||
    selectedTimezone !== "ALL" ||
    selectedAssetClass !== "ALL" ||
    search.trim().length > 0;

  const handleInstrumentSort = useCallback(
    (key: string) => {
      if (key !== "symbol" && key !== "exchange" && key !== "asset_class") return;
      if (sortKey === key) {
        setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
      } else {
        setSortKey(key);
        setSortDir("asc");
      }
    },
    [sortKey]
  );

  // Table columns
  const exchangeCols: ColumnDef<ExchangeDefinition>[] = [
    { key: "code", header: "Exchange", render: (r) => <span className="font-mono font-semibold text-[#f19b65]">{r.exchange_code}</span> },
    { key: "name", header: "Venue Name", render: (r) => <span>{r.exchange_name}</span> },
    { key: "market", header: "Market", render: (r) => <Badge tone="neutral">{r.market}</Badge> },
    { key: "tz", header: "Timezone", render: (r) => <span className="font-mono text-[#9c948c]">{r.timezone}</span> },
    { key: "ccy", header: "Currency", render: (r) => <span className="font-mono">{r.currency}</span> },
    { key: "assets", header: "Asset Classes", render: (r) => <span className="text-[11px] text-[#9c948c]">{r.supported_asset_classes.join(", ")}</span> },
    {
      key: "verified",
      header: "Operational Feed",
      align: "right",
      render: (r) => {
        const cov = coverageByExchange.get(r.exchange_code);
        const stage = cov?.stage ?? "Registry Only";
        if (stage === "Verified Historical Coverage") {
          return <Badge tone="positive">Verified Coverage</Badge>;
        }
        if (stage === "Historical Data Available") {
          return <Badge tone="cyan">Historical Available</Badge>;
        }
        if (stage === "Data Ingestion Active") {
          return <Badge tone="accent">Ingestion Active</Badge>;
        }
        if (stage === "Instrument Registered") {
          return <Badge tone="accent">Instruments Registered</Badge>;
        }
        if (stage === "Stale or Incomplete Coverage") {
          return <Badge tone="warning">Stale / Incomplete</Badge>;
        }
        return <Badge tone="warning">Registry Only (0 Bars)</Badge>;
      },
    },
  ];

  const instCols: ColumnDef<InstrumentItem>[] = [
    {
      key: "symbol",
      header: "Symbol",
      sortable: true,
      render: (r) => (
        <div>
          <span className="font-mono font-semibold text-[#f19b65]">{getInstrumentSymbol(r)}</span>
          {r.name && <p className="text-[11px] text-[#8c857e] truncate max-w-[180px]">{r.name}</p>}
        </div>
      ),
    },
    {
      key: "exchange",
      header: "Exchange",
      sortable: true,
      render: (r) => <span className="font-mono">{getInstrumentExchangeCode(r)}</span>,
    },
    { key: "market", header: "Market", render: (r) => <span>{r.market}</span> },
    { key: "asset_class", header: "Asset Class", sortable: true, render: (r) => <Badge tone="neutral">{r.asset_class}</Badge> },
    { key: "currency", header: "Currency", render: (r) => <span className="font-mono text-[#9c948c]">{r.currency ?? "—"}</span> },
    {
      key: "status",
      header: "Status",
      align: "right",
      render: (r) => (
        <Badge tone={r.status === "ACTIVE" || r.is_active ? "positive" : "neutral"}>
          {r.status ?? (r.is_active ? "ACTIVE" : "UNKNOWN")}
        </Badge>
      ),
    },
  ];

  const providerCols: ColumnDef<ProviderOperationalRow>[] = [
    {
      key: "code",
      header: "Provider",
      render: (r) => (
        <div>
          <span className="font-mono font-semibold text-[#f19b65]">{r.provider.provider_code}</span>
          <p className="text-[11px] text-[#8c857e]">{r.provider.provider_name}</p>
        </div>
      ),
    },
    {
      key: "scope_ex",
      header: "Markets / Exchanges",
      render: (r) => (
        <div className="space-y-0.5">
          <p className="text-[11px] text-[#d6cfc7]">{r.provider.supported_exchanges.join(", ") || "—"}</p>
          <p className="text-[10px] text-[#7d766f]">{r.provider.supported_markets.join(", ") || "—"}</p>
        </div>
      ),
    },
    {
      key: "configured",
      header: "Configured / Enabled",
      render: (r) => (
        <div className="flex flex-wrap gap-1">
          <Badge tone={r.configuredState === "Configured" ? "cyan" : r.configuredState === "Restricted (403)" ? "warning" : "negative"}>
            {r.configuredState}
          </Badge>
          <Badge tone={r.enabledState ? "positive" : "neutral"}>{r.enabledState ? "Enabled" : "Disabled"}</Badge>
        </div>
      ),
    },
    {
      key: "entitlement",
      header: "Authorized & Scope",
      render: (r) => (
        <div className="flex flex-wrap gap-1">
          <Badge tone={r.authorizationStatus === "APPROVED" ? "positive" : r.authorizationStatus === "PENDING" ? "warning" : "neutral"}>
            {r.authorizationStatus}
          </Badge>
          <Badge tone={r.accessScope === "PERSONAL" ? "warning" : "neutral"}>{r.accessScope}</Badge>
        </div>
      ),
    },
    {
      key: "live",
      header: "Connected / Receiving",
      render: (r) => (
        <div className="flex flex-wrap gap-1">
          <Badge
            tone={
              r.connectedState === "Connected" || r.connectedState === "Healthy (REST)"
                ? "cyan"
                : r.connectedState === "Restricted (403)"
                  ? "warning"
                  : "neutral"
            }
          >
            {r.connectedState}
          </Badge>
          <Badge tone={r.receivingData ? "positive" : "neutral"}>{r.receivingData ? "Receiving" : "Idle"}</Badge>
        </div>
      ),
    },
    {
      key: "persisting",
      header: "Persisting Data",
      render: (r) => (
        <Badge tone={r.persistingVerifiedData ? "positive" : "warning"}>
          {r.persistedCount === null ? "Not Exposed" : r.persistingVerifiedData ? `Yes (${formatNumber(r.persistedCount)})` : "0 Bars"}
        </Badge>
      ),
    },
    {
      key: "reason",
      header: "Last Telemetry / Access Note",
      render: (r) => (
        <div className="max-w-[260px]">
          <p className="text-[11px] text-[#9c948c] truncate" title={r.reason}>
            {r.reason}
          </p>
          <p className="text-[10px] font-mono text-[#7d766f]">{formatTimestamp(r.lastTelemetryAt)}</p>
        </div>
      ),
    },
  ];

  const coverageCols: ColumnDef<ExchangeCoverageRow>[] = [
    {
      key: "exchange",
      header: "Exchange",
      render: (r) => (
        <div>
          <span className="font-mono font-semibold text-[#f19b65]">{r.exchange.exchange_code}</span>
          <p className="text-[10px] text-[#8c857e]">{r.exchange.market}</p>
        </div>
      ),
    },
    {
      key: "assets",
      header: "Asset Classes",
      render: (r) => <span className="text-[11px] text-[#9c948c]">{r.exchange.supported_asset_classes.join(", ")}</span>,
    },
    {
      key: "instruments",
      header: "Instruments",
      align: "right",
      render: (r) => <span className="font-mono">{r.instrumentCount === null ? "Not exposed" : formatNumber(r.instrumentCount)}</span>,
    },
    {
      key: "candles",
      header: "Verified Candles",
      render: (r) => <span className="text-[11px] font-mono text-[#d6cfc7]">{r.candleAttributionLabel}</span>,
    },
    {
      key: "timeframes",
      header: "Timeframes",
      render: (r) => <span className="text-[11px] font-mono text-[#9c948c]">{r.supportedTimeframesLabel}</span>,
    },
    {
      key: "window",
      header: "Earliest / Latest Candle",
      render: (r) => (
        <span className="text-[11px] text-[#7d766f]">
          {r.earliestCandleAt || r.latestCandleAt
            ? `${formatTimestamp(r.earliestCandleAt)} → ${formatTimestamp(r.latestCandleAt)}`
            : "Not exposed by API"}
        </span>
      ),
    },
    {
      key: "discovery",
      header: "Last Discovery",
      render: (r) => <span className="text-[11px] font-mono text-[#9c948c]">{formatTimestamp(r.lastDiscoveryAt)}</span>,
    },
    {
      key: "scope",
      header: "Scope",
      render: (r) => <Badge tone={r.dataScopeLabel.includes("PERSONAL") ? "warning" : "neutral"}>{r.dataScopeLabel}</Badge>,
    },
    {
      key: "stage",
      header: "Coverage Stage",
      align: "right",
      render: (r) => <Badge tone={coverageStageTone(r.stage)}>{r.stage}</Badge>,
    },
  ];

  const diagnosticCols: ColumnDef<IngestionDiagnosticRow>[] = [
    {
      key: "provider",
      header: "Provider",
      render: (r) => (
        <div>
          <span className="font-mono font-semibold text-[#f19b65]">{r.providerCode}</span>
          <p className="text-[10px] text-[#8c857e]">{r.providerName}</p>
        </div>
      ),
    },
    {
      key: "scope",
      header: "Scope",
      render: (r) => <Badge tone={r.scope === "PERSONAL" ? "warning" : "neutral"}>{r.scope}</Badge>,
    },
    {
      key: "state",
      header: "Diagnostic State",
      render: (r) => <Badge tone={ingestionStateTone(r.state)}>{r.state}</Badge>,
    },
    {
      key: "ws",
      header: "WebSocket",
      render: (r) => (
        <span className="text-[11px] font-mono text-[#9c948c]">
          {r.restricted
            ? "Isolated (403)"
            : `run:${r.wsRunning ? "Y" : "N"} · conn:${r.wsConnected ? "Y" : "N"} · subs:${r.streamsOrSubscriptions}`}
        </span>
      ),
    },
    {
      key: "events",
      header: "Buffered / Recv",
      align: "right",
      render: (r) => (
        <span className="font-mono">
          {formatNumber(r.bufferedOrReceived)} <span className="text-[#7d766f]">(dup {formatNumber(r.duplicatesDropped)})</span>
        </span>
      ),
    },
    {
      key: "reconnects",
      header: "Reconnects",
      align: "right",
      render: (r) => <span className="font-mono">{formatNumber(r.reconnectCount)}</span>,
    },
    {
      key: "persisted",
      header: "Persisted Candles",
      align: "right",
      render: (r) => (
        <div className="text-right">
          <span className="font-mono font-semibold text-[#f5f2ef]">{r.restricted ? "Restricted" : formatNumber(r.persistedCandles)}</span>
          <p className="text-[10px] text-[#7d766f]">{r.persistedOtherLabel}</p>
        </div>
      ),
    },
    {
      key: "lastEvent",
      header: "Last Event / Persist",
      render: (r) => (
        <div className="text-[10px] font-mono text-[#9c948c]">
          <p>Evt: {formatTimestamp(r.lastEventAt)}</p>
          <p className="text-[#7d766f]">DB: {r.lastPersistenceAt ? formatTimestamp(r.lastPersistenceAt) : "Not exposed"}</p>
        </div>
      ),
    },
    {
      key: "note",
      header: "Status / Error",
      render: (r) => (
        <p className="text-[11px] text-[#9c948c] max-w-[240px] truncate" title={r.lastError || r.note}>
          {r.lastError ? <span className="text-[#f26b6b]">{r.lastError}</span> : r.note}
        </p>
      ),
    },
  ];

  const coverageRestricted = !canReadBacktesting || Boolean(parsedCoverage.restricted);
  const registryError = marketsQ.isError || exchangesQ.isError || instProvidersQ.isError || entitlementsQ.isError;
  const globalStatusBadge = coverageRestricted
    ? { tone: "warning" as const, text: "Coverage Restricted (RBAC)" }
    : parsedCoverage.data?.genuine_historical_data_available
      ? { tone: "positive" as const, text: "Live Data Verified" }
      : { tone: "warning" as const, text: "Registry Loaded · 0 History" };

  return (
    <div className="space-y-5 min-w-0 max-w-full">
      <SectionHeader
        title="Markets, Exchanges & Data Coverage"
        subtitle="Separates static exchange metadata from verified provider ingestion, entitlement scope & historical candle counts"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={handleRefreshAll}
              disabled={anyRefreshing}
              aria-label="Refresh market data"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${anyRefreshing ? "animate-spin" : ""}`} />
              <span>Refresh</span>
            </Button>
            <Badge tone={globalStatusBadge.tone}>{globalStatusBadge.text}</Badge>
          </div>
        }
      />

      <LivePrices />

      {registryError && (
        <div className="space-y-2">
          <ErrorState
            isUnavailable={marketsQ.error instanceof ApiError && marketsQ.error.isNetworkError}
            message={getErrorMessage(marketsQ.error || exchangesQ.error || instProvidersQ.error || entitlementsQ.error)}
          />
          <div className="flex justify-end">
            <Button variant="secondary" size="sm" onClick={handleRefreshAll}>
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Retry Registry Queries</span>
            </Button>
          </div>
        </div>
      )}

      {malformedSources.length > 0 && (
        <div className="rounded-xl border border-[#fbbf24]/30 bg-[#fbbf24]/10 px-4 py-2.5 flex items-start gap-2.5 text-xs text-[#fde68a]">
          <ShieldAlert className="w-4 h-4 text-[#fbbf24] shrink-0 mt-0.5" />
          <span>
            Unexpected or malformed API payload received from: <strong>{malformedSources.join(", ")}</strong>. Invalid entries were omitted without fabricating records.
          </span>
        </div>
      )}

      <div className="rounded-xl border border-white/[0.08] bg-[#141210] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#b5ada5] min-w-0">
        <div className="flex items-start gap-2.5 min-w-0 flex-1">
          <Info className="w-4 h-4 text-[#2dd4bf] shrink-0 mt-0.5" />
          <span className="min-w-0 break-words">
            Exchanges in the static registry are never reported as verified until live discovery and TimescaleDB historical ingestion populate canonical instruments and persisted candles.
          </span>
        </div>
        {lastRefreshedAt && (
          <span className="text-[11px] font-mono text-[#7d766f]">Refreshed: {formatTimestamp(lastRefreshedAt)}</span>
        )}
      </div>

      {/* 4 Compact KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard
          label="Supported Markets"
          value={marketsList.length}
          subtext={marketsList.map((m) => m.market).join(" · ") || "—"}
          icon={<Globe2 className="w-4 h-4" />}
          loading={marketsQ.isLoading}
        />
        <MetricCard
          label="Exchange Registry"
          value={filteredExchanges.length}
          subtext={`${exchangesList.length} total configured`}
          tone="accent"
          loading={exchangesQ.isLoading}
        />
        <MetricCard
          label="Persisted Instruments"
          value={formatNumber(parsedInstruments.total)}
          numericValue={parsedInstruments.total}
          subtext={parsedInstruments.total === 0 ? "0 rows synced from discovery" : `${formatNumber(parsedInstruments.items.length)} on current page`}
          tone={parsedInstruments.total > 0 ? "positive" : "warning"}
          icon={<CandlestickChart className="w-4 h-4" />}
          loading={instrumentsQ.isLoading}
        />
        <MetricCard
          label="Genuine DB Candles"
          value={coverageRestricted ? "Restricted" : formatNumber(totalCandles)}
          subtext={
            coverageRestricted
              ? "Requires backtesting.read permission"
              : `Shared: ${formatNumber(sharedCandles)} · Personal: ${formatNumber(personalCandles)}`
          }
          tone={totalCandles > 0 ? "cyan" : "warning"}
          icon={<Database className="w-4 h-4" />}
          loading={coverageQ.isLoading}
        />
      </div>

      {/* Filters Toolbar */}
      <div className="terminal-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by market">
            {["ALL", ...marketsList.map((m) => m.market)].map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => {
                  setSelectedMarket(m);
                  setSelectedExchange("ALL");
                  setPage(1);
                }}
                className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
                  selectedMarket === m ? "bg-[#e07b42] text-white" : "bg-white/[0.04] text-[#9c948c] hover:text-white"
                }`}
              >
                {m}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <select
              aria-label="Filter by exchange"
              value={selectedExchange}
              onChange={(e) => {
                setSelectedExchange(e.target.value);
                setPage(1);
              }}
              className="h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] max-w-full"
            >
              <option value="ALL">All Exchanges ({compatibleExchanges.length})</option>
              {compatibleExchanges.map((ex) => (
                <option key={ex.exchange_code} value={ex.exchange_code}>
                  {ex.exchange_code}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by currency"
              value={selectedCurrency}
              onChange={(e) => {
                setSelectedCurrency(e.target.value);
                setPage(1);
              }}
              className="h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] max-w-full"
            >
              {currencies.map((ccy) => (
                <option key={ccy} value={ccy}>
                  {ccy === "ALL" ? "All Currencies" : ccy}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by timezone"
              value={selectedTimezone}
              onChange={(e) => {
                setSelectedTimezone(e.target.value);
                setPage(1);
              }}
              className="h-8 px-2.5 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] max-w-full"
            >
              {timezones.map((tz) => (
                <option key={tz} value={tz}>
                  {tz === "ALL" ? "All Timezones" : tz}
                </option>
              ))}
            </select>

            <div className="relative w-full sm:w-auto">
              <Search className="w-3.5 h-3.5 text-[#857e76] absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                aria-label="Search symbol or exchange"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                placeholder="Search symbol..."
                className="h-8 w-full sm:w-44 pl-8 pr-3 rounded-lg bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef] placeholder:text-[#7d766f] focus:outline-none focus:border-[#e07b42]"
              />
            </div>

            {hasActiveFilters && (
              <Button variant="ghost" size="sm" onClick={handleResetFilters} aria-label="Reset filters">
                Reset
              </Button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-white/[0.05]">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-[#7d766f] mr-1">Asset Class:</span>
          {assetClasses.map((ac) => (
            <button
              key={ac}
              type="button"
              onClick={() => {
                setSelectedAssetClass(ac);
                setPage(1);
              }}
              className={`px-2.5 py-0.5 rounded text-[11px] font-mono transition-colors ${
                selectedAssetClass === ac ? "bg-[#2dd4bf]/20 text-[#2dd4bf] border border-[#2dd4bf]/35" : "bg-white/[0.03] text-[#8c857e] hover:text-white"
              }`}
            >
              {ac}
            </button>
          ))}
        </div>
      </div>

      <Tabs
        activeTab={tab}
        onChange={setTab}
        tabs={[
          { id: "registry", label: "Exchange Registry", count: filteredExchanges.length },
          { id: "instruments", label: "Instrument Explorer", count: parsedInstruments.total },
          { id: "providers", label: "Provider Adapters & Entitlements", count: providersList.length },
          { id: "coverage", label: "Historical Data Coverage", count: exchangeCoverageRows.length },
          { id: "ingestion", label: "Ingestion & WebSocket", count: diagnosticRows.length },
        ]}
      />

      {tab === "registry" && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#8c857e] px-1">
            <span>
              Showing <strong className="text-[#f5f2ef]">{filteredExchanges.length}</strong> of{" "}
              <strong className="text-[#f5f2ef]">{exchangesList.length}</strong> configured exchanges
            </span>
            <span>Static registry entries are never reported as operationally verified without persisted bars</span>
          </div>
          <DataTable
            columns={exchangeCols}
            rows={filteredExchanges}
            rowKey={(r) => r.exchange_code}
            loading={exchangesQ.isLoading}
            emptyTitle="No Matching Exchanges"
            emptyDescription="No configured exchanges match the active market, currency, timezone, asset-class, or search filters."
          />
        </div>
      )}

      {tab === "instruments" && (
        <div className="space-y-3">
          {instrumentsQ.isError && (
            <div className="space-y-2">
              <ErrorState
                isUnavailable={instrumentsQ.error instanceof ApiError && instrumentsQ.error.isNetworkError}
                title="Instrument Explorer Query Failed"
                message={getErrorMessage(instrumentsQ.error)}
              />
              <div className="flex justify-end">
                <Button variant="secondary" size="sm" onClick={() => instrumentsQ.refetch()}>
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Retry Instruments</span>
                </Button>
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#8c857e] px-1">
            <span>
              Total matching instruments: <strong className="text-[#f5f2ef]">{formatNumber(parsedInstruments.total)}</strong>
              {parsedInstruments.total > pageSize && (
                <span className="ml-2 text-[#7d766f]">(Table column sorting applies to current page; backend orders by ID)</span>
              )}
            </span>
            <div className="flex items-center gap-2">
              <label htmlFor="inst-page-size" className="text-[11px]">
                Rows/page:
              </label>
              <select
                id="inst-page-size"
                aria-label="Instruments per page"
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
                className="h-7 px-2 rounded bg-[#0d0c0a] border border-white/[0.09] text-xs text-[#f5f2ef]"
              >
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </div>
          </div>

          <DataTable
            columns={instCols}
            rows={sortedInstruments}
            rowKey={(r, i) => String(r.id ?? `${getInstrumentSymbol(r)}-${i}`)}
            loading={instrumentsQ.isLoading}
            sortKey={sortKey}
            sortDir={sortDir}
            onSort={handleInstrumentSort}
            onRowClick={setSelectedInstrument}
            selectedKey={selectedInstrument ? String(selectedInstrument.id) : undefined}
            emptyKind="zero"
            emptyTitle="0 Persisted Canonical Instruments"
            emptyDescription={`Database total = ${parsedInstruments.total}. No market discovery run has populated instruments for ${selectedMarket} / ${selectedExchange} / ${selectedAssetClass} yet.`}
          />

          {parsedInstruments.total > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 px-1 text-xs text-[#8c857e]">
              <span>
                Page <strong className="text-[#f5f2ef]">{page}</strong> of <strong className="text-[#f5f2ef]">{totalPages}</strong> (
                {formatNumber(sortedInstruments.length)} shown of {formatNumber(parsedInstruments.total)})
              </span>
              <div className="flex items-center gap-1.5">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={page <= 1 || instrumentsQ.isFetching}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  aria-label="Previous instruments page"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  <span>Previous</span>
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={page >= totalPages || instrumentsQ.isFetching}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  aria-label="Next instruments page"
                >
                  <span>Next</span>
                  <ChevronRight className="w-3.5 h-3.5" />
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "providers" && (
        <div className="space-y-3">
          <div className="rounded-xl border border-white/[0.08] bg-[#141210] px-4 py-2.5 text-xs text-[#b5ada5] flex flex-wrap items-center justify-between gap-2">
            <span>
              Operational states are evaluated independently: <strong>Configured</strong>, <strong>Enabled</strong>, <strong>Authorized</strong>,{" "}
              <strong>Connected</strong>, <strong>Receiving</strong>, and <strong>Persisting Verified Data</strong>. An approved entitlement does not guarantee a live feed.
            </span>
            <span className="text-[11px] text-[#7d766f]">Asset classes per adapter: Not exposed by /instruments/providers</span>
          </div>

          <DataTable
            columns={providerCols}
            rows={providerOperationalRows}
            rowKey={(r) => r.provider.provider_code}
            loading={instProvidersQ.isLoading || entitlementsQ.isLoading}
            onRowClick={setSelectedProviderRow}
            selectedKey={selectedProviderRow?.provider.provider_code}
            emptyTitle="No Providers Registered"
            emptyDescription="GET /instruments/providers returned 0 adapters."
          />
        </div>
      )}

      {tab === "coverage" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="terminal-panel p-4 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">Shared TEAM Pipeline Scope</span>
                <Badge tone={sharedCandles > 0 ? "positive" : "warning"}>{sharedCandles > 0 ? "Candles Present" : "0 Shared Bars"}</Badge>
              </div>
              <p className="text-lg font-semibold text-[#f5f2ef] tabular-nums">
                {coverageRestricted ? "Restricted" : `${formatNumber(sharedCandles)} Candles · ${formatNumber(parsedCoverage.data?.shared_flow_signals ?? 0)} Signals`}
              </p>
              <p className="text-[11px] text-[#7d766f]">
                {parsedCoverage.data?.note || "Counts reflect persisted PostgreSQL/TimescaleDB shared rows only; synthetic fixtures are excluded."}
              </p>
            </div>

            <div className="terminal-panel p-4 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">Personal Restricted Scope</span>
                <Badge tone={upstoxMarketDataQ.data?.restricted ? "warning" : personalCandles > 0 ? "cyan" : "neutral"}>
                  {upstoxMarketDataQ.data?.restricted ? "Isolated (403)" : personalCandles > 0 ? "Personal Bars Present" : "0 Personal Bars"}
                </Badge>
              </div>
              <p className="text-lg font-semibold text-[#f5f2ef] tabular-nums">
                {coverageRestricted
                  ? "Restricted"
                  : `${formatNumber(personalCandles)} Personal Candles`}
              </p>
              <p className="text-[11px] text-[#7d766f]">
                Personal-scope data (e.g. Upstox) is strictly isolated from shared team analytics and never leaks symbol-level rows across scopes.
              </p>
            </div>
          </div>

          <DataTable
            columns={coverageCols}
            rows={exchangeCoverageRows}
            rowKey={(r) => r.exchange.exchange_code}
            loading={exchangesQ.isLoading || coverageQ.isLoading}
            emptyTitle="No Matching Exchange Coverage"
            emptyDescription="No exchanges match the current filters."
          />

          <div className="rounded-xl border border-white/[0.08] bg-[#141210] p-4 space-y-1.5 text-xs text-[#b5ada5]">
            <p className="font-semibold text-[#f5f2ef]">Documented Backend Coverage API Limitations</p>
            <p className="text-[#9c948c] leading-relaxed">
              <code>GET /api/v1/backtesting/instruments/coverage</code> exposes only global aggregate counts (
              <code>shared_market_candles</code>, <code>personal_market_candles</code>, <code>shared_flow_signals</code>). Per-exchange candle totals,
              earliest/latest candle timestamps, per-timeframe coverage counts, last ingestion persistence timestamps, and automated gap/freshness scores are not yet exposed by the backend and are shown honestly as <strong>Not exposed by API</strong>.
            </p>
          </div>
        </div>
      )}

      {tab === "ingestion" && (
        <div className="space-y-3">
          <div className="rounded-xl border border-white/[0.08] bg-[#141210] px-4 py-2.5 flex items-center gap-2.5 text-xs text-[#b5ada5]">
            <Activity className="w-4 h-4 text-[#2dd4bf] shrink-0" />
            <span>
              WebSocket connection states (<strong>Connected</strong> / <strong>Receiving Events</strong>) are tracked separately from TimescaleDB storage.{" "}
              <strong>A connected WebSocket is not proof of persisted historical candles.</strong>
            </span>
          </div>

          <DataTable
            columns={diagnosticCols}
            rows={diagnosticRows}
            rowKey={(r) => r.providerCode}
            loading={binanceIngestionQ.isLoading && tdIngestionQ.isLoading && alpacaIngestionQ.isLoading}
          />
        </div>
      )}

      {/* Instrument Detail Drawer */}
      <DrawerPanel
        open={Boolean(selectedInstrument)}
        title={selectedInstrument ? getInstrumentSymbol(selectedInstrument) : ""}
        subtitle={
          selectedInstrument
            ? `${getInstrumentExchangeCode(selectedInstrument)} · ${selectedInstrument.market} · ${selectedInstrument.asset_class}`
            : ""
        }
        onClose={() => setSelectedInstrument(null)}
      >
        {selectedInstrument && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Canonical ID</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{String(selectedInstrument.id)}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Trading Symbol</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{selectedInstrument.trading_symbol || getInstrumentSymbol(selectedInstrument)}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Currency</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{selectedInstrument.currency || "—"}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Status</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{selectedInstrument.status || "—"}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">ISIN / Exchange ID</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">
                  {selectedInstrument.isin || selectedInstrument.exchange_instrument_id || "—"}
                </p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Lot / Tick Size</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">
                  {selectedInstrument.lot_size ?? "—"} / {selectedInstrument.tick_size ?? "—"}
                </p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">First Seen</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{formatTimestamp(selectedInstrument.first_seen_at)}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Last Seen</span>
                <p className="font-mono text-[#f5f2ef] mt-0.5">{formatTimestamp(selectedInstrument.last_seen_at)}</p>
              </div>
            </div>

            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e] mb-1.5">Raw Instrument Record</p>
              <pre className="text-xs font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.07] overflow-x-auto">
                {JSON.stringify(selectedInstrument, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </DrawerPanel>

      {/* Provider Detail Drawer */}
      <DrawerPanel
        open={Boolean(selectedProviderRow)}
        title={selectedProviderRow?.provider.provider_name ?? ""}
        subtitle={selectedProviderRow ? `${selectedProviderRow.provider.provider_code} · v${selectedProviderRow.provider.version}` : ""}
        onClose={() => setSelectedProviderRow(null)}
      >
        {selectedProviderRow && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Configured</span>
                <p className="text-[#f5f2ef] mt-0.5">{selectedProviderRow.configuredState}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Enabled</span>
                <p className="text-[#f5f2ef] mt-0.5">{selectedProviderRow.enabledState ? "Yes" : "No"}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Authorization</span>
                <p className="text-[#f5f2ef] mt-0.5">
                  {selectedProviderRow.authorizationStatus} ({selectedProviderRow.accessScope})
                </p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Connected</span>
                <p className="text-[#f5f2ef] mt-0.5">{selectedProviderRow.connectedState}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Receiving Data</span>
                <p className="text-[#f5f2ef] mt-0.5">{selectedProviderRow.receivingData ? "Yes" : "No"}</p>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0b0a09] border border-white/[0.06]">
                <span className="text-[10px] uppercase text-[#7d766f]">Persisting Data</span>
                <p className="text-[#f5f2ef] mt-0.5">
                  {selectedProviderRow.persistedCount === null
                    ? "Not exposed"
                    : `${formatNumber(selectedProviderRow.persistedCount)} candles`}
                </p>
              </div>
            </div>

            {selectedProviderRow.provider.provider_code === "binance_spot" && binanceHealthQ.data?.latency_ms != null && (
              <p className="text-xs text-[#9c948c]">REST Latency: {formatLatencyMs(binanceHealthQ.data.latency_ms)}</p>
            )}

            <div className="p-3 rounded-xl bg-[#0b0a09] border border-white/[0.06] text-xs space-y-1">
              <p className="font-semibold text-[#f5f2ef]">Entitlement & Access Notes</p>
              <p className="text-[#9c948c] leading-relaxed">{selectedProviderRow.reason}</p>
            </div>

            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e] mb-1.5">Combined Telemetry & Entitlements</p>
              <pre className="text-xs font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.07] overflow-x-auto">
                {JSON.stringify(selectedProviderRow.rawTelemetry, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </DrawerPanel>
    </div>
  );
};
