import { useMemo } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthContext";
import { useLiveQuotes } from "@/features/markets/useLiveQuotes";
import { apiRequest } from "@/services/apiClient";
import {
  AlpacaIngestionResponse,
  IngestionStatusResponse,
  InstrumentItem,
  InstrumentListResponse,
  PlatformHealthResponse,
  TwelveDataIngestionResponse,
} from "@/types/api";

export type TickerFeedStatus = "LIVE" | "DELAYED" | "HISTORICAL" | "OFFLINE" | "UNAVAILABLE";
export type TickerCategory = "INDEX" | "CRYPTO" | "FX" | "EQUITY";

export interface TickerInstrumentItem {
  id: string;
  symbol: string;
  querySymbol: string;
  category: TickerCategory;
  exchange: string;
  price: number | null;
  changePct: number | null;
  priceDecimals: number;
  status: TickerFeedStatus;
  sourceNote: string;
  targetPath: string;
}

interface FxLatestRateItem {
  base_currency?: string;
  quote_currency?: string;
  rate?: string | number;
  rate_date?: string;
}

interface CandleRow {
  close?: string | number;
  open?: string | number;
  open_time?: string;
}

interface StrengthRow {
  symbol?: string;
  instrument_key?: string;
  provider_instrument_key?: string;
  exchange?: string;
  buying_strength?: number | null;
  selling_strength?: number | null;
  score_status?: string;
}

const WATCHLIST_STORAGE_KEY = "ifi_ticker_watchlist";

const INDEX_SEED: Array<{ symbol: string; querySymbol: string; exchange: string }> = [
  { symbol: "NIFTY 50", querySymbol: "NIFTY 50", exchange: "NSE" },
  { symbol: "BANKNIFTY", querySymbol: "BANKNIFTY", exchange: "NSE" },
  { symbol: "SENSEX", querySymbol: "SENSEX", exchange: "BSE" },
  { symbol: "S&P 500 (SPY)", querySymbol: "SPY", exchange: "NYSE" },
  { symbol: "NASDAQ 100 (QQQ)", querySymbol: "QQQ", exchange: "NASDAQ" },
  { symbol: "DOW (DIA)", querySymbol: "DIA", exchange: "NYSE" },
  { symbol: "INDIA VIX", querySymbol: "INDIA VIX", exchange: "NSE" },
];

const CRYPTO_DEFAULTS: Array<{ symbol: string; querySymbol: string }> = [
  { symbol: "BTC", querySymbol: "BTCUSDT" },
  { symbol: "ETH", querySymbol: "ETHUSDT" },
  { symbol: "BNB", querySymbol: "BNBUSDT" },
  { symbol: "SOL", querySymbol: "SOLUSDT" },
  { symbol: "XRP", querySymbol: "XRPUSDT" },
];

const FX_DEFAULTS = ["USD/INR", "USD/EUR", "USD/GBP", "USD/JPY"];

const MAIN_STOCK_BELLWETHERS: Array<{ symbol: string; exchange: string }> = [
  { symbol: "HDFCBANK", exchange: "NSE" },
  { symbol: "RELIANCE", exchange: "NSE" },
  { symbol: "TCS", exchange: "NSE" },
  { symbol: "INFY", exchange: "NSE" },
  { symbol: "ICICIBANK", exchange: "NSE" },
  { symbol: "AAPL", exchange: "NASDAQ" },
  { symbol: "MSFT", exchange: "NASDAQ" },
  { symbol: "NVDA", exchange: "NASDAQ" },
];

function readUserWatchlist(): string[] {
  try {
    const raw = localStorage.getItem(WATCHLIST_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0).map((x) => x.trim().toUpperCase());
    }
    return [];
  } catch {
    return [];
  }
}

function getInstrumentSymbol(item: InstrumentItem): string {
  return (item.symbol || item.canonical_symbol || item.trading_symbol || "").trim().toUpperCase();
}

function getInstrumentExchange(item: InstrumentItem): string {
  return (item.exchange?.exchange_code || item.exchange_code || "NSE").trim().toUpperCase();
}

function parseCryptoDisplaySymbol(rawSymbol: string): string {
  const up = rawSymbol.trim().toUpperCase();
  if (up.endsWith("USDT") && up.length > 4) return up.slice(0, -4);
  if (up.endsWith("USD") && up.length > 3) return up.slice(0, -3);
  return up;
}

