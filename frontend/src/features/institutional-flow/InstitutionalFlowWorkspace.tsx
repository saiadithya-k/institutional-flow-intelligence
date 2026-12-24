import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, X } from "lucide-react";
import { useTopBarTelemetry } from "@/components/layout/TopBarTelemetryContext";
import "./flowWorkstation.css";
import { compareFlowStocks } from "./flowOrdering";
import { FlowKpiStrip } from "./FlowKpiStrip";
import { FlowSubView, FlowTerminalHeader } from "./FlowTerminalHeader";
import { FlowWorkstationControls } from "./FlowWorkstationControls";
import { LowerAnalyticsRow } from "./LowerAnalyticsRow";
import { MarketContextPanel } from "./MarketContextPanel";
import { OrderBlocksDashboard } from "./OrderBlocksDashboard";
import { StockInspector } from "./StockInspector";
import { UnifiedFlowWorkbench } from "./UnifiedFlowWorkbench";
import {
  FlowCanvasMetric,
  FlowDataMode,
  FlowSideFilter,
  FlowSortField,
  FlowTimeframe,
  FlowWorkstationDataset,
  StockFlowItem,
} from "./types";
import { useInstitutionalFlowData } from "./useInstitutionalFlowData";

const VALID_VIEWS: FlowSubView[] = [
  "canvas",
  "blocks",
  "activity",
  "penalty",
  "leaderboards",
  "signals",
];

