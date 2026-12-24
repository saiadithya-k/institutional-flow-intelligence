import { FlowTimeframe, FlowWorkstationDataset, StockFlowItem } from "./types";

function makeCandles(basePrice: number, trendUp: boolean): StockFlowItem["candles"] {
  const times = ["09:15", "09:45", "10:15", "10:45", "11:15", "11:45", "12:15", "12:45", "13:15", "13:45", "14:15", "14:45", "15:15"];
  let px = basePrice * (trendUp ? 0.985 : 1.015);
  return times.map((t, idx) => {
    const drift = trendUp ? 0.0018 : -0.0017;
    const wave = ((idx % 3) - 1) * 0.0014;
    const open = px;
    const close = Number((open * (1 + drift + wave)).toFixed(2));
    const high = Number((Math.max(open, close) * 1.0028).toFixed(2));
    const low = Number((Math.min(open, close) * 0.9972).toFixed(2));
    px = close;
    return { t, o: Number(open.toFixed(2)), h: high, l: low, c: close, v: Math.round(180 + ((idx * 47) % 340)) };
  });
}

function makeTimeframes(baseFlow: number, strength: number, side: "BUY" | "SELL", rank: number): StockFlowItem["timeframeBreakdown"] {
  const tfs: FlowTimeframe[] = ["1m", "5m", "15m", "1h", "1d"];
  const multipliers = [0.08, 0.22, 0.45, 0.72, 1.0];
  // Top institutional leaders hold 5/5 agreement; lower ranks progressively show short-term divergence
  const alignedCount = rank < 8 ? 5 : rank < 18 ? 4 : rank < 32 ? 3 : 2;
  return tfs.map((tf, i) => {
    const isAligned = i >= 5 - alignedCount;
    return {
      tf,
      flowCr: Number((baseFlow * multipliers[i] * (side === "BUY" ? (isAligned ? 1 : -0.15) : (isAligned ? -1 : 0.15))).toFixed(1)),
      bias: isAligned ? (side === "BUY" ? "Long" : "Short") : "Neutral",
      strength: Math.max(32, Math.min(98, Math.round(strength - (4 - i) * 3))),
      status: "FIXTURE",
    };
  });
}

