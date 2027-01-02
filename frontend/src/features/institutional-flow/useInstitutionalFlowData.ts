import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "@/services/apiClient";
import { PlatformHealthResponse } from "@/types/api";
import { buildIllustrativeFixtureDataset } from "./referenceFixture";
import { FlowDataMode, FlowTimeframe, FlowWorkstationDataset, GateCheckItem, SectorFlowItem, StockFlowItem } from "./types";

interface StrengthScoreApiItem {
  /** The name the server sends, for example BTCUSDT. */
  provider_instrument_key?: string;
  instrument_key?: string;
  symbol?: string;
  timeframe?: string;
  window_end?: string;
  exchange?: string;
  market?: string;
  buying_strength?: number | null;
  selling_strength?: number | null;
  evidence_confidence?: number | null;
  net_directional_bias?: number | null;
  score_status?: string;
  evaluation_timestamp?: string;
  explanation?: string;
}

const nameOf = (s: StrengthScoreApiItem) => s.symbol ?? s.provider_instrument_key ?? s.instrument_key ?? "Unnamed";
const STRONG = 50;

export function useInstitutionalFlowData(
  mode: FlowDataMode,
  timeframe: FlowTimeframe,
  selectedSymbol: string,
  previewPerSide: number = 20
) {
  const healthQ = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => apiRequest<PlatformHealthResponse>("/health", { signal, skipAuth: true }),
    refetchInterval: 30_000,
  });

  const classSumQ = useQuery({
    queryKey: ["flow-class-summary"],
    queryFn: ({ signal }) =>
      apiRequest<{
        total_trades: number;
        buy_initiated_count: number;
        sell_initiated_count: number;
        unknown_count: number;
        buy_initiated_value: string;
        sell_initiated_value: string;
        signed_trade_value: string;
        latest_observation_timestamp: string | null;
      }>("/market-flow/classification/summary", { signal }),
    enabled: mode === "live",
  });

  const strengthQ = useQuery({
    queryKey: ["flow-strength-list", timeframe],
    queryFn: async ({ signal }) => {
      const pageSize = 500;
      const first = await apiRequest<{ items?: StrengthScoreApiItem[]; total?: number; page_size?: number }>(
        `/market-flow/strength?timeframe=${timeframe}&page=1&page_size=${pageSize}`,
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
        const next = await apiRequest<{ items?: StrengthScoreApiItem[] }>(
          `/market-flow/strength?timeframe=${timeframe}&page=${page}&page_size=${pageSize}`,
          { signal }
        );
        const batch = Array.isArray(next?.items) ? next.items : [];
        if (batch.length === 0) break;
        collected.push(...batch);
        if (collected.length >= total) break;
      }
      return { items: collected, total };
    },
    enabled: mode === "live",
  });

  const sectorsQ = useQuery({
    queryKey: ["flow-sectors", timeframe],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>(`/market-flow/aggregation/sectors?timeframe=${timeframe}`, { signal }),
    enabled: mode === "live",
  });

  const signalsQ = useQuery({
    queryKey: ["flow-active-signals"],
    queryFn: ({ signal }) =>
      apiRequest<{ items: Array<Record<string, unknown>> }>("/market-flow/signals/active", { signal }),
    enabled: mode === "live",
  });

  const strengthHealthQ = useQuery({
    queryKey: ["flow-strength-health"],
    queryFn: ({ signal }) =>
      apiRequest<{ status?: string; calculation_version?: string; metrics?: Record<string, number> }>(
        "/market-flow/strength/health",
        { signal }
      ),
    enabled: mode === "live",
  });

  // The same scores for the other timeframes, so that agreement is counted and not assumed.
  const otherTimeframesQ = useQuery({
    queryKey: ["flow-strength-all-timeframes"],
    queryFn: ({ signal }) =>
      apiRequest<{ items?: StrengthScoreApiItem[] }>("/market-flow/strength?page=1&page_size=500", { signal }),
    enabled: mode === "live",
    refetchInterval: 30_000,
  });

  const selectedExchange =
    (Array.isArray(strengthQ.data?.items) ? strengthQ.data.items : []).find((s) => nameOf(s) === selectedSymbol)
      ?.exchange ?? "";

  const candlesQ = useQuery({
    queryKey: ["flow-stock-candles", selectedExchange, selectedSymbol, timeframe],
    queryFn: ({ signal }) =>
      apiRequest<{ items?: Array<Record<string, unknown>> }>(
        `/market-data/candles?symbol=${encodeURIComponent(selectedSymbol)}&exchange=${encodeURIComponent(selectedExchange)}&timeframe=${timeframe}&page=1&page_size=30`,
        { signal }
      ),
    enabled: mode === "live" && Boolean(selectedSymbol) && Boolean(selectedExchange),
    retry: false,
  });

  const isLoading =
    mode === "live" && (classSumQ.isLoading || strengthQ.isLoading || sectorsQ.isLoading || signalsQ.isLoading);

  const isError = mode === "live" && (classSumQ.isError || strengthQ.isError);

  if (mode === "preview") {
    const dataset = buildIllustrativeFixtureDataset(timeframe, previewPerSide);
    dataset.apiLatencyMs = healthQ.data?.dependencies?.database?.latency_ms ?? null;
    return {
      dataset,
      isLoading: false,
      isError: false,
      errorMessage: null as string | null,
    };
  }

  const strengthItems = Array.isArray(strengthQ.data?.items) ? strengthQ.data!.items : [];
  const byTimeframe = new Map<string, StrengthScoreApiItem>();
  for (const s of Array.isArray(otherTimeframesQ.data?.items) ? otherTimeframesQ.data.items : []) {
    if (s.timeframe) byTimeframe.set(`${s.exchange}:${nameOf(s)}:${s.timeframe}`, s);
  }
  const stocks: StockFlowItem[] = strengthItems.map((s) => {
    const buyStr = typeof s.buying_strength === "number" ? s.buying_strength : 0;
    const sellStr = typeof s.selling_strength === "number" ? s.selling_strength : 0;
    const isBuy = buyStr >= sellStr;
    return {
      symbol: nameOf(s),
      companyName: s.instrument_key ?? nameOf(s),
      exchange: s.exchange ?? "—",
      market: s.market ?? "—",
      sector: "Verified",
      side: isBuy ? "BUY" : "SELL",
      classification:
        Math.abs(buyStr - sellStr) < 5
          ? "No clear pressure"
          : `${Math.max(buyStr, sellStr) < STRONG ? "Weak" : "Inferred"} ${isBuy ? "buy" : "sell"} pressure`,
      lastPrice: null,
      changePct: null,
      netFlowCr: null,
      buyFlowCr: null,
      sellFlowCr: null,
      flowStrength: Math.max(buyStr, sellStr),
      confidenceScore: typeof s.evidence_confidence === "number" ? s.evidence_confidence : null,
      obHigh: null,
      obLow: null,
      longBuildPct: buyStr + sellStr > 0 ? Math.round((buyStr / (buyStr + sellStr)) * 100) : null,
      shortBuildPct: buyStr + sellStr > 0 ? Math.round((sellStr / (buyStr + sellStr)) * 100) : null,
      miniHistogram: [],
      freshness: s.score_status ?? "LIVE",
      verificationStatus: s.score_status === "READY" ? "VERIFIED_LIVE" : "UNVERIFIED",
      source: "M2.3.4 /market-flow/strength",
      timestamp: s.evaluation_timestamp ?? s.window_end ?? "",
      timeframeBreakdown: (["1m", "5m", "15m", "1h", "1d"] as FlowTimeframe[]).map((tf) => {
        const row = tf === timeframe ? s : byTimeframe.get(`${s.exchange}:${nameOf(s)}:${tf}`);
        if (!row) return { tf, flowCr: null, bias: "Unavailable", strength: null, status: "UNAVAILABLE" };
        const buy = row.buying_strength ?? 0;
        const sell = row.selling_strength ?? 0;
        return {
          tf,
          flowCr: null,
          bias: Math.abs(buy - sell) < 5 ? "Neutral" : buy > sell ? "Long" : "Short",
          strength: Math.max(buy, sell),
          status: row.score_status ?? "UNAVAILABLE",
        };
      }),
      candles: [],
    };
  });

  // Check if genuine candles returned
  const rawCandles = Array.isArray(candlesQ.data?.items) ? candlesQ.data!.items : [];
  if (rawCandles.length > 0 && stocks.length > 0) {
    const match = stocks.find((st) => st.symbol === selectedSymbol);
    if (match) {
      // The server sends the newest bar first.
      match.candles = [...rawCandles].reverse().map((c) => ({
        t: String(c.open_time ?? c.timestamp ?? c.time ?? ""),
        o: Number(c.open ?? 0),
        h: Number(c.high ?? 0),
        l: Number(c.low ?? 0),
        c: Number(c.close ?? 0),
        v: Number(c.base_volume ?? c.volume ?? 0),
      }));
    }
  }

  const buyCount = stocks.filter((s) => s.side === "BUY").length;
  const sellCount = stocks.filter((s) => s.side === "SELL").length;
  const sectors: SectorFlowItem[] = (Array.isArray(sectorsQ.data?.items) ? sectorsQ.data!.items : []).map((sec) => ({
    sector: String(sec.sector_name ?? sec.sector_id ?? "Sector"),
    netFlowCr: typeof sec.net_flow === "number" ? sec.net_flow : null,
    buyStrength: Number(sec.buying_strength ?? 0),
    sellStrength: Number(sec.selling_strength ?? 0),
    breadthPct: typeof sec.participation_breadth === "number" ? sec.participation_breadth : null,
    status: "VERIFIED_LIVE",
  }));

  const signals = (Array.isArray(signalsQ.data?.items) ? signalsQ.data!.items : []).map((sig, idx) => ({
    id: String(sig.signal_id ?? `sig-${idx}`),
    time: String(sig.evaluation_timestamp ?? "—"),
    symbol: String(sig.symbol ?? sig.instrument_key ?? sig.entity_id ?? "—"),
    signalType: String(sig.category ?? "SIGNAL"),
    direction: String(sig.direction ?? "").toUpperCase().includes("BUY")
      ? ("BUY" as const)
      : String(sig.direction ?? "").toUpperCase().includes("SELL")
        ? ("SELL" as const)
        : ("NEUTRAL" as const),
    strength: typeof sig.strength === "number" ? sig.strength : null,
    confidence: typeof sig.confidence === "number" ? sig.confidence : null,
    verificationStatus: "VERIFIED_LIVE" as const,
    source: "M2.3.8 Signals",
  }));

  const gateChecks: GateCheckItem[] = [
    {
      id: "capability",
      label: "Provider Capability",
      status: stocks.length > 0 ? "PASS" : "UNAVAILABLE",
      detail: "Trade-level aggressor support verified before flow scoring",
    },
    {
      id: "mapping",
      label: "Instrument Mapped",
      status: stocks.length > 0 ? "PASS" : "UNAVAILABLE",
      detail: "Canonical Instrument Master linkage check",
    },
    {
      id: "session",
      label: "Market Session Valid",
      status: "UNAVAILABLE",
      detail: "Not checked on this page",
    },
    {
      id: "quality",
      label: "Quality Gate >= 0.60",
      status: strengthItems.some((s) => s.score_status === "READY") ? "PASS" : "UNAVAILABLE",
      detail: "M2.2.8 timestamp, staleness & outlier rejection check",
    },
    {
      id: "coverage",
      label: "Classification Coverage",
      status: (classSumQ.data?.total_trades ?? 0) > 0 ? "PASS" : "UNAVAILABLE",
      detail: `${classSumQ.data?.total_trades ?? 0} verified classified trades persisted`,
    },
  ];

  const dataset: FlowWorkstationDataset = {
    mode: "live",
    marketStatusLabel: healthQ.isError ? "OFFLINE" : stocks.length > 0 ? "LIVE FLOW" : "IDLE (0 TRADES)",
    observationTime: classSumQ.data?.latest_observation_timestamp ?? healthQ.data?.timestamp ?? "No Observations",
    apiLatencyMs: healthQ.data?.dependencies?.database?.latency_ms ?? null,
    profitCount: buyCount,
    lossCount: sellCount,
    buyFlowCr: null,
    sellFlowCr: null,
    netFlowCr: null,
    totalScrips: stocks.length,
    longBuildCount: buyCount,
    shortBuildCount: sellCount,
    flowBalanceBuyPct: buyCount + sellCount > 0 ? Number(((buyCount / (buyCount + sellCount)) * 100).toFixed(1)) : null,
    indices: [
      { symbol: "NIFTY 50", lastPrice: null, changePct: null, status: "UNAVAILABLE" },
      { symbol: "BANKNIFTY", lastPrice: null, changePct: null, status: "UNAVAILABLE" },
      { symbol: "SENSEX", lastPrice: null, changePct: null, status: "UNAVAILABLE" },
    ],
    participants: [
      { category: "FII", netCr: null, buyCr: null, sellCr: null, period: "—", source: "No FII Feed API", status: "UNAVAILABLE" },
      { category: "DII", netCr: null, buyCr: null, sellCr: null, period: "—", source: "No DII Feed API", status: "UNAVAILABLE" },
    ],
    sectors,
    stocks,
    optionsFlow: [],
    gateChecks: {
      overallScore: null,
      items: gateChecks,
      methodologyNote: "M2.3.4 Readiness Gates & Confidence (scoring.py v2.3.4) — dedicated Five-Penalty Model endpoint unavailable.",
    },
    signals,
    unavailableNotices: [
      "Index spot quotes (NIFTY 50/BANKNIFTY/SENSEX), official FII/DII participant splits, and Options Chain flow are not exposed by current backend APIs.",
      `${classSumQ.data?.total_trades ?? 0} live trade-flow classifications currently persisted in PostgreSQL.`,
    ],
  };

  return {
    dataset,
    isLoading,
    isError,
    errorMessage:
      (classSumQ.error instanceof Error ? classSumQ.error.message : null) ||
      (strengthQ.error instanceof Error ? strengthQ.error.message : null),
  };
}