export function useMarketTickerData() {
  const { hasPermission } = useAuth();
  const canReadMarket = hasPermission("market.read");
  const canReadFlow = hasPermission("flow.read");

  // Reuse existing query keys so zero duplicate network polling occurs
  const healthQ = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => apiRequest<PlatformHealthResponse>("/health", { signal, skipAuth: true }),
    refetchInterval: 30_000,
  });

  const binanceIngestionQ = useQuery({
    queryKey: ["market-data-ingestion-status"],
    queryFn: ({ signal }) => apiRequest<IngestionStatusResponse>("/market-data/ingestion/status", { signal }),
    enabled: canReadMarket,
    refetchInterval: 30_000,
  });

  const tdIngestionQ = useQuery({
    queryKey: ["twelve-data-ingestion"],
    queryFn: ({ signal }) => apiRequest<TwelveDataIngestionResponse>("/market-data/providers/twelve-data/ingestion", { signal }),
    enabled: canReadMarket,
    refetchInterval: 30_000,
  });

  const alpacaIngestionQ = useQuery({
    queryKey: ["alpaca-ingestion"],
    queryFn: ({ signal }) => apiRequest<AlpacaIngestionResponse>("/market-data/providers/alpaca/ingestion", { signal }),
    enabled: canReadMarket,
    refetchInterval: 30_000,
  });

  const fxRatesQ = useQuery({
    queryKey: ["fx-latest-rates"],
    queryFn: ({ signal }) => apiRequest<unknown>("/fx/rates/latest?base_currency=USD", { signal }),
    enabled: canReadMarket,
    refetchInterval: 60_000,
  });

  const instrumentsQ = useQuery({
    queryKey: ["ticker-instruments"],
    queryFn: ({ signal }) => apiRequest<InstrumentListResponse>("/instruments?page=1&page_size=100", { signal }),
    enabled: canReadMarket,
    refetchInterval: 60_000,
  });

  const flowStrengthQ = useQuery({
    queryKey: ["flow-strength-list", "5m"],
    queryFn: async ({ signal }) => {
      const pageSize = 500;
      const first = await apiRequest<{ items?: StrengthRow[]; total?: number; page_size?: number }>(
        `/market-flow/strength?timeframe=5m&page=1&page_size=${pageSize}`,
        { signal }
      );
      const firstItems = Array.isArray(first?.items) ? first.items : [];
      const total = typeof first?.total === "number" ? first.total : firstItems.length;
      if (firstItems.length === 0 || firstItems.length >= total) {
        return { items: firstItems, total };
      }
      const collected = [...firstItems];
      const effectiveBatchSize = Math.max(1, typeof first?.page_size === "number" ? first.page_size : firstItems.length);
      const maxPages = Math.min(20, Math.ceil(total / effectiveBatchSize));
      for (let page = 2; page <= maxPages; page += 1) {
        const next = await apiRequest<{ items?: StrengthRow[] }>(
          `/market-flow/strength?timeframe=5m&page=${page}&page_size=${pageSize}`,
          { signal }
        );
        const batch = Array.isArray(next?.items) ? next.items : [];
        if (batch.length === 0) break;
        collected.push(...batch);
        if (collected.length >= total) break;
      }
      return { items: collected, total };
    },
    enabled: canReadFlow,
    refetchInterval: 30_000,
  });

  const liveQuotesQ = useLiveQuotes();
  const quoteBySymbol = useMemo(
    () => new Map((liveQuotesQ.data?.items ?? []).map((q) => [q.symbol, q])),
    [liveQuotesQ.data?.items]
  );

  // Only query /market-data/candles if genuine persisted candles exist in TimescaleDB
  const binanceCandlesCount = binanceIngestionQ.data?.stored_candles_total ?? 0;
  const binanceSymbols = useMemo(() => {
    const syms = binanceIngestionQ.data?.initial_symbols;
    if (Array.isArray(syms) && syms.length > 0) return syms;
    return CRYPTO_DEFAULTS.map((c) => c.querySymbol);
  }, [binanceIngestionQ.data?.initial_symbols]);

  const candleTargets = useMemo(() => {
    if (!canReadMarket || binanceCandlesCount <= 0) return [];
    return binanceSymbols.slice(0, 5).map((sym) => ({ symbol: sym, exchange: "BINANCE", timeframe: "1h" }));
  }, [canReadMarket, binanceCandlesCount, binanceSymbols]);

  const candleQueries = useQueries({
    queries: candleTargets.map((target) => ({
      queryKey: ["ticker-candles", target.exchange, target.symbol, target.timeframe],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        apiRequest<{ items?: CandleRow[] }>(
          `/market-data/candles?symbol=${encodeURIComponent(target.symbol)}&exchange=${encodeURIComponent(target.exchange)}&timeframe=${target.timeframe}&page=1&page_size=2`,
          { signal }
        ),
      refetchInterval: 30_000,
    })),
  });

  const candlePriceBySymbol = useMemo(() => {
    const map = new Map<string, { price: number; changePct: number | null }>();
    candleTargets.forEach((target, idx) => {
      const items = candleQueries[idx]?.data?.items;
      if (!Array.isArray(items) || items.length === 0) return;
      const latest = Number(items[0]?.close);
      if (!Number.isFinite(latest)) return;
      let changePct: number | null = null;
      if (items.length >= 2) {
        const prev = Number(items[1]?.close);
        if (Number.isFinite(prev) && prev > 0) {
          changePct = Number((((latest - prev) / prev) * 100).toFixed(2));
        }
      }
      map.set(target.symbol.toUpperCase(), { price: latest, changePct });
    });
    return map;
  }, [candleTargets, candleQueries]);

  const binanceConnected = Boolean(binanceIngestionQ.data?.websocket?.connected);
  const tdConnected = Boolean(tdIngestionQ.data?.websocket?.connected);
  const alpacaConnected = Boolean(alpacaIngestionQ.data?.websocket?.connected);
  const binanceEnabled = Boolean(binanceIngestionQ.data?.enabled);
  const tdEnabled = Boolean(tdIngestionQ.data?.enabled);
  const alpacaEnabled = Boolean(alpacaIngestionQ.data?.enabled);

  const fxList: FxLatestRateItem[] = useMemo(() => {
    const raw = fxRatesQ.data;
    if (Array.isArray(raw)) return raw as FxLatestRateItem[];
    if (raw && typeof raw === "object" && Array.isArray((raw as { items?: unknown }).items)) {
      return (raw as { items: FxLatestRateItem[] }).items;
    }
    return [];
  }, [fxRatesQ.data]);

  const aggregateStatus: TickerFeedStatus = useMemo(() => {
    if (healthQ.isError) return "UNAVAILABLE";
    if (binanceConnected || tdConnected || liveQuotesQ.data?.items?.some((q) => q.status === "LIVE")) return "LIVE";
    if (alpacaConnected) return "DELAYED"; // Alpaca Basic uses IEX feed (15m delayed historical)
    const anyStoredCandles =
      (binanceIngestionQ.data?.stored_candles_total ?? 0) > 0 ||
      (tdIngestionQ.data?.stored_candles ?? 0) > 0 ||
      (alpacaIngestionQ.data?.stored_candles ?? 0) > 0 ||
      fxList.length > 0;
    if (anyStoredCandles) return "HISTORICAL";
    if (binanceEnabled || tdEnabled || alpacaEnabled) return "DELAYED";
    return "OFFLINE";
  }, [
    healthQ.isError,
    liveQuotesQ.data?.items,
    binanceConnected,
    tdConnected,
    alpacaConnected,
    binanceIngestionQ.data?.stored_candles_total,
    tdIngestionQ.data?.stored_candles,
    alpacaIngestionQ.data?.stored_candles,
    fxList.length,
    binanceEnabled,
    tdEnabled,
    alpacaEnabled,
  ]);

  const items = useMemo<TickerInstrumentItem[]>(() => {
    const backendOffline = healthQ.isError;
    const defaultStatus: TickerFeedStatus = backendOffline ? "UNAVAILABLE" : "OFFLINE";

    // 1. All Indices first
    const indexItems: TickerInstrumentItem[] = INDEX_SEED.map((idx) => {
      const quote = quoteBySymbol.get(idx.querySymbol);
      return {
      id: `index-${idx.symbol}`,
      symbol: idx.symbol,
      querySymbol: idx.querySymbol,
      category: "INDEX",
      exchange: idx.exchange,
      price: quote?.price ?? null,
      changePct: quote?.change_pct ?? null,
      priceDecimals: 2,
      status: quote ? (quote.status === "LIVE" ? "LIVE" : "HISTORICAL") : defaultStatus,
      sourceNote: backendOffline
        ? "Backend unreachable"
        : quote
          ? `${quote.kind === "INDEX_FUND" ? "Price of a fund that follows the index" : "Index value"} from ${quote.source}`
          : "No price source. See Live prices on the Markets page",
      targetPath: "/markets",
      };
    });

    // 2. Bitcoin & Major Crypto (from Binance Spot)
    const cryptoStatus: TickerFeedStatus = backendOffline
      ? "UNAVAILABLE"
      : binanceConnected
        ? "LIVE"
        : binanceCandlesCount > 0
          ? "HISTORICAL"
          : "OFFLINE";

    const cryptoItems: TickerInstrumentItem[] = binanceSymbols.map((rawSym) => {
      const display = parseCryptoDisplaySymbol(rawSym);
      const quote = candlePriceBySymbol.get(rawSym.toUpperCase());
      return {
        id: `crypto-${rawSym}`,
        symbol: display,
        querySymbol: rawSym.toUpperCase(),
        category: "CRYPTO",
        exchange: "BINANCE",
        price: quote ? quote.price : null,
        changePct: quote ? quote.changePct : null,
        priceDecimals: display === "XRP" ? 4 : 2,
        status: cryptoStatus,
        sourceNote:
          cryptoStatus === "LIVE"
            ? "Binance Spot WebSocket"
            : cryptoStatus === "HISTORICAL"
              ? "TimescaleDB persisted candle"
              : "Binance Spot disabled / idle",
        targetPath: `/markets?search=${encodeURIComponent(rawSym)}`,
      };
    });

    // 3. Currencies / FX (Frankfurter Reference Rates)
    const fxMap = new Map<string, FxLatestRateItem>();
    for (const r of fxList) {
      if (r.base_currency && r.quote_currency) {
        fxMap.set(`${r.base_currency.toUpperCase()}/${r.quote_currency.toUpperCase()}`, r);
      }
    }
    const fxKeys = Array.from(new Set([...FX_DEFAULTS, ...Array.from(fxMap.keys())]));
    const fxItems: TickerInstrumentItem[] = fxKeys.map((pair) => {
      const rec = fxMap.get(pair);
      const numericRate = rec?.rate !== undefined ? Number(rec.rate) : NaN;
      const hasRate = Number.isFinite(numericRate);
      return {
        id: `fx-${pair}`,
        symbol: pair,
        querySymbol: pair,
        category: "FX",
        exchange: "FX",
        price: hasRate ? numericRate : null,
        changePct: null,
        priceDecimals: 4,
        status: backendOffline ? "UNAVAILABLE" : hasRate ? "HISTORICAL" : "OFFLINE",
        sourceNote: hasRate
          ? `Frankfurter daily reference (${rec?.rate_date ?? "latest"})`
          : "FX reference rates not synced",
        targetPath: "/providers",
      };
    });

    // 4. High-Volume / Institutional Flow Stocks & Main / Watchlist Stocks
    const seenEquities = new Set<string>();
    const equityItems: TickerInstrumentItem[] = [];

    const addEquity = (sym: string, exchange: string, sourceNote: string, status: TickerFeedStatus) => {
      const clean = sym.trim().toUpperCase();
      if (!clean || seenEquities.has(clean)) return;
      seenEquities.add(clean);
      const found = quoteBySymbol.get(clean);
      const quote = found?.kind === "STOCK" ? found : undefined;
      equityItems.push({
        id: `eq-${clean}`,
        symbol: clean,
        querySymbol: clean,
        category: "EQUITY",
        exchange,
        price: quote?.price ?? null,
        changePct: quote?.change_pct ?? null,
        priceDecimals: 2,
        status: quote ? (quote.status === "LIVE" ? "LIVE" : "HISTORICAL") : status,
        sourceNote: quote ? `Price from ${quote.source}` : sourceNote,
        targetPath: canReadFlow ? `/order-blocks?symbol=${encodeURIComponent(clean)}` : `/markets?search=${encodeURIComponent(clean)}`,
      });
    };

    // Stocks that have a price come first.
    for (const quote of (liveQuotesQ.data?.items ?? []).filter((q) => q.kind === "STOCK").slice(0, 60)) {
      addEquity(quote.symbol, quote.exchange, `Price from ${quote.source}`, defaultStatus);
    }

    // 4a. High-strength/high-volume institutional flow stocks first (sorted by max strength)
    const strengthItems = Array.isArray(flowStrengthQ.data?.items) ? flowStrengthQ.data.items : [];
    const sortedStrength = [...strengthItems].sort((a, b) => {
      const maxA = Math.max(Number(a.buying_strength ?? 0), Number(a.selling_strength ?? 0));
      const maxB = Math.max(Number(b.buying_strength ?? 0), Number(b.selling_strength ?? 0));
      return maxB - maxA;
    });
    for (const s of sortedStrength) {
      if (s.exchange === "BINANCE") continue; // Coins already have their own cells.
      const sym = s.symbol || s.provider_instrument_key || s.instrument_key || "";
      addEquity(
        sym,
        s.exchange || "NSE",
        "M2.3.4 Institutional Flow Universe",
        s.score_status === "READY" ? (tdConnected || alpacaConnected ? "LIVE" : "HISTORICAL") : defaultStatus
      );
    }

    // 4b. User watchlist + provider watchlists
    const userWatchlist = readUserWatchlist();
    for (const sym of userWatchlist) {
      addEquity(sym, "WATCHLIST", "User Watchlist", defaultStatus);
    }

    const tdWatchlist = Array.isArray(tdIngestionQ.data?.watchlist) ? tdIngestionQ.data.watchlist : [];
    const tdStatus: TickerFeedStatus = backendOffline
      ? "UNAVAILABLE"
      : tdConnected
        ? "LIVE"
        : (tdIngestionQ.data?.stored_candles ?? 0) > 0
          ? "HISTORICAL"
          : "OFFLINE";
    for (const sym of tdWatchlist) {
      addEquity(sym, "US", "Twelve Data Watchlist", tdStatus);
    }

    const alpacaWatchlist = Array.isArray(alpacaIngestionQ.data?.watchlist) ? alpacaIngestionQ.data.watchlist : [];
    const alpacaStatus: TickerFeedStatus = backendOffline
      ? "UNAVAILABLE"
      : alpacaConnected
        ? "DELAYED"
        : (alpacaIngestionQ.data?.stored_candles ?? 0) > 0
          ? "DELAYED"
          : "OFFLINE";
    for (const sym of alpacaWatchlist) {
      addEquity(sym, "IEX", "Alpaca IEX Watchlist", alpacaStatus);
    }

    // 4c. Discovered canonical equities from /instruments
    const discoveredEquities = Array.isArray(instrumentsQ.data?.items)
      ? instrumentsQ.data.items.filter(
          (inst): inst is InstrumentItem =>
            Boolean(inst) && typeof inst === "object" && (inst.asset_class === "EQUITY" || inst.asset_class === "ETF")
        )
      : [];
    for (const inst of discoveredEquities.slice(0, 20)) {
      addEquity(getInstrumentSymbol(inst), getInstrumentExchange(inst), "Instrument Master", defaultStatus);
    }

    // 4d. Core main bellwether stocks (when not already included)
    for (const stock of MAIN_STOCK_BELLWETHERS) {
      addEquity(stock.symbol, stock.exchange, "Main Market Bellwether (Awaiting Feed)", defaultStatus);
    }

    return [...indexItems, ...cryptoItems, ...fxItems, ...equityItems];
  }, [
    healthQ.isError,
    binanceConnected,
    binanceCandlesCount,
    binanceSymbols,
    candlePriceBySymbol,
    fxList,
    flowStrengthQ.data?.items,
    tdIngestionQ.data?.watchlist,
    tdIngestionQ.data?.stored_candles,
    tdConnected,
    alpacaIngestionQ.data?.watchlist,
    alpacaIngestionQ.data?.stored_candles,
    alpacaConnected,
    instrumentsQ.data?.items,
    canReadFlow,
    quoteBySymbol,
    liveQuotesQ.data?.items,
  ]);

  return {
    items,
    aggregateStatus,
    isLoading: healthQ.isLoading,
  };
}