// 50 curated NSE Buy equities (supports min 20 -> max 50 dynamic scaling)
const BUY_SPECS: Array<[string, string, string, number, number, number, number]> = [
  ["HDFCBANK", "HDFC Bank Ltd.", "Banking", 1678.9, 8.67, 2842.6, 94],
  ["RELIANCE", "Reliance Industries", "Energy", 2842.6, 6.32, 2418.4, 91],
  ["TCS", "Tata Consultancy Services", "IT", 4128.4, 5.91, 1918.4, 89],
  ["INFY", "Infosys Ltd.", "IT", 1842.1, 5.44, 1568.9, 87],
  ["ICICIBANK", "ICICI Bank Ltd.", "Banking", 1338.8, 4.98, 1338.8, 85],
  ["SBIN", "State Bank of India", "Banking", 832.8, 4.63, 1145.7, 83],
  ["AXISBANK", "Axis Bank Ltd.", "Banking", 1196.4, 4.21, 945.2, 81],
  ["KOTAKBANK", "Kotak Mahindra Bank", "Banking", 1837.5, 3.96, 782.6, 79],
  ["BAJFINANCE", "Bajaj Finance Ltd.", "Banking", 7268.9, 3.87, 748.3, 78],
  ["HCLTECH", "HCL Technologies", "IT", 1812.4, 3.54, 625.4, 76],
  ["LT", "Larsen & Toubro", "Auto", 3612.4, 3.38, 612.4, 75],
  ["NTPC", "NTPC Ltd.", "Energy", 448.9, 3.21, 512.6, 73],
  ["POWERGRID", "Power Grid Corp.", "Energy", 376.1, 2.98, 483.1, 72],
  ["ONGC", "Oil & Natural Gas", "Energy", 274.8, 2.74, 448.9, 70],
  ["MARUTI", "Maruti Suzuki India", "Auto", 12748.3, 2.61, 398.2, 69],
  ["TATASTEEL", "Tata Steel Ltd.", "Energy", 162.5, 2.58, 376.1, 68],
  ["COALINDIA", "Coal India Ltd.", "Energy", 468.2, 2.34, 358.9, 67],
  ["DIVISLAB", "Divi's Laboratories", "Pharma", 5842.0, 2.29, 332.8, 66],
  ["BPCL", "Bharat Petroleum", "Energy", 358.9, 2.18, 314.5, 65],
  ["HINDUNILVR", "Hindustan Unilever", "FMCG", 2532.7, 2.09, 292.4, 64],
  ["SUNPHARMA", "Sun Pharma Ind.", "Pharma", 1894.5, 2.01, 276.8, 63],
  ["WIPRO", "Wipro Ltd.", "IT", 564.2, 1.94, 261.0, 62],
  ["TECHM", "Tech Mahindra", "IT", 1682.4, 1.88, 248.5, 61],
  ["ASIANPAINT", "Asian Paints Ltd.", "FMCG", 2945.1, 1.81, 236.2, 60],
  ["ULTRACEMCO", "UltraTech Cement", "Infra", 11420.0, 1.76, 224.8, 59],
  ["ADANIPORTS", "Adani Ports SEZ", "Infra", 1384.6, 1.69, 214.0, 58],
  ["ADANIENT", "Adani Enterprises", "Infra", 2912.3, 1.64, 203.5, 57],
  ["JSWSTEEL", "JSW Steel Ltd.", "Energy", 982.4, 1.58, 194.2, 56],
  ["HINDALCO", "Hindalco Industries", "Energy", 674.8, 1.52, 185.6, 55],
  ["DRREDDY", "Dr. Reddy's Labs", "Pharma", 6420.5, 1.47, 177.4, 54],
  ["CIPLA", "Cipla Ltd.", "Pharma", 1548.0, 1.42, 169.1, 53],
  ["EICHERMOT", "Eicher Motors Ltd.", "Auto", 4862.5, 1.37, 161.8, 52],
  ["HEROMOTOCO", "Hero MotoCorp", "Auto", 5218.2, 1.32, 154.0, 51],
  ["APOLLOHOSP", "Apollo Hospitals", "Pharma", 6985.4, 1.28, 146.7, 50],
  ["SBILIFE", "SBI Life Insurance", "Banking", 1612.8, 1.24, 139.5, 49],
  ["HDFCLIFE", "HDFC Life Ins.", "Banking", 718.4, 1.19, 132.8, 48],
  ["BAJAJFINSV", "Bajaj Finserv Ltd.", "Banking", 1842.0, 1.15, 126.4, 47],
  ["BRITANNIA", "Britannia Ind.", "FMCG", 5642.1, 1.11, 120.2, 46],
  ["GRASIM", "Grasim Industries", "Infra", 2684.3, 1.07, 114.6, 45],
  ["NESTLEIND", "Nestle India Ltd.", "FMCG", 2486.0, 1.03, 108.9, 44],
  ["PIDILITIND", "Pidilite Ind.", "FMCG", 3124.5, 0.99, 103.5, 43],
  ["SIEMENS", "Siemens Ltd.", "Infra", 7120.0, 0.95, 98.4, 42],
  ["HAL", "Hindustan Aeronautics", "Infra", 4482.5, 0.91, 93.2, 41],
  ["BEL", "Bharat Electronics", "Infra", 294.6, 0.87, 88.6, 40],
  ["TRENT", "Trent Ltd.", "FMCG", 6842.0, 0.84, 84.1, 39],
  ["ZOMATO", "Zomato Ltd.", "IT", 268.4, 0.80, 79.8, 38],
  ["BAJAJ-AUTO", "Bajaj Auto Ltd.", "Auto", 9842.0, 0.76, 75.4, 37],
  ["INDUSINDBK", "IndusInd Bank", "Banking", 1124.6, 0.72, 71.2, 36],
  ["TITANIND", "Titan Ind. Core", "FMCG", 3412.0, 0.68, 67.5, 35],
  ["CHOLAFIN", "Cholamandalam Fin.", "Banking", 1418.2, 0.65, 63.8, 34],
];