export const InstitutionalFlowWorkspace: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPreview = searchParams.get("preview") === "1";
  const paramView = searchParams.get("view") as FlowSubView | null;
  const initialView: FlowSubView =
    paramView && VALID_VIEWS.includes(paramView) ? paramView : "canvas";

  const [mode, setMode] = useState<FlowDataMode>(initialPreview ? "preview" : "live");
  const [activeView, setActiveView] = useState<FlowSubView>(initialView);
  const [selectedMarket, setSelectedMarket] = useState<string>("ALL");
  const [selectedExchange, setSelectedExchange] = useState<string>("ALL");
  const [timeframe, setTimeframe] = useState<FlowTimeframe>("5m");
  const [metric, setMetric] = useState<FlowCanvasMetric>("net_flow");
  const [scaleLimit, setScaleLimit] = useState<number>(20);
  const [sideFilter, setSideFilter] = useState<FlowSideFilter>("ALL");
  const [sectorFilter, setSectorFilter] = useState<string>("ALL");
  const [sortBy, setSortBy] = useState<FlowSortField>("agreement");
  const [query, setQuery] = useState("");
  const [fullscreen, setFullscreen] = useState(false);
  const [selectedSymbol, setSelectedSymbol] = useState<string>("HDFCBANK");
  const [drawerStock, setDrawerStock] = useState<StockFlowItem | null>(null);

  const { dataset, isError, errorMessage } = useInstitutionalFlowData(
    mode,
    timeframe,
    selectedSymbol,
    scaleLimit
  );
  const { setParticipants } = useTopBarTelemetry();

  const participantsKey = dataset.participants
    .map((p) => `${p.category}:${p.netCr ?? "null"}:${p.period}`)
    .join("|");

  useEffect(() => {
    setParticipants(dataset.participants);
    return () => setParticipants(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [participantsKey, setParticipants]);

  const scopedDataset = useMemo(() => {
    const filteredStocks = dataset.stocks.filter((s) => {
      if (selectedExchange !== "ALL" && s.exchange !== selectedExchange) return false;
      if (selectedMarket !== "ALL" && s.market !== selectedMarket) return false;
      return true;
    });

    return {
      ...dataset,
      stocks:
        selectedMarket === "ALL" && selectedExchange === "ALL"
          ? dataset.stocks
          : filteredStocks,
    };
  }, [dataset, selectedMarket, selectedExchange]);

  const sectors = useMemo(() => {
    const set = new Set<string>();
    for (const st of scopedDataset.stocks) set.add(st.sector);
    return ["ALL", ...Array.from(set)];
  }, [scopedDataset.stocks]);

  const synchronizedDataset = useMemo<FlowWorkstationDataset>(() => {
    const q = query.trim().toLowerCase();
    const list = scopedDataset.stocks.filter((st) => {
      if (sideFilter !== "ALL" && st.side !== sideFilter) return false;
      if (sectorFilter !== "ALL" && st.sector !== sectorFilter) return false;
      if (q && !st.symbol.toLowerCase().includes(q) && !st.companyName.toLowerCase().includes(q)) return false;
      return true;
    });

    const ordered =
      sideFilter === "ALL" && (sortBy === "agreement" || sortBy === "net_flow" || sortBy === "strength")
        ? [
            ...list.filter((s) => s.side === "BUY").sort((a, b) => compareFlowStocks(a, b, sortBy)),
            ...list.filter((s) => s.side === "SELL").sort((a, b) => compareFlowStocks(a, b, sortBy)),
          ]
        : [...list].sort((a, b) => compareFlowStocks(a, b, sortBy));

    const buys = ordered.filter((s) => s.side === "BUY");
    const sells = ordered.filter((s) => s.side === "SELL");

    const hasFlowValues = ordered.some((s) => s.netFlowCr !== null);
    const buyCr = hasFlowValues
      ? Number(buys.reduce((acc, s) => acc + Math.abs(s.netFlowCr ?? 0), 0).toFixed(1))
      : null;
    const sellCr = hasFlowValues
      ? Number(sells.reduce((acc, s) => acc + Math.abs(s.netFlowCr ?? 0), 0).toFixed(1))
      : null;
    const netCr = buyCr !== null && sellCr !== null ? Number((buyCr - sellCr).toFixed(1)) : null;

    let buyPct = scopedDataset.flowBalanceBuyPct;
    if (buyCr !== null && sellCr !== null && buyCr + sellCr > 0) {
      buyPct = Number(((buyCr / (buyCr + sellCr)) * 100).toFixed(1));
    } else if (buys.length + sells.length > 0) {
      buyPct = Number(((buys.length / (buys.length + sells.length)) * 100).toFixed(1));
    }

    return {
      ...scopedDataset,
      stocks: ordered,
      profitCount: buys.length,
      lossCount: sells.length,
      longBuildCount: buys.length,
      shortBuildCount: sells.length,
      totalScrips: ordered.length,
      buyFlowCr: buyCr,
      sellFlowCr: sellCr,
      netFlowCr: netCr,
      flowBalanceBuyPct: buyPct,
    };
  }, [scopedDataset, sideFilter, sectorFilter, query, sortBy]);

  useEffect(() => {
    if (synchronizedDataset.stocks.length === 0) return;
    const exists = synchronizedDataset.stocks.some((s) => s.symbol === selectedSymbol);
    if (!exists) {
      setSelectedSymbol(synchronizedDataset.stocks[0].symbol);
    }
  }, [synchronizedDataset.stocks, selectedSymbol]);

  const activeStock = useMemo(
    () => synchronizedDataset.stocks.find((s) => s.symbol === selectedSymbol) ?? synchronizedDataset.stocks[0] ?? null,
    [synchronizedDataset.stocks, selectedSymbol]
  );

  const handleToggleMode = (nextMode: FlowDataMode) => {
    setMode(nextMode);
    const next = new URLSearchParams(searchParams);
    if (nextMode === "preview") {
      next.set("preview", "1");
    } else {
      next.delete("preview");
    }
    setSearchParams(next, { replace: true });
  };

  const handleChangeView = (view: FlowSubView) => {
    setActiveView(view);
    const next = new URLSearchParams(searchParams);
    if (view === "canvas") {
      next.delete("view");
    } else {
      next.set("view", view);
    }
    setSearchParams(next, { replace: true });
  };

  useEffect(() => {
    if (!drawerStock) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawerStock(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerStock]);

  return (
    <div
      data-testid="institutional-flow-workstation"
      className="min-h-full w-full text-[#f5f2ef] space-y-3"
    >
      {/* 1. Single Integrated Workstation Control Bar */}
      <FlowTerminalHeader
        activeView={activeView}
        onChangeView={handleChangeView}
        mode={mode}
        onToggleMode={handleToggleMode}
        selectedMarket={selectedMarket}
        onChangeMarket={setSelectedMarket}
        selectedExchange={selectedExchange}
        onChangeExchange={setSelectedExchange}
        statusLabel={scopedDataset.marketStatusLabel}
        apiLatencyMs={scopedDataset.apiLatencyMs}
      />

      {/* Error alert only; fixture indicator lives inline inside FlowTerminalHeader */}
      {isError ? (
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-rose-950/30 border border-[#f26b6b]/30 text-[11px] text-[#f26b6b]">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{errorMessage ?? "Backend error"}</span>
        </div>
      ) : null}

      {activeView === "blocks" ? (
        <OrderBlocksDashboard
          dataset={synchronizedDataset}
          mode={mode}
          onToggleMode={handleToggleMode}
          timeframe={timeframe}
          onChangeTimeframe={setTimeframe}
          sideFilter={sideFilter}
          onChangeSideFilter={setSideFilter}
          selectedSymbol={activeStock?.symbol ?? ""}
          onSelectSymbol={setSelectedSymbol}
          onOpenDrawer={(s) => setDrawerStock(s)}
          totalAllCount={scopedDataset.stocks.length}
          buyTotalCount={scopedDataset.stocks.filter((s) => s.side === "BUY").length}
          sellTotalCount={scopedDataset.stocks.filter((s) => s.side === "SELL").length}
          scaleLimit={scaleLimit}
          onChangeScaleLimit={setScaleLimit}
        />
      ) : (
        <>
          {/* 2. Top Capsule Controls Strip Directly Above 8 Beach-Sand KPI Cards */}
          <FlowWorkstationControls
            mode={synchronizedDataset.mode}
            totalAllCount={scopedDataset.stocks.length}
            buyTotalCount={scopedDataset.stocks.filter((s) => s.side === "BUY").length}
            sellTotalCount={scopedDataset.stocks.filter((s) => s.side === "SELL").length}
            sideFilter={sideFilter}
            onChangeSideFilter={setSideFilter}
            sectors={sectors}
            sectorFilter={sectorFilter}
            onChangeSectorFilter={setSectorFilter}
            sortBy={sortBy}
            onChangeSortBy={setSortBy}
            query={query}
            onChangeQuery={setQuery}
            metric={metric}
            onChangeMetric={setMetric}
            timeframe={timeframe}
            onChangeTimeframe={setTimeframe}
            scaleLimit={scaleLimit}
            onChangeScaleLimit={setScaleLimit}
            onOpenFullscreen={() => setFullscreen(true)}
          />

          {/* 3. Orange Beach-Sand 8-Card KPI Strip */}
          <FlowKpiStrip dataset={synchronizedDataset} />

          {/* 4. Integrated Electron Flow Graph (Left 75%) + Inspector & Context (Right 25%) */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-3 items-start">
            <div className="xl:col-span-9">
              <UnifiedFlowWorkbench
                activeView={activeView}
                dataset={synchronizedDataset}
                selectedSymbol={activeStock?.symbol ?? ""}
                onSelectSymbol={setSelectedSymbol}
                sortBy={sortBy}
                timeframe={timeframe}
                metric={metric}
                onRequestPreview={() => handleToggleMode("preview")}
                fullscreen={fullscreen}
                onCloseFullscreen={() => setFullscreen(false)}
              />
            </div>

            <div className="xl:col-span-3 space-y-3" data-testid="flow-right-sidebar">
              <StockInspector
                stock={activeStock}
                mode={mode}
                timeframe={timeframe}
                onOpenDrawer={(s) => setDrawerStock(s)}
              />
              <MarketContextPanel
                sectionMode="sidebar"
                dataset={synchronizedDataset}
                selectedSymbol={activeStock?.symbol ?? ""}
                onSelectSymbol={setSelectedSymbol}
              />
            </div>
          </div>

          {/* 5. Lower Intelligence Row: Sector Flow + Options + Five-Penalty Gates + Live Flow Signals */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-3 items-start">
            <div className="xl:col-span-3">
              <MarketContextPanel
                sectionMode="sector_only"
                dataset={synchronizedDataset}
                selectedSymbol={activeStock?.symbol ?? ""}
                onSelectSymbol={setSelectedSymbol}
              />
            </div>

            <div className="xl:col-span-9">
              <LowerAnalyticsRow dataset={synchronizedDataset} onSelectSymbol={setSelectedSymbol} />
            </div>
          </div>
        </>
      )}

      {/* Accessible Stock Detail Telemetry Modal */}
      {drawerStock && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${drawerStock.symbol} Detailed Telemetry`}
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setDrawerStock(null)}
        >
          <div
            className="w-full max-w-2xl terminal-panel p-5 space-y-4 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-white/[0.08] pb-3">
              <div>
                <h3 className="text-sm font-semibold text-[#f5f2ef]">
                  {drawerStock.symbol} — Detailed Flow & Provenance
                </h3>
                <p className="text-[11px] text-[#7d766f]">
                  {drawerStock.companyName} · {drawerStock.exchange} ({drawerStock.sector})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDrawerStock(null)}
                className="p-1.5 rounded-lg bg-[#0d0c0b] border border-white/[0.08] text-[#857e76] hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs font-mono">
              <div className="bg-[#0d0c0b] rounded-xl p-3 border border-white/[0.06]">
                <span className="text-[10px] text-[#7d766f] block font-sans">Side / Class</span>
                <span className={`font-semibold ${drawerStock.side === "BUY" ? "text-[#3ee08f]" : "text-[#f26b6b]"}`}>
                  {drawerStock.classification}
                </span>
              </div>
              <div className="bg-[#0d0c0b] rounded-xl p-3 border border-white/[0.06]">
                <span className="text-[10px] text-[#7d766f] block font-sans">Flow Strength</span>
                <span className="font-semibold text-[#f5f2ef]">{drawerStock.flowStrength.toFixed(1)}</span>
              </div>
              <div className="bg-[#0d0c0b] rounded-xl p-3 border border-white/[0.06]">
                <span className="text-[10px] text-[#7d766f] block font-sans">Confidence</span>
                <span className="font-semibold text-[#f5f2ef]">
                  {drawerStock.confidenceScore !== null ? `${drawerStock.confidenceScore}/100` : "N/A"}
                </span>
              </div>
              <div className="bg-[#0d0c0b] rounded-xl p-3 border border-white/[0.06]">
                <span className="text-[10px] text-[#7d766f] block font-sans">Status</span>
                <span className="font-semibold text-[#f19b65]">{drawerStock.verificationStatus}</span>
              </div>
            </div>

            <div className="bg-[#0d0c0b] rounded-xl p-3.5 border border-white/[0.06] text-[11px] space-y-1.5 font-mono">
              <div className="flex justify-between">
                <span className="text-[#7d766f]">Data Source</span>
                <span className="text-[#f5f2ef]">{drawerStock.source}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#7d766f]">Freshness</span>
                <span className="text-[#f5f2ef]">{drawerStock.freshness}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#7d766f]">Timestamp</span>
                <span className="text-[#f5f2ef]">{drawerStock.timestamp}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#7d766f]">Execution Mode</span>
                <span className="text-[#3ee08f]">PAPER ONLY (ENABLE_LIVE_TRADING=false)</span>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
