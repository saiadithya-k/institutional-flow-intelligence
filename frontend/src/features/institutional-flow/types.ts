export type FlowDataMode = "live" | "preview";
export type FlowCanvasMetric = "net_flow" | "buy_flow" | "sell_flow" | "flow_strength";
export type FlowTimeframe = "1m" | "5m" | "15m" | "1h" | "1d";
export type FlowSideFilter = "ALL" | "BUY" | "SELL";
export type FlowSortField = "agreement" | "strength" | "net_flow" | "change_pct";

export type VerificationStatus =
  | "VERIFIED_LIVE"
  | "ILLUSTRATIVE_FIXTURE"
  | "UNAVAILABLE"
  | "UNVERIFIED"
  | "STALE";

export interface StockFlowItem {
  symbol: string;
  companyName: string;
  exchange: string;
  market: string;
  sector: string;
  side: "BUY" | "SELL";
  classification: string;
  lastPrice: number | null;
  changePct: number | null;
  netFlowCr: number | null;
  buyFlowCr: number | null;
  sellFlowCr: number | null;
  flowStrength: number; // 0-100
  confidenceScore: number | null;
  obHigh: number | null;
  obLow: number | null;
  longBuildPct: number | null;
  shortBuildPct: number | null;
  miniHistogram: number[];
  freshness: string;
  verificationStatus: VerificationStatus;
  source: string;
  timestamp: string;
  timeframeBreakdown: Array<{
    tf: FlowTimeframe;
    flowCr: number | null;
    bias: "Long" | "Short" | "Neutral" | "Unavailable";
    strength: number | null;
    status: string;
  }>;
  candles: Array<{
    t: string;
    o: number;
    h: number;
    l: number;
    c: number;
    v: number;
  }>;
}

export interface MarketIndexSummary {
  symbol: string;
  lastPrice: number | null;
  changePct: number | null;
  status: VerificationStatus;
}

export interface ParticipantFlowSummary {
  category: string;
  netCr: number | null;
  buyCr: number | null;
  sellCr: number | null;
  period: string;
  source: string;
  status: VerificationStatus;
}

export interface SectorFlowItem {
  sector: string;
  netFlowCr: number | null;
  buyStrength: number;
  sellStrength: number;
  breadthPct: number | null;
  status: VerificationStatus;
}

export interface OptionsFlowRow {
  id: string;
  time: string;
  ticker: string;
  contractType: "CALL" | "PUT" | "BLOCK";
  strike: number | null;
  oiChangePct: number | null;
  volume: number | null;
  premiumCr: number | null;
  direction: "BUY" | "SELL" | "NEUTRAL";
}

export interface GateCheckItem {
  id: string;
  label: string;
  status: "PASS" | "FAIL" | "UNAVAILABLE";
  detail: string;
}

export interface FlowSignalRow {
  id: string;
  time: string;
  symbol: string;
  signalType: string;
  direction: "BUY" | "SELL" | "WARNING" | "NEUTRAL";
  strength: number | null;
  confidence: number | null;
  verificationStatus: VerificationStatus;
  source: string;
}

export interface FlowWorkstationDataset {
  mode: FlowDataMode;
  marketStatusLabel: string;
  observationTime: string;
  apiLatencyMs: number | null;
  profitCount: number;
  lossCount: number;
  buyFlowCr: number | null;
  sellFlowCr: number | null;
  netFlowCr: number | null;
  totalScrips: number;
  longBuildCount: number;
  shortBuildCount: number;
  flowBalanceBuyPct: number | null;
  indices: MarketIndexSummary[];
  participants: ParticipantFlowSummary[];
  sectors: SectorFlowItem[];
  stocks: StockFlowItem[];
  optionsFlow: OptionsFlowRow[];
  gateChecks: {
    overallScore: number | null;
    items: GateCheckItem[];
    methodologyNote: string;
  };
  signals: FlowSignalRow[];
  unavailableNotices: string[];
}