// 50 curated NSE Sell equities (supports min 20 -> max 50 dynamic scaling)
const SELL_SPECS: Array<[string, string, string, number, number, number, number]> = [
  ["JUBLFOOD", "Jubilant FoodWorks", "FMCG", 612.7, -4.99, -1612.7, 90],
  ["TATAMOTORS", "Tata Motors Ltd.", "Auto", 928.6, -4.62, -1428.6, 87],
  ["M&M", "Mahindra & Mahindra", "Auto", 2866.8, -4.38, -1266.8, 84],
  ["TITAN", "Titan Company Ltd.", "FMCG", 3397.4, -4.21, -1097.4, 82],
  ["BOSCHLTD", "Bosch Ltd.", "Auto", 34264.0, -3.97, -926.4, 79],
  ["SYRMA", "Syrma SGS Tech", "IT", 498.6, -3.86, -828.6, 77],
  ["AMBER", "Amber Enterprises", "Auto", 5287.1, -3.72, -748.1, 75],
  ["YESBANK", "Yes Bank Ltd.", "Banking", 21.45, -3.61, -665.3, 73],
  ["MPHASIS", "Mphasis Ltd.", "IT", 2846.6, -3.45, -594.6, 71],
  ["PIIND", "PI Industries", "Pharma", 4219.4, -3.28, -519.4, 69],
  ["ITC", "ITC Ltd.", "FMCG", 488.8, -3.11, -468.8, 67],
  ["DABUR", "Dabur India Ltd.", "FMCG", 548.2, -2.97, -418.2, 66],
  ["MOTHERSON", "Samvardhana Motherson", "Auto", 186.7, -2.86, -386.7, 65],
  ["HAVELLS", "Havells India Ltd.", "Energy", 1674.5, -2.73, -349.5, 64],
  ["VOLTAS", "Voltas Ltd.", "Energy", 1686.3, -2.68, -326.3, 62],
  ["PGEL", "PG Electroplast", "IT", 762.9, -2.54, -292.9, 61],
  ["INDIANB", "Indian Bank", "Banking", 549.8, -2.41, -262.1, 60],
  ["BANKBARODA", "Bank of Baroda", "Banking", 245.6, -2.36, -241.6, 59],
  ["IRFC", "Indian Railway Fin.", "Banking", 139.4, -2.29, -218.4, 58],
  ["CANBK", "Canara Bank", "Banking", 107.2, -2.18, -197.2, 57],
  ["PNB", "Punjab National Bank", "Banking", 104.5, -2.10, -184.6, 55],
  ["BHEL", "Bharat Heavy Elec.", "Infra", 238.4, -2.02, -173.2, 54],
  ["SAIL", "Steel Authority", "Energy", 124.8, -1.96, -162.8, 53],
  ["NMDC", "NMDC Ltd.", "Energy", 228.4, -1.89, -152.5, 52],
  ["VEDL", "Vedanta Ltd.", "Energy", 464.2, -1.82, -143.1, 51],
  ["INDIGO", "InterGlobe Aviation", "Infra", 4418.5, -1.76, -134.8, 50],
  ["DLF", "DLF Ltd.", "Infra", 842.0, -1.69, -126.4, 49],
  ["GODREJCP", "Godrej Consumer", "FMCG", 1284.6, -1.63, -118.9, 48],
  ["MARICO", "Marico Ltd.", "FMCG", 642.5, -1.58, -112.0, 47],
  ["COLPAL", "Colgate-Palmolive", "FMCG", 2948.0, -1.52, -105.4, 46],
  ["BERGEPAINT", "Berger Paints", "FMCG", 518.4, -1.46, -99.1, 45],
  ["AUROPHARMA", "Aurobindo Pharma", "Pharma", 1312.6, -1.41, -93.2, 44],
  ["LUPIN", "Lupin Ltd.", "Pharma", 2145.0, -1.36, -87.8, 43],
  ["BIOCON", "Biocon Ltd.", "Pharma", 342.8, -1.31, -82.4, 42],
  ["TATAPOWER", "Tata Power Co.", "Energy", 424.5, -1.26, -77.6, 41],
  ["PFC", "Power Finance Corp.", "Banking", 472.0, -1.21, -72.9, 40],
  ["RECLTD", "REC Ltd.", "Banking", 528.4, -1.16, -68.4, 39],
  ["GAIL", "GAIL India Ltd.", "Energy", 198.2, -1.12, -64.1, 38],
  ["IOC", "Indian Oil Corp.", "Energy", 142.8, -1.07, -60.2, 37],
  ["HINDPETRO", "Hindustan Petroleum", "Energy", 384.6, -1.03, -56.5, 36],
  ["ASHOKLEY", "Ashok Leyland", "Auto", 224.8, -0.98, -52.8, 35],
  ["ESCORTS", "Escorts Kubota", "Auto", 3642.0, -0.94, -49.4, 34],
  ["TVSMOTOR", "TVS Motor Co.", "Auto", 2486.0, -0.89, -46.1, 33],
  ["CUMMINSIND", "Cummins India", "Infra", 3412.5, -0.85, -42.9, 32],
  ["BHARATFORG", "Bharat Forge", "Auto", 1348.2, -0.81, -39.8, 31],
  ["UBL", "United Breweries", "FMCG", 1984.0, -0.77, -36.7, 30],
  ["CONCOR", "Container Corp.", "Infra", 842.5, -0.73, -33.9, 29],
  ["IGL", "Indraprastha Gas", "Energy", 412.6, -0.69, -31.2, 28],
  ["MGL", "Mahanagar Gas", "Energy", 1482.0, -0.65, -28.6, 27],
  ["BANDHANBNK", "Bandhan Bank", "Banking", 174.2, -0.61, -26.1, 26],
];

/**
 * Generates an explicitly isolated 1:1 design fixture supporting 20 -> 50 companies per side.
 * Rendered ONLY when the operator selects "Design Preview".
 */
export function buildIllustrativeFixtureDataset(
  timeframe: FlowTimeframe,
  perSideCount = 20
): FlowWorkstationDataset {
  const safeCount = Math.max(20, Math.min(50, Math.round(perSideCount)));

  const buyStocks: StockFlowItem[] = BUY_SPECS.slice(0, safeCount).map(([sym, name, sec, px, chg, flow, str], idx) => ({
    symbol: sym,
    companyName: name,
    exchange: "NSE",
    market: "INDIA",
    sector: sec,
    side: "BUY",
    classification: "Long Build-Up",
    lastPrice: px,
    changePct: chg,
    netFlowCr: flow,
    buyFlowCr: flow * 1.18,
    sellFlowCr: flow * 0.18,
    flowStrength: str,
    confidenceScore: Math.max(62, str - 4),
    obHigh: Number((px * 1.003).toFixed(2)),
    obLow: Number((px * 0.995).toFixed(2)),
    longBuildPct: Math.min(92, 68 + Math.max(0, 20 - idx)),
    shortBuildPct: Math.max(8, 32 - Math.max(0, 20 - idx)),
    miniHistogram: [32, 48, 41, 67, Math.round(str * 0.95)],
    freshness: `FIXTURE (${timeframe})`,
    verificationStatus: "ILLUSTRATIVE_FIXTURE",
    source: "Illustrative Fixture",
    timestamp: "15:15:00 IST",
    timeframeBreakdown: makeTimeframes(flow, str, "BUY", idx),
    candles: makeCandles(px, true),
  }));

  const sellStocks: StockFlowItem[] = SELL_SPECS.slice(0, safeCount).map(([sym, name, sec, px, chg, flow, str], idx) => ({
    symbol: sym,
    companyName: name,
    exchange: "NSE",
    market: "INDIA",
    sector: sec,
    side: "SELL",
    classification: "Short Build-Up",
    lastPrice: px,
    changePct: chg,
    netFlowCr: flow,
    buyFlowCr: Math.abs(flow) * 0.16,
    sellFlowCr: Math.abs(flow) * 1.16,
    flowStrength: str,
    confidenceScore: Math.max(58, str - 5),
    obHigh: Number((px * 1.004).toFixed(2)),
    obLow: Number((px * 0.994).toFixed(2)),
    longBuildPct: Math.max(12, 34 - Math.max(0, 20 - idx)),
    shortBuildPct: Math.min(88, 66 + Math.max(0, 20 - idx)),
    miniHistogram: [64, 52, 60, 44, Math.max(18, Math.round(100 - str))],
    freshness: `FIXTURE (${timeframe})`,
    verificationStatus: "ILLUSTRATIVE_FIXTURE",
    source: "Illustrative Fixture",
    timestamp: "15:15:00 IST",
    timeframeBreakdown: makeTimeframes(Math.abs(flow), str, "SELL", idx),
    candles: makeCandles(px, false),
  }));

  // Keep Buy/Accumulation group strictly ordered at top and Sell/Distribution group strictly below
  const stocks: StockFlowItem[] = [...buyStocks, ...sellStocks];

  const buyFlowCr = Number(buyStocks.reduce((acc, s) => acc + (s.netFlowCr ?? 0), 0).toFixed(1));
  const sellFlowCr = Number(sellStocks.reduce((acc, s) => acc + Math.abs(s.netFlowCr ?? 0), 0).toFixed(1));

  // Dynamically aggregate sectors from the active stock universe so scaling 40 -> 100 updates sector totals 1:1
  const sectorMap = new Map<
    string,
    { netFlowCr: number; buyStrengthSum: number; buyCount: number; sellStrengthSum: number; sellCount: number }
  >();
  for (const s of stocks) {
    const cur = sectorMap.get(s.sector) ?? {
      netFlowCr: 0,
      buyStrengthSum: 0,
      buyCount: 0,
      sellStrengthSum: 0,
      sellCount: 0,
    };
    cur.netFlowCr += s.netFlowCr ?? 0;
    if (s.side === "BUY") {
      cur.buyStrengthSum += s.flowStrength;
      cur.buyCount += 1;
    } else {
      cur.sellStrengthSum += s.flowStrength;
      cur.sellCount += 1;
    }
    sectorMap.set(s.sector, cur);
  }

  const dynamicSectors = Array.from(sectorMap.entries())
    .map(([sector, stats]) => {
      const totalInSec = stats.buyCount + stats.sellCount;
      return {
        sector,
        netFlowCr: Number(stats.netFlowCr.toFixed(1)),
        buyStrength: stats.buyCount > 0 ? Math.round(stats.buyStrengthSum / stats.buyCount) : 0,
        sellStrength: stats.sellCount > 0 ? Math.round(stats.sellStrengthSum / stats.sellCount) : 0,
        breadthPct: totalInSec > 0 ? Math.round((stats.buyCount / totalInSec) * 100) : null,
        status: "ILLUSTRATIVE_FIXTURE" as const,
      };
    })
    .sort((a, b) => Math.abs(b.netFlowCr) - Math.abs(a.netFlowCr));

  return {
    mode: "preview",
    marketStatusLabel: `FIXTURE (${timeframe})`,
    observationTime: "Reference Preview",
    apiLatencyMs: null,
    profitCount: buyStocks.length,
    lossCount: sellStocks.length,
    buyFlowCr,
    sellFlowCr,
    netFlowCr: Number((buyFlowCr - sellFlowCr).toFixed(1)),
    totalScrips: stocks.length,
    longBuildCount: buyStocks.length,
    shortBuildCount: sellStocks.length,
    flowBalanceBuyPct: Number(((buyFlowCr / Math.max(1, buyFlowCr + sellFlowCr)) * 100).toFixed(1)),
    indices: [
      { symbol: "NIFTY 50", lastPrice: 24618.4, changePct: 0.74, status: "ILLUSTRATIVE_FIXTURE" },
      { symbol: "BANKNIFTY", lastPrice: 52890.15, changePct: 1.12, status: "ILLUSTRATIVE_FIXTURE" },
      { symbol: "SENSEX", lastPrice: 81492.3, changePct: 0.68, status: "ILLUSTRATIVE_FIXTURE" },
    ],
    participants: [
      { category: "FII", netCr: 1840.2, buyCr: 9420.5, sellCr: 7580.3, period: "Session", source: "Fixture", status: "ILLUSTRATIVE_FIXTURE" },
      { category: "DII", netCr: 578.4, buyCr: 6120.8, sellCr: 5542.4, period: "Session", source: "Fixture", status: "ILLUSTRATIVE_FIXTURE" },
    ],
    sectors: dynamicSectors,
    stocks,
    optionsFlow: [
      { id: "opt-1", time: "15:12", ticker: "HDFCBANK", contractType: "CALL", strike: 1700, oiChangePct: 18.4, volume: 48200, premiumCr: 64.2, direction: "BUY" },
      { id: "opt-2", time: "15:09", ticker: "RELIANCE", contractType: "BLOCK", strike: null, oiChangePct: 12.1, volume: 31500, premiumCr: 142.8, direction: "BUY" },
      { id: "opt-3", time: "15:04", ticker: "JUBLFOOD", contractType: "PUT", strike: 600, oiChangePct: 24.6, volume: 22900, premiumCr: 38.4, direction: "SELL" },
      { id: "opt-4", time: "14:58", ticker: "TCS", contractType: "CALL", strike: 4150, oiChangePct: 14.2, volume: 19400, premiumCr: 52.1, direction: "BUY" },
    ],
    gateChecks: {
      overallScore: 76,
      items: [
        { id: "liq", label: "Provider Capability", status: "PASS", detail: "Fixture verified" },
        { id: "abs", label: "Instrument Mapped", status: "PASS", detail: "Fixture verified" },
        { id: "flw", label: "Market Session Valid", status: "PASS", detail: "Fixture verified" },
        { id: "div", label: "Quality Gate >= 0.60", status: "PASS", detail: "Fixture verified" },
        { id: "reg", label: "Classification Coverage", status: "PASS", detail: "Fixture verified" },
      ],
      methodologyNote: "",
    },
    signals: [
      { id: "s1", time: "15:14", symbol: "HDFCBANK", signalType: "Large Long Build-Up", direction: "BUY", strength: 94, confidence: 88, verificationStatus: "ILLUSTRATIVE_FIXTURE", source: "Fixture" },
      { id: "s2", time: "15:11", symbol: "BAJFINANCE", signalType: "Fresh Inflow Zone", direction: "BUY", strength: 78, confidence: 82, verificationStatus: "ILLUSTRATIVE_FIXTURE", source: "Fixture" },
      { id: "s3", time: "15:07", symbol: "JUBLFOOD", signalType: "Short Build-Up", direction: "SELL", strength: 90, confidence: 84, verificationStatus: "ILLUSTRATIVE_FIXTURE", source: "Fixture" },
      { id: "s4", time: "15:02", symbol: "RELIANCE", signalType: "Block Accumulation", direction: "BUY", strength: 91, confidence: 86, verificationStatus: "ILLUSTRATIVE_FIXTURE", source: "Fixture" },
    ],
    unavailableNotices: [],
  };
}
